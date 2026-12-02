"""The ROM tab of the quotes page (block B55c1; design 7.4g §4 and §10, 11.2a).

    /bids/<bid_id>/quotes/rom/       per package: its ROMs, low / likely / high totals, the
                                     T5-style lines; Recompute and Accept (POST)
    /bids/<bid_id>/quotes/rom/new/   build a ROM: a rate-source picker per line (rate card,
                                     history records, bid-time input) → build_r1/r2/r3

Only the bid's creator and team open these pages (B17b _open_bid); the services check the
bid team again and their refusals are shown on the page (status 400), never as errors. A
ROM is internal (7.4g §4): these pages have no download and nothing here is marked for
release (AT-ROM8).

TODO(design): 7.4g §10 "a rate-source picker per line" gives no form layout: the form has
LINES rows; R2 uses line 1 as its driving quantity and R3 uses line 1's bid-time input.
TODO(design): 7.4e historical_cost is not built: history records are typed as numbers
separated by ";" with one reference and as-of date (as B55a's history()).
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating import romestimate as r
from app.estimating.evaluation import _total_text
from app.estimating.grids import GridInputError, tracked_text
from app.estimating.models import (
    QTY_SOURCES,
    ROM_CLASSES,
    ROM_COST_KINDS,
    ROM_PURPOSES,
    Bid,
    RomEstimate,
    RomLine,
    RomPlug,
    TradePackage,
)
from app.estimating.pages import _open_bid
from app.estimating.release import latest_version
from app.rules.tracked import Marker, Tracked

LINES = 4  # rows on the build form
FORM_SOURCE = "Entered on the ROM form"
RATE_KINDS = {
    "": "No rate source (Unknown)",
    "RateCard": "Rate card",
    "History": "History records",
    "BidInput": "Bid-time input",
}
STATUS_WORDS = {
    "Draft": "Draft – not yet accepted",
    "Accepted": "Accepted – used to check quotes",
    "Stale": "Out of date – recompute before use",
    "Superseded": "Replaced by a newer ROM",
}
LINE_FIELDS = ("item_id", "cost_kind", "quantity_source", "qty", "qty_basis", "unit",
               "prod_rate", "rate_kind", "wage_class", "wage_decision", "records", "low",
               "likely", "high", "reference", "as_of")  # fmt: skip


# --- the ROM tab ---


def _line_view(row: RomLine) -> dict[str, Any]:
    def t(name: str) -> str:
        value: Tracked = getattr(row, name)
        return tracked_text(value)

    source = RATE_KINDS.get(row.rate_source_kind or "", row.rate_source_kind or "")
    detail = [row.rate_reference, row.rate_as_of.isoformat() if row.rate_as_of else ""]
    if row.history_count:
        detail.append(f"{row.history_count} records")
    return {
        "row": row,
        "qty": t("qty"),
        "prod_rate": t("prod_rate"),
        "hours": t("labor_hours"),
        "source": source,
        "source_detail": "; ".join(d for d in detail if d),
        "unit_costs": [t(f"unit_cost_{n}") for n in r.AMOUNTS],
        "amounts": [t(f"amount_{n}") for n in r.AMOUNTS],
    }


def _rom_view(rom: RomEstimate, rows: list[RomLine], plugs: set[str]) -> dict[str, Any]:
    status = r.status(rom)
    totals = r.totals(rom)
    return {
        "rom": rom,
        "status": status,
        "status_words": STATUS_WORDS.get(status, status),
        "stale": r.stale_reasons(rom) if status == "Stale" else [],
        "mapped_class": r.mapped_class(rom),
        "totals": [(n.capitalize(), _total_text(totals[n])) for n in r.AMOUNTS],
        "lines": [_line_view(x) for x in rows],
        "may_accept": status == "Draft" and rom.purpose != "Plug",
        "may_recompute": rom.status != "Superseded",
        "is_plug": rom.rom_id in plugs,  # B55c2: the plug dialog
        "may_plug": rom.purpose == "Plug" and status == "Draft",
    }


def _packages(bid: Bid) -> list[dict[str, Any]]:
    version = latest_version(bid)
    roms = list(
        RomEstimate.objects.filter(bid=bid, version=version)
        .select_related("prepared_by")
        .order_by("package_id", "-prepared_at", "-rom_id")
    )
    lines: dict[str, list[RomLine]] = {}
    for row in RomLine.objects.filter(bid=bid, version=version).order_by("rom_id", "line_no"):
        lines.setdefault(row.rom_id, []).append(row)
    plugs = set(RomPlug.objects.filter(bid=bid, version=version).values_list("rom_id", flat=True))
    views = [(x.package_id, _rom_view(x, lines.get(x.rom_id, []), plugs)) for x in roms]
    return [
        {"package": p, "roms": [v for key, v in views if key == p.package_id]}
        for p in TradePackage.objects.filter(bid=bid, version=version).order_by("package_id")
    ]


def _tab(request: HttpRequest, bid: Bid, errors: list[str] | None = None) -> HttpResponse:
    context = {"bid": bid, "packages": _packages(bid), "errors": errors or []}
    return render(request, "estimating/rom.html", context, status=400 if errors else 200)


def _messages(exc: GridInputError) -> list[str]:
    return [f"{k}: {v}" if k else v for k, v in exc.errors.items()]


@require_http_methods(["GET", "POST"])
def rom_tab(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    if request.method == "GET":
        return _tab(request, bid)
    action, rom_id = request.POST.get("action", ""), request.POST.get("rom_id", "")
    rom = RomEstimate.objects.filter(bid=bid, version=latest_version(bid), rom_id=rom_id).first()
    if rom is None or action not in ("accept", "recompute"):
        return _tab(request, bid, ["choose a ROM of the latest bid version and an action"])
    try:
        (r.accept if action == "accept" else r.recompute)(rom, by=user)
    except GridInputError as exc:
        return _tab(request, bid, _messages(exc))
    return redirect(f"{request.path}#rom-{rom.rom_id}")


# --- building a ROM ---


def _amount(text: str, source: str, as_of: date | None = None) -> Tracked:
    """A typed figure above 0 with its source; blank = Unknown (never zero, 5.1)."""
    text = text.strip().replace(",", "")
    if not text:
        return Tracked.unknown("not entered on the ROM form")
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError("a number above 0, or blank for Unknown") from None
    if not value.is_finite() or value <= 0:
        raise ValueError("a number above 0, or blank for Unknown")
    return Tracked(value, Marker.NONE, source, as_of)


def _rate(bid: Bid, f: dict[str, str]) -> r.RateInput:
    try:
        as_of = date.fromisoformat(f["as_of"].strip()) if f["as_of"].strip() else None
    except ValueError:
        raise ValueError("write the as-of date as YYYY-MM-DD") from None
    kind = f["rate_kind"]
    if kind == "RateCard":
        if not f["wage_class"].strip():
            raise ValueError("choose the wage class of the bid's rate table")
        return r.rate_card(bid, f["wage_class"].strip(), f["wage_decision"].strip())
    if kind == "History":
        texts = [x for x in f["records"].split(";") if x.strip()]
        records = [_amount(x, f["reference"], as_of) for x in texts]
        return r.history(records, f["reference"], as_of)
    if kind == "BidInput":
        low, likely, high = (_amount(f[n], f["reference"], as_of) for n in r.AMOUNTS)
        return r.bid_input(low, likely, high, f["reference"], as_of)
    if kind:
        raise ValueError("choose a rate source from the list")
    return r.no_rate()


def _spec(bid: Bid, f: dict[str, str]) -> r.LineSpec:
    if f["cost_kind"] not in ROM_COST_KINDS[:-1]:  # the Sub OH&P line is added by the build
        raise ValueError("choose what the line costs (Labor, Material, …)")
    src = f["quantity_source"] or None
    qty = _amount(f["qty"], f["qty_basis"].strip()) if f["qty"].strip() else None
    prod = _amount(f["prod_rate"], FORM_SOURCE) if f["prod_rate"].strip() else None
    return r.LineSpec(
        f["cost_kind"],
        _rate(bid, f),
        f["item_id"].strip() or None,
        src,
        qty,
        f["unit"].strip(),
        **({"prod_rate": prod} if prod is not None else {}),
    )


def _line_forms(data: Any) -> list[dict[str, str]]:
    return [{n: data.get(f"l{i}-{n}", "") for n in LINE_FIELDS} for i in range(1, LINES + 1)]


def _specs(bid: Bid, lines: list[dict[str, str]]) -> list[r.LineSpec]:
    specs = []
    for i, f in enumerate(lines, 1):
        if not (f["item_id"].strip() or f["rate_kind"]):
            continue
        try:
            specs.append(_spec(bid, f))
        except ValueError as exc:
            raise ValueError(f"line {i}: {exc}") from None
    if not specs:
        raise ValueError("fill in at least line 1")
    return specs


def _build(bid: Bid, user: User, data: Any, lines: list[dict[str, str]]) -> RomEstimate:
    """Raises ValueError (what to fix) or GridInputError (the service's refusal)."""
    purpose, basis = data.get("purpose", ""), data.get("basis", "").strip()
    package, trade = data.get("package_id", ""), data.get("ohp_trade", "").strip()
    if purpose not in ROM_PURPOSES or not basis:
        raise ValueError("choose the purpose and write the basis of the ROM")
    rom_class = data.get("rom_class", "")
    if rom_class == ROM_CLASSES[0]:
        return r.build_r1(bid, package, _specs(bid, lines), purpose=purpose, basis=basis,
                          by=user, ohp_trade=trade)  # fmt: skip
    if rom_class == ROM_CLASSES[1]:  # line 1 is the driving quantity
        return r.build_r2(bid, package, _specs(bid, lines)[0], purpose=purpose, basis=basis,
                          by=user, ohp_trade=trade)  # fmt: skip
    if rom_class == ROM_CLASSES[2]:  # line 1's bid-time input; no quantities
        try:
            budget = _rate(bid, lines[0])
        except ValueError as exc:
            raise ValueError(f"line 1: {exc}") from None
        return r.build_r3(bid, package, budget, purpose=purpose, basis=basis, by=user,
                          ohp_trade=trade)  # fmt: skip
    raise ValueError("choose how the ROM is built (its class)")


@require_http_methods(["GET", "POST"])
def rom_new(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    data = request.POST if request.method == "POST" else request.GET
    lines = _line_forms(data)
    errors: list[str] = []
    if request.method == "POST":
        try:
            rom = _build(bid, user, data, lines)
        except GridInputError as exc:
            errors = _messages(exc)
        except ValueError as exc:
            errors = [str(exc)]
        else:
            return redirect(reverse("bid_rom", args=[bid.bid_id]) + f"#rom-{rom.rom_id}")
    version = latest_version(bid)
    context = {
        "bid": bid,
        "values": data,
        "lines": [(i, f) for i, f in enumerate(lines, 1)],
        "packages": TradePackage.objects.filter(bid=bid, version=version).order_by("package_id"),
        "classes": ROM_CLASSES,
        "purposes": ROM_PURPOSES,
        "cost_kinds": ROM_COST_KINDS[:-1],
        "qty_sources": QTY_SOURCES,
        "rate_kinds": RATE_KINDS.items(),
        "errors": errors,
    }
    return render(request, "estimating/rom_new.html", context, status=400 if errors else 200)
