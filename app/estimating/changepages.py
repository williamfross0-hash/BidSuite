"""Entry pages for bid rates, refresh, threshold override and recorded changes (block B57d;
design 4D.2 2–3, 4D.3 "Bid labor rates", 4D.4 A material_threshold_override, 7.3, 11.2a).

Each page has one main action and saves only through its B57b/B57c service, which keeps
the rules (bid team, Bid Manager, reasons, never below the company table). A refusal is
shown on the page with status 400; an action the person may not take is disabled with the
reason (11.2a). Only the bid team opens these pages (pages._open_bid).

- /bids/<uuid>/rates/<key>/ (bid_rate): change one bid labor rate, or reset it to the
  company value; the company value is shown beside a changed rate (4D.3).
- /bids/<uuid>/refresh/ (bid_refresh): "Refresh from company settings" (Bid Manager);
  refresh.pending() before, the RefreshResult and the steps reopened after (4D.2 2, G-10).
- /bids/<uuid>/threshold-override/ (bid_threshold_override): the Bid Manager's tier override
  with reason and evidence file (4D.2 3, 4D.4 A).
- /bids/<uuid>/changes/new/ (bid_record_change): record a change and the rows it reopens
  (7.3); leads to the late-addendum decision page when one was created (AT-E13).

TODO(design): 7.3b / 4D.3 "Changed rates are listed for the second review and in the
price-approval summary": no page records the second review or price approval yet, so the
bid page lists bidrates.changed_rates() and latechange.review_scope() next to the steps.
TODO(design): 7.3 gives no form for recording a change: the page offers the five triggers a
person records; "Bid type change" (bid type page) and "Step 7 failure" (step 7) keep their
own controls. Rows are free text, one per line (EST-13 row proposals are the AI block's).
"""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.access import person_id
from app.core.companysettings import SettingRefused
from app.core.models import BidFile, User
from app.core.thresholds import MAX_TIERS, tiers_from_form
from app.estimating import addendumdocs, bidrates, refresh, reprice
from app.estimating.capture import latest_version
from app.estimating.models import (
    Bid,
    BidRate,
    BidThresholdTier,
    ChangeTrigger,
    LateChangeDecision,
)
from app.estimating.pages import _open_bid
from app.estimating.steps import StepRefused, record_change
from app.estimating.tieroverride import OverrideRefused, is_bid_manager, override_tiers
from app.estimating.typedsnapshots import say, snapshot_tiers, tier_lines
from app.rules.tracked import Marker, Tracked

ONLY_MANAGER = "Only the Bid Manager on this bid can do this"
KNOWN_ZERO = "known zero:"
RECORDED = (  # 7.3 triggers a person records on this page
    ChangeTrigger.ADDENDUM,
    ChangeTrigger.REVISED_DRAWING,
    ChangeTrigger.LATE_QUOTE,
    ChangeTrigger.WAGE_CHANGE,
    ChangeTrigger.PRICE_CHANGE,
)
SHOWN_TIER_ROWS = 5  # build choice; thresholds.tiers_from_form reads up to MAX_TIERS


def _number(text: str, what: str, percent: bool = False) -> Tracked | None:
    """Blank = unchanged; a number; or "Known zero: <reason>" (5.1). Percent → fraction."""
    text = text.strip().removesuffix("%").strip()
    if not text:
        return None
    if text.lower().startswith(KNOWN_ZERO):
        reason = text[len(KNOWN_ZERO) :].strip()
        if not reason:
            raise ValueError(f"{what}: a reason is required after the colon (5.1)")
        return Tracked.known_zero(reason)
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation:
        raise ValueError(f'{what}: enter a number, or "Known zero: <reason>"') from None
    if not value.is_finite() or value <= 0:
        raise ValueError(f'{what}: enter a number above 0, or "Known zero: <reason>"')
    if percent:
        if value > 100:
            raise ValueError(f"{what}: enter a percent from 0 to 100, for example 35")
        value = value / 100
    return Tracked(value, Marker.NONE)


def _rate_row(bid: Bid, key: str) -> BidRate:
    version = latest_version(bid)
    row = None if version is None else version.rates.filter(key=key).first()
    if row is None:
        raise Http404
    return row


def _parts(row: BidRate) -> list[tuple[str, str, str]]:
    """(label, bid value, company value) for the three rate parts."""
    names = (("Base rate", "base_rate", False), ("Fringe", "fringe", False),
             ("Burden %", "burden_pct", True))  # fmt: skip
    return [
        (label, say(getattr(row, n), percent=p), say(getattr(row, f"company_{n}"), percent=p))
        for label, n, p in names
    ]


@require_http_methods(["GET", "POST"])
def rate_page(request: HttpRequest, bid_id: uuid.UUID, key: str) -> HttpResponse:
    """Change one bid labor rate (main action) or reset it to the company value (4D.3)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    row = _rate_row(bid, key)
    errors: list[str] = []
    if request.method == "POST":
        try:
            if request.POST.get("action") == "reset":
                bidrates.reset_rate(bid, key, by=user)
            else:
                values = {
                    "base_rate": _number(request.POST.get("base_rate", ""), "Base rate"),
                    "fringe": _number(request.POST.get("fringe", ""), "Fringe"),
                    "burden_pct": _number(request.POST.get("burden_pct", ""), "Burden %", True),
                }
                bidrates.change_rate(
                    bid, key, by=user, reason=request.POST.get("reason", ""), **values
                )
        except (ValueError, bidrates.RateRefused) as refused:
            errors.append(str(refused))
        else:
            return redirect("bid_rate", bid_id=bid_id, key=key)
    context = {
        "bid": bid,
        "row": row,
        "parts": _parts(row),
        "changed": bidrates.changed(row),
        "old_rate_lines": reprice.count(bid),
        "errors": errors,
        "entered": request.POST,
    }
    return render(request, "estimating/bid_rate.html", context, status=400 if errors else 200)


@require_http_methods(["GET", "POST"])
def refresh_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The Bid Manager's "Refresh from company settings" (4D.2 2, G-10)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    result = None
    if request.method == "POST":
        try:
            result = refresh.refresh_from_company(bid, by=user)
        except refresh.RefreshRefused as refused:
            errors.append(str(refused))
    context = {
        "bid": bid,
        "pending": refresh.pending(bid) if result is None else [],
        "result": result,
        "reopened": result.change.steps_reopened if result and result.change else [],
        "why_not": "" if is_bid_manager(bid, user) else ONLY_MANAGER,
        "errors": errors,
    }
    return render(request, "estimating/bid_refresh.html", context, status=400 if errors else 200)


def _files(bid: Bid) -> list[BidFile]:
    return list(BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False).order_by("name"))


def _tier(row: BidThresholdTier) -> tuple[int, str, str, str]:
    upper: Tracked = getattr(row, "upper_amount")  # noqa: B009 (TrackedField property)
    up = "no upper limit" if upper.marker == Marker.NOT_APPLICABLE else say(upper)
    return row.tier_no, say(getattr(row, "lower_amount")), up, row.approver_designation  # noqa: B009


@require_http_methods(["GET", "POST"])
def override_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The Bid Manager's threshold-tier override (4D.2 3, 4D.4 A: never below the company
    table; the bid's company snapshot stays beside it)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    if request.method == "POST":
        data = {k: str(v) for k, v in request.POST.items()}
        try:
            tiers = tiers_from_form(data)
            override_tiers(
                bid, tiers, reason=data.get("reason", ""), file_id=data.get("file", ""), by=user
            )
        except SettingRefused as refused:
            errors.append(refused.reason)
        except OverrideRefused as refused:
            errors.append(str(refused))
        else:
            return redirect("bid_threshold_override", bid_id=bid_id)
    company = [_tier(row) for row in snapshot_tiers(bid)]
    context = {
        "bid": bid,
        "tiers": tier_lines(bid),
        "company": company,
        "rows": range(1, min(SHOWN_TIER_ROWS, MAX_TIERS) + 1),
        "files": _files(bid),
        "why_not": "" if is_bid_manager(bid, user) else ONLY_MANAGER,
        "errors": errors,
        "entered": request.POST,
    }
    return render(request, "estimating/bid_override.html", context, status=400 if errors else 200)


def _link(request: HttpRequest, bid: Bid, user: User, docs: list[str]) -> HttpResponse:
    chosen = request.POST.get("change", "")
    change = next((c for c in addendumdocs.addenda(bid) if str(c.pk) == chosen), None)
    if change is None or not docs:
        raise StepRefused("tick the documents and choose the recorded addendum they belong to")
    done = addendumdocs.link(change, docs, by=user)
    messages.success(request, f'{", ".join(done)}: part of the addendum "{change.detail}".')
    return redirect("bid_record_change", bid_id=bid.bid_id)


@require_http_methods(["GET", "POST"])
def record_change_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """Record a change and the rows it reopens (7.3; the bid team, as steps.record_change)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    if request.method == "POST":
        trigger = request.POST.get("trigger", "")
        rows = tuple(request.POST.get("rows", "").splitlines())
        docs = request.POST.getlist("doc")
        try:
            if request.POST.get("action") == "link":  # B137: an addendum recorded earlier
                return _link(request, bid, user, docs)
            if trigger not in RECORDED:
                raise StepRefused("choose what kind of change arrived")
            if docs and trigger != ChangeTrigger.ADDENDUM:
                raise StepRefused(
                    "the documents ticked are addenda: choose Addendum, or untick them"
                )
            with transaction.atomic():
                change = record_change(
                    bid.bid_id, trigger, by=person_id(user),
                    detail=request.POST.get("detail", ""), rows=rows,
                )  # fmt: skip
                if docs:
                    addendumdocs.link(change, docs, by=user)
        except (StepRefused, addendumdocs.LinkRefused) as refused:
            errors.append(str(refused))
        else:
            if LateChangeDecision.objects.filter(change=change).exists():
                return redirect("bid_late_change", bid_id=bid_id, change_id=change.pk)
            return redirect("bid_page", bid_id=bid_id)
    context = {
        "bid": bid,
        "triggers": [(t.value, t.label) for t in RECORDED],
        "waiting": addendumdocs.unrecorded(bid),
        "addenda": addendumdocs.addenda(bid),
        "ticked": request.POST.getlist("doc"),
        "errors": errors,
        "entered": request.POST,
    }
    return render(request, "estimating/record_change.html", context, status=400 if errors else 200)
