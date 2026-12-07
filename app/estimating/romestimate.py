"""Independent package estimates (ROM): records, classes, ranges and the quote check
(block B55a; design 7.4g, 4D.3 ROM settings, 5.1).

- build_r1 / build_r2 / build_r3: the ROM class follows from what it is built on (7.4g §3),
  never chosen freely. Line math is the T5 formulas (7.6): Labor Hours = Quantity ÷
  Production Rate; Labor Cost = Hours × (Base + Fringe) × (1 + Burden %); other costs =
  Quantity × unit cost. Low, likely and high come from the rate sources (AT-ROM2, AT-ROM3).
- Every rate comes from a rate card, history records or a bid-time input with its source;
  a line with no source is Unknown, never zero (AT-ROM1). Totals use total() (5.1).
- The Sub OH&P line is the bid-start snapshot's allowance for the ROM's trade (4D.3, 4D.6)
  as a percent of the other lines; Unknown until set.
- status(): "Stale" when a takeoff quantity or the package revision changed since the ROM
  was built (AT-ROM7); accept() refuses a stale ROM until recompute().
- quote_check(): T7 variance and flag against the package's Accepted ROM (7.4g §5); a
  selected quote outside the ROM range needs a selection reason (AT-ROM4).
- output(): the ROM header with its mapped estimate class, "Unknown" when none is set
  (AT-ROM10).

TODO(design): 7.4e historical_cost is not built: history records come in as cited Tracked
values (reference text, history_count). R2 likely = median of the records (7.4g: "from the
spread of the history records used" gives no likely rule).
TODO(design): 7.4g R1 range "from the low and high values of each rate source": a rate card
rate has no range (low = likely = high); a bid-time input states all three.
TODO(design): 4D.3 default accuracy band per class: when it applies is not stated; not
applied (the mapped class is shown). Package confidence ("lowest line confidence weighted
by share") is not built. Material and equipment rate cards (4D.3 names labor and service
process cards only): History or BidInput.
TODO(design): 7.4g ALTER TABLE quote_level rom_id / rom_variance_pct / rom_flag: worked
out when read (adding columns rebuilds quote_level on SQLite and drops B54's triggers).
TODO(design): 7.4g Owner quantities "only when the package is priced per unit on the bid
form": taken with a source when routing Q4 is "Unit price", else Unknown (as T5).
TODO(design): rom_id format not given: ROM-<nnn> per bid version.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction

from app.core.audit import audit_context
from app.core.models import Item, User
from app.estimating import estimate, quotes, scopeterms
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    Bid,
    BidCaptureValue,
    QuoteLevel,
    RomEstimate,
    RomLine,
    TradePackage,
)
from app.estimating.release import latest_version
from app.rules.tracked import Marker, NotApplicableFactor, Total, Tracked, total

ONE = Tracked(Decimal(1), Marker.NONE)
HUNDRED = Tracked(Decimal(100), Marker.NONE)
NO_SOURCE = "no rate source (7.4g: never zero; the AI may not fill it)"
FEW_RECORDS = "fewer than two history records (7.4g R2)"
OHP = "Sub OH&P"
NOT_LABOR = "not a labor line"
SNAPSHOT_KEY = "company_rom_settings"
BELOW, ABOVE, WITHIN = "Below ROM low", "Above ROM high", "Within range"
NO_CHECK, STALE = "No check possible", "ROM stale"
FLAG_TEXT = {
    BELOW: "possible missing scope – check exclusions",
    ABOVE: "check scope or premium",
    NO_CHECK: "no check possible",
    STALE: "ROM stale: recompute before comparing",
    WITHIN: "within the ROM range",
}
AMOUNTS = ("low", "likely", "high")


def _refuse(message: str, column: str = "") -> GridInputError:
    return GridInputError({column: message})


# --- rate sources (7.4g §2) ---


@dataclass(frozen=True)
class RateInput:
    """One line's unit cost from one source: kind is RateCard, History, BidInput or None."""

    kind: str | None
    low: Tracked
    likely: Tracked
    high: Tracked
    reference: str = ""
    as_of: date | None = None
    records: int = 0


def no_rate() -> RateInput:
    """A line with no rate source: Unknown, never zero (AT-ROM1)."""
    u = Tracked.unknown(NO_SOURCE)
    return RateInput(None, u, u, u)


def rate_card(bid: Bid, wage_class: str, wage_decision: str = "") -> RateInput:
    """The loaded labor rate (Base + Fringe) × (1 + Burden %) from the bid rate table."""
    r = estimate.line_rate(bid, wage_class, wage_decision)
    if r.base_rate.marker is Marker.UNKNOWN and not r.base_rate.source_ref:
        return no_rate()
    loaded = ((r.base_rate + r.fringe) * (ONE + r.burden_pct)).rounded()
    if loaded.value is not None:
        loaded = replace(loaded, source_ref=r.base_rate.source_ref, as_of=r.base_rate.as_of)
    return RateInput("RateCard", loaded, loaded, loaded, wage_class, r.base_rate.as_of)


def history(records: Sequence[Tracked], reference: str, as_of: date | None) -> RateInput:
    """History records: likely = median, low/high = the spread; fewer than two records
    leave the range Unknown (AT-ROM3)."""
    if not records:
        return no_rate()
    if any(r.value is None for r in records):
        raise _refuse("a history record needs a value", "rate")
    if not reference.strip():
        raise _refuse("history records need their references", "rate")
    values = [r.value for r in records if r.value is not None]
    marker = (
        Marker.NOT_VERIFIED
        if any(r.marker is Marker.NOT_VERIFIED for r in records)
        else Marker.NONE
    )

    def cite(v: Decimal) -> Tracked:
        return Tracked(v, marker, reference, as_of)

    likely = cite(statistics.median(values))
    if len(values) < 2:
        few = Tracked.unknown(FEW_RECORDS)
        return RateInput("History", few, likely, few, reference, as_of, len(values))
    return RateInput(
        "History", cite(min(values)), likely, cite(max(values)), reference, as_of, len(values)
    )


def bid_input(
    low: Tracked, likely: Tracked, high: Tracked, source: str, as_of: date | None
) -> RateInput:
    """An estimator's figure with its source and as-of date (evidence class Judgment)."""
    if not source.strip() or as_of is None:
        raise _refuse("a bid-time rate needs its source and as-of date", "rate")
    return RateInput("BidInput", low, likely, high, source, as_of)


@dataclass(frozen=True)
class LineSpec:
    """One ROM line as built: an item, its quantity source and a rate (7.4g §4)."""

    cost_kind: str
    rate: RateInput
    item_id: str | None = None
    quantity_source: str | None = None
    qty: Tracked | None = None  # Calculated, or Owner on a unit-price bid, with its source
    unit: str = ""
    prod_rate: Tracked = field(default_factory=lambda: Tracked.unknown("not entered"))


# --- line math (T5 formulas, 7.6) ---


def _t(row: Any, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _figures(
    qty: Tracked, prod_rate: Tracked, kind: str, costs: Sequence[Tracked]
) -> tuple[Tracked, list[Tracked]]:
    """(labor hours, [amount low, likely, high]) for one line."""
    try:
        if kind == "Labor":
            hours = (qty / prod_rate).rounded()
            return hours, [(hours * c).rounded() for c in costs]
        if qty.marker is Marker.NOT_APPLICABLE:  # a budget-allowance line (R3)
            return Tracked.not_applicable(NOT_LABOR), list(costs)
        return Tracked.not_applicable(NOT_LABOR), [(qty * c).rounded() for c in costs]
    except NotApplicableFactor as exc:
        raise _refuse(f"Not applicable cannot be a factor (5.1): {exc}", "qty") from exc


def _confidence(rate: RateInput) -> str | None:
    """7.4g §7 (proposed): High = verified rate card or two or more history records."""
    if rate.kind == "RateCard":
        return "High" if rate.likely.marker is Marker.NONE else "Medium"
    if rate.kind == "History":
        return "High" if rate.records >= 2 else "Medium"
    return "Low" if rate.kind == "BidInput" else None


def _quantity(bid: Bid, spec: LineSpec) -> tuple[Tracked, str]:
    if spec.quantity_source is None:
        return Tracked.not_applicable("budget allowance: no quantities (R3)"), ""
    item = Item.objects.filter(bid=bid, item_id=spec.item_id or "").first()
    if item is None:
        raise _refuse(f"no item {spec.item_id} on this bid", "item_id")
    if spec.quantity_source == "Owner" and bid.routing.q4_payment == "Unit price":
        qty = spec.qty if spec.qty is not None else Tracked.unknown("not entered")
        if qty.marker is not Marker.UNKNOWN and not (qty.source_ref or "").strip():
            raise _refuse("an owner quantity needs its source", "qty")
        return qty, spec.unit
    inputs = estimate.LineInputs(spec.quantity_source, qty=spec.qty, unit=spec.unit)
    return estimate.cost_quantity(bid, item, inputs)


def _snapshot(rom: RomEstimate) -> dict[str, Any]:
    row = BidCaptureValue.objects.filter(
        bid_id=rom.bid_id, version_id=rom.version_id, field_id=SNAPSHOT_KEY
    ).first()
    return row.value_json if row is not None else {}


def _from_json(d: dict[str, Any] | None) -> Tracked:
    if not d:
        return Tracked.unknown("not in the bid-start ROM settings snapshot (4D.6)")
    value = None if d.get("value") is None else Decimal(d["value"])
    as_of = date.fromisoformat(d["as_of"]) if d.get("as_of") else None
    return Tracked(value, Marker(d.get("marker") or ""), d.get("source"), as_of, d.get("reason"))


def allowance(rom: RomEstimate) -> Tracked:
    """The ROM trade's Sub OH&P percent from the bid-start snapshot, or Unknown."""
    if not rom.ohp_trade.strip():
        return Tracked.unknown("no trade chosen for the Sub OH&P allowance")
    for trade, value in (_snapshot(rom).get("allowances") or {}).items():
        if trade.casefold() == rom.ohp_trade.strip().casefold():
            return _from_json(value)
    return Tracked.unknown("no Sub OH&P allowance for this trade in company ROM settings")


def mapped_class(rom: RomEstimate) -> str:
    """The mapped estimate class from the bid-start snapshot, or "Unknown" (AT-ROM10)."""
    band = (_snapshot(rom).get("bands") or {}).get(rom.rom_class) or {}
    return str(band.get("mapped_class") or "Unknown")


def _ohp_amounts(rom: RomEstimate, lines: Sequence[RomLine]) -> list[Tracked]:
    pct = allowance(rom)
    out = []
    for name in AMOUNTS:
        sub = total(_t(r, f"amount_{name}") for r in lines).as_tracked()
        try:
            out.append((sub * pct / HUNDRED).rounded())
        except NotApplicableFactor:
            out.append(Tracked.unknown("Not applicable allowance or subtotal"))
    return out


def _set_figures(row: RomLine, hours: Tracked, amounts: Sequence[Tracked]) -> None:
    setattr(row, "labor_hours", hours)  # noqa: B010 (TrackedField property)
    for name, value in zip(AMOUNTS, amounts, strict=True):
        setattr(row, f"amount_{name}", value)


def _finish(rom: RomEstimate, lines: list[RomLine], by: User) -> None:
    """Sub OH&P line, totals, evidence class and package revision; saves everything."""
    priced = [r for r in lines if r.cost_kind != OHP]
    ohp = next((r for r in lines if r.cost_kind == OHP), None)
    if ohp is None:
        ohp = RomLine(
            bid_id=rom.bid_id,
            version_id=rom.version_id,
            rom_id=rom.rom_id,
            line_no=len(priced) + 1,
            cost_kind=OHP,
            created_by=by,
        )
        setattr(ohp, "qty", Tracked.not_applicable("percent of the other lines"))  # noqa: B010
        setattr(ohp, "prod_rate", Tracked.not_applicable(NOT_LABOR))  # noqa: B010
        lines.append(ohp)
    pct = allowance(rom)
    shown = "Unknown" if pct.value is None else f"{pct.value.normalize():f}%"
    ohp.rate_reference = f"{pct.source_ref or 'Company ROM setting'}: {rom.ohp_trade} {shown}"
    for name in AMOUNTS:
        setattr(
            ohp, f"unit_cost_{name}", Tracked.not_applicable(f"percent of the other lines: {shown}")
        )
    _set_figures(ohp, Tracked.not_applicable(NOT_LABOR), _ohp_amounts(rom, priced))
    for name in AMOUNTS:
        setattr(rom, f"total_{name}", total(_t(r, f"amount_{name}") for r in lines).as_tracked())
    if any(_t(r, "amount_likely").marker is Marker.UNKNOWN for r in lines):
        rom.evidence_class = "Open item"
    elif any(r.rate_source_kind == "BidInput" for r in priced):
        rom.evidence_class = "Judgment"
    else:
        rom.evidence_class = "Calculation"
    package = TradePackage.objects.get(
        bid_id=rom.bid_id, version_id=rom.version_id, package_id=rom.package_id
    )
    current = scopeterms.current_revision(package)
    rom.package_revision = current.revision if current else ""
    try:
        with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
            rom.save()
            for row in lines:
                row.save()
    except IntegrityError as exc:
        raise _refuse(f"refused by the database: {exc}") from exc


def _check_team(bid: Bid, by: User) -> None:
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise _refuse("only the bid team may build or accept a ROM")


def _line(bid: Bid, version: Any, rom_id: str, n: int, spec: LineSpec, by: User) -> RomLine:
    """One priced line: quantity from its source, T5 formulas, the rate's own range."""
    qty, unit = _quantity(bid, spec)
    costs = (spec.rate.low, spec.rate.likely, spec.rate.high)
    hours, amounts = _figures(qty, spec.prod_rate, spec.cost_kind, costs)
    row = RomLine(
        bid=bid,
        version=version,
        rom_id=rom_id,
        line_no=n,
        item_id=spec.item_id,
        unit=unit,
        quantity_source=spec.quantity_source,
        cost_kind=spec.cost_kind,
        rate_source_kind=spec.rate.kind,
        rate_reference=spec.rate.reference,
        rate_as_of=spec.rate.as_of,
        history_count=spec.rate.records,
        confidence=_confidence(spec.rate),
        created_by=by,
    )
    setattr(row, "qty", qty)  # noqa: B010 (TrackedField property)
    prod = spec.prod_rate if spec.cost_kind == "Labor" else Tracked.not_applicable(NOT_LABOR)
    setattr(row, "prod_rate", prod)  # noqa: B010
    for name, cost in zip(AMOUNTS, costs, strict=True):
        setattr(row, f"unit_cost_{name}", cost)
    _set_figures(row, hours, amounts)
    return row


def _build(
    bid: Bid,
    package_id: str,
    rom_class: str,
    specs: Sequence[LineSpec],
    *,
    purpose: str,
    basis: str,
    by: User,
    ohp_trade: str,
) -> RomEstimate:
    _check_team(bid, by)
    version = latest_version(bid)
    if (
        version is None
        or not TradePackage.objects.filter(bid=bid, version=version, package_id=package_id).exists()
    ):
        raise _refuse(f"no trade package {package_id} on the latest version", "package_id")
    seq = RomEstimate.objects.filter(bid=bid, version=version).count() + 1
    rom = RomEstimate(
        bid=bid,
        version=version,
        rom_id=f"ROM-{seq:03d}",
        package_id=package_id,
        purpose=purpose,
        rom_class=rom_class,
        basis=basis,
        prepared_by=by,
        ohp_trade=ohp_trade,
        created_by=by,
    )
    lines = [_line(bid, version, rom.rom_id, n, spec, by) for n, spec in enumerate(specs, 1)]
    _finish(rom, lines, by)
    return rom


def build_r1(
    bid: Bid,
    package_id: str,
    specs: Sequence[LineSpec],
    *,
    purpose: str,
    basis: str,
    by: User,
    ohp_trade: str = "",
) -> RomEstimate:
    """R1 Quantity-based: every line an item with a quantity source and a rate (7.4g §3)."""
    if not specs or any(s.item_id is None or s.quantity_source is None for s in specs):
        raise _refuse("an R1 ROM quantifies every line by Item ID", "lines")
    return _build(
        bid,
        package_id,
        "R1 Quantity-based",
        specs,
        purpose=purpose,
        basis=basis,
        by=by,
        ohp_trade=ohp_trade,
    )


def build_r2(
    bid: Bid,
    package_id: str,
    driver: LineSpec,
    *,
    purpose: str,
    basis: str,
    by: User,
    ohp_trade: str = "",
) -> RomEstimate:
    """R2 Unit-cost from history: one package-level unit cost × one driving quantity."""
    if driver.rate.kind != "History" or driver.item_id is None:
        raise _refuse("an R2 ROM is history records × one driving quantity", "rate")
    return _build(
        bid,
        package_id,
        "R2 Unit-cost from history",
        [driver],
        purpose=purpose,
        basis=basis,
        by=by,
        ohp_trade=ohp_trade,
    )


def build_r3(
    bid: Bid,
    package_id: str,
    budget: RateInput,
    *,
    purpose: str,
    basis: str,
    by: User,
    ohp_trade: str = "",
) -> RomEstimate:
    """R3 Budget allowance: low, likely and high entered with a basis; no quantities.
    TODO(design): 7.4g R3 names low and high only; a likely figure is entered too (a plug
    needs a usable likely total, 7.4g §6)."""
    if budget.kind != "BidInput":
        raise _refuse("an R3 budget is entered with its basis (bid-time input)", "rate")
    spec = LineSpec("Other", budget)
    return _build(
        bid,
        package_id,
        "R3 Budget allowance",
        [spec],
        purpose=purpose,
        basis=basis,
        by=by,
        ohp_trade=ohp_trade,
    )


# --- reading, staleness, accepting ---


def lines(rom: RomEstimate) -> list[RomLine]:
    """The ROM's lines by number, the Sub OH&P line last (add_line numbers after it)."""
    found = RomLine.objects.filter(
        bid_id=rom.bid_id, version_id=rom.version_id, rom_id=rom.rom_id
    ).order_by("line_no")
    return sorted(found, key=lambda r: r.cost_kind == OHP)


def add_line(rom: RomEstimate, spec: LineSpec, *, by: User) -> RomLine:
    """Adds one priced line to a current Draft R1 ROM that is not a plug and works the
    Sub OH&P line, totals and evidence class out again (B56: an accepted EST-15 line).
    TODO(design): 7.4g gives no rule for adding lines to a ROM; only a Draft R1 one, and
    an item and cost kind already on the ROM is refused."""
    _check_team(rom.bid, by)
    if rom.rom_class != "R1 Quantity-based" or spec.item_id is None:
        raise _refuse("lines are added only to an R1 ROM, by Item ID", "lines")
    if rom.purpose == "Plug" or status(rom) != "Draft":
        raise _refuse(f"{rom.rom_id} is not a current Draft ROM ({status(rom)})")
    found = lines(rom)
    if any(r.item_id == spec.item_id and r.cost_kind == spec.cost_kind for r in found):
        raise _refuse(f"{spec.item_id} {spec.cost_kind} is already on {rom.rom_id}", "item_id")
    n = max(r.line_no for r in found) + 1
    row = _line(rom.bid, rom.version, rom.rom_id, n, spec, by)
    rom.updated_by = by
    _finish(rom, [*found, row], by)
    return row


def _takeoff_now(rom: RomEstimate, row: RomLine) -> Tracked:
    found = estimate._lookup[0](rom.bid, row.item_id or "") if estimate._lookup else None
    return found[0] if found is not None else Tracked.unknown(estimate.NO_TAKEOFF)


def stale_reasons(rom: RomEstimate) -> list[str]:
    """Why the ROM no longer matches its inputs (7.4g §5 "Recomputation", AT-ROM7)."""
    out = []
    package = TradePackage.objects.get(
        bid_id=rom.bid_id, version_id=rom.version_id, package_id=rom.package_id
    )
    current = scopeterms.current_revision(package)
    if (current.revision if current else "") != rom.package_revision:
        out.append(f"package {rom.package_id} has a new revision")
    for row in lines(rom):
        if row.quantity_source != "Takeoff":
            continue
        now, was = _takeoff_now(rom, row), _t(row, "qty")
        if (now.value, now.marker) != (was.value, was.marker):
            out.append(f"takeoff quantity of {row.item_id} changed")
    return out


def status(rom: RomEstimate) -> str:
    """The stored status, or "Stale" when a Draft or Accepted ROM's inputs changed."""
    if rom.status in ("Draft", "Accepted") and stale_reasons(rom):
        return "Stale"
    return rom.status


def accept(rom: RomEstimate, *, by: User) -> RomEstimate:
    """A person accepts a Draft ROM; earlier Accepted ROMs of the package and purpose are
    superseded (never deleted). A stale ROM is recomputed first."""
    _check_team(rom.bid, by)
    if rom.purpose == "Plug":  # 7.4g CHECK: a Plug ROM is accepted by its approval (B55b)
        raise _refuse("a Plug ROM is accepted only by the Pricing Approver's approval")
    if status(rom) != "Draft":
        raise _refuse(f"only a current Draft ROM can be accepted (this one is {status(rom)})")
    older = RomEstimate.objects.filter(
        bid_id=rom.bid_id,
        version_id=rom.version_id,
        package_id=rom.package_id,
        purpose=rom.purpose,
        status="Accepted",
    )
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        for row in older:
            row.status, row.updated_by = "Superseded", by
            row.save()
        rom.status, rom.updated_by = "Accepted", by
        rom.save()
    return rom


def recompute(rom: RomEstimate, *, by: User) -> RomEstimate:
    """Works the ROM out again from current quantities and its stored rates; back to Draft."""
    _check_team(rom.bid, by)
    if rom.status == "Superseded":
        raise _refuse("a superseded ROM is kept as it was")
    found = lines(rom)
    for row in found:
        if row.cost_kind == OHP:
            continue
        if row.quantity_source == "Takeoff":
            setattr(row, "qty", _takeoff_now(rom, row))  # noqa: B010
        costs = [_t(row, f"unit_cost_{n}") for n in AMOUNTS]
        hours, amounts = _figures(_t(row, "qty"), _t(row, "prod_rate"), row.cost_kind, costs)
        _set_figures(row, hours, amounts)
        row.updated_by = by
    rom.status, rom.updated_by = "Draft", by
    _finish(rom, found, by)
    return rom


def totals(rom: RomEstimate) -> dict[str, Total]:
    """Low / likely / high as 5.1 Totals: a known subtotal plus an unpriced count."""
    found = lines(rom)
    return {n: total(_t(r, f"amount_{n}") for r in found) for n in AMOUNTS}


def output(rom: RomEstimate) -> dict[str, Any]:
    """The ROM header (7.4g §4) with its mapped estimate class (AT-ROM10). Internal only."""
    return {
        "package": rom.package_id,
        "purpose": rom.purpose,
        "class": rom.rom_class,
        "mapped_class": mapped_class(rom),
        "basis": rom.basis,
        "preparer": rom.prepared_by.username,
        "evidence_class": rom.evidence_class,
        "status": status(rom),
        "totals": totals(rom),
    }


# --- quote check (7.4g §5) ---


@dataclass(frozen=True)
class QuoteCheck:
    """T7 "ROM likely", "ROM range" and "Variance" for one quote, with the flag."""

    rom_id: str | None
    low: Tracked
    likely: Tracked
    high: Tracked
    variance: Tracked
    flag: str

    @property
    def message(self) -> str:
        return FLAG_TEXT[self.flag]


def package_rom(bid_id: Any, package_id: str) -> RomEstimate | None:
    """The package's newest Accepted ROM on the bid's latest version."""
    bid = Bid.objects.get(pk=bid_id)
    version = latest_version(bid)
    return (
        RomEstimate.objects.filter(
            bid=bid, version=version, package_id=package_id, status="Accepted"
        )
        .order_by("-prepared_at", "-rom_id")
        .first()
    )


def package_check(bid_id: Any, package_id: str) -> tuple[RomEstimate | None, str]:
    """The package's Accepted ROM and its status, read once per package (B55c1 T7 page)."""
    rom = package_rom(bid_id, package_id) if package_id else None
    return rom, status(rom) if rom is not None else ""


def quote_check(row: QuoteLevel, found: tuple[RomEstimate | None, str] | None = None) -> QuoteCheck:
    """Variance = (leveled − ROM likely) ÷ ROM likely, and the 7.4g flag (prompts only).
    found: package_check() already read for the row's package (no further queries)."""
    rom, rom_status = found if found is not None else package_check(row.bid_id, row.work_package)
    u = Tracked.unknown("no Accepted ROM for this package")
    if rom is None:
        return QuoteCheck(None, u, u, u, u, NO_CHECK)
    low, likely, high = (_t(rom, f"total_{n}") for n in AMOUNTS)
    leveled = _t(row, "leveled_amount")
    variance = u
    try:
        variance = ((leveled - likely) / likely).rounded()
    except NotApplicableFactor:
        pass
    if rom_status == "Stale":
        return QuoteCheck(rom.rom_id, low, likely, high, variance, STALE)
    try:
        below, above = low.ge(leveled), leveled.ge(high)
        if below is None or above is None:
            flag = NO_CHECK
        elif below and low.value != leveled.value:
            flag = BELOW
        elif above and leveled.value != high.value:
            flag = ABOVE
        else:
            flag = WITHIN
    except NotApplicableFactor:
        flag = NO_CHECK
    return QuoteCheck(rom.rom_id, low, likely, high, variance, flag)


def selection_guard(row: QuoteLevel) -> str | None:
    """A selected quote outside the ROM range needs a selection reason (Estimating §3.5)."""
    check = quote_check(row)
    if check.flag in (BELOW, ABOVE):
        return f"{check.message}: selecting a quote outside the ROM range needs a reason"
    return None


def load() -> None:
    """Called by apps.py: the T7 selection guard (AT-ROM4)."""
    quotes.register_selection_guard(selection_guard)
