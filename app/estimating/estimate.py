"""T5 estimate lines and their calculations (block B20a; design 7.4 estimate_line, 7.4b T5,
7.6, 4D.3 "Bid labor rates").

The Product 3 T5 formulas, in 5.1 Tracked arithmetic (Unknown never becomes zero, division
by zero is Unknown, Not applicable adds nothing to a sum and is refused as a factor):

    Labor Hours  N  = Quantity / Production Rate (units per labor-hour)
    Labor Cost   T  = N * (Base Rate + Fringe) * (1 + Burden %)
    Material     X  = Quantity * Material Unit Cost
    Equipment    AD = Equipment Hours * Equipment Rate
    Direct Cost  AH = total(T, X, AD, Subcontract Cost, Other Direct Cost)

Base rate, fringe and burden % come from the bid rate table (typedsnapshots.bid_rates), never
the company rate card; each keeps the table row's source and as-of (7.6). A Takeoff quantity
is T4 Quantity with Waste, looked up and never retyped: app.takeoff.estimatelinks registers it
(B95); with no takeoff line it is Unknown.

TODO(design): 7.6 "Calculated quantity with its formula and source": the formula and source
are the quantity's own source text (no column in 7.4), required.
TODO(design): 7.6 "Owner bid quantities ... never to cost the work": an Owner line's cost
quantity is Unknown.
TODO(design): 7.4b T5 "Rates cite the wage decision when one applies, else Not verified":
whether one applies needs 7.4d (R-10); a line with no Wage Decision ID/Mod carries base rate
and fringe as Not verified.
TODO(design): 5.1 refuses Not applicable as a factor and 7.4b T5 counts a Not applicable
component "with a reason": a component is Not applicable when its driving input is (labor:
production rate, material: unit cost, equipment: hours); any other Not applicable factor is
refused.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from django.db import transaction

from app.core import items
from app.core.audit import audit_context
from app.core.models import BusinessUnit, Item, ItemOrigin, ItemStatus, User
from app.estimating import evaluation
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    CONFIDENCE,
    LINE_MARKERS,
    QTY_SOURCES,
    Bid,
    BidVersion,
    EstimateLine,
    ScopeAssignment,
    WageDecision,
    WageNotApplicable,
)
from app.estimating.typedsnapshots import bid_rates
from app.rules.tracked import Marker, NotApplicableFactor, Total, Tracked, total

TOTAL_LABEL = "Estimate direct cost (T5)"
ONE = Tracked(Decimal(1), Marker.NONE)
NO_TAKEOFF = "no T4 takeoff line for this item"
OWNER_QTY = "Owner quantity is used only on the bid form (T10), never to cost the work (7.6)"
NO_WAGE_DECISION = "no wage decision cited (7.4b T5)"

# Plain T5 columns a caller may set (everything else is Tracked input or calculated).
TEXT_COLUMNS = (
    "takeoff_rev",
    "bid_item",
    "work_package",
    "cost_code",
    "description",
    "crew_id",
    "prod_basis",
    "wage_class",
    "wage_decision",
    "mat_quote_id",
    "equip_id",
    "equip_includes",
    "sub_level_id",
    "basis_notes",
    "confidence",
    "marker",
)

type QuantityLookup = Callable[[Bid, str], tuple[Tracked, str] | None]
_lookup: list[QuantityLookup] = []


def register_quantity_lookup(fn: QuantityLookup | None) -> None:
    """The takeoff block registers T4 Quantity with Waste and Unit by Item ID (None clears)."""
    _lookup.clear()
    if fn is not None:
        _lookup.append(fn)


# 7.4d (B59b): fn(bid, wage_class, wage_decision) → (base rate, fringe) from the named wage
# decision, or None to use the bid rate row (wagedecisions.line_wage).
type WageRates = Callable[[Bid, str, str], tuple[Tracked, Tracked] | None]
_wage: list[WageRates] = []


def register_wage_rates(fn: WageRates | None) -> None:
    """Block B59b registers the wage-decision rates (None clears)."""
    _wage.clear()
    if fn is not None:
        _wage.append(fn)


def _unknown(reason: str) -> Tracked:
    return Tracked.unknown(reason)


@dataclass(frozen=True)
class LineInputs:
    """What a person enters on a T5 line. qty and unit only for a Calculated quantity."""

    quantity_source: str
    prod_rate: Tracked = field(default_factory=lambda: _unknown("not entered"))
    mat_unit_cost: Tracked = field(default_factory=lambda: _unknown("not entered"))
    equip_hours: Tracked = field(default_factory=lambda: _unknown("not entered"))
    equip_rate: Tracked = field(default_factory=lambda: _unknown("not entered"))
    sub_cost: Tracked = field(default_factory=lambda: _unknown("not entered"))
    odc: Tracked = field(default_factory=lambda: _unknown("not entered"))
    qty: Tracked | None = None
    unit: str = ""
    texts: Mapping[str, str] = field(default_factory=dict)
    business_unit: str | None = None
    estimator: User | None = None
    mat_asof: date | None = None
    equip_owned: bool | None = None


@dataclass(frozen=True)
class Rate:
    """A bid rate table row as a T5 line uses it."""

    base_rate: Tracked
    fringe: Tracked
    burden_pct: Tracked


def none_applies(bid: Bid) -> WageNotApplicable | None:
    """The standing "No wage decision applies" record (BS-058); None once the bid holds a
    wage decision."""
    if WageDecision.objects.filter(bid=bid).exists():
        return None
    return WageNotApplicable.objects.filter(bid=bid, withdrawn_on__isnull=True).first()


def line_rate(bid: Bid, wage_class: str, wage_decision: str) -> Rate:
    """Base rate, fringe and burden % for a wage class from the bid's own rate table, each
    with the row's source ("Company rate card – <card>" or "Bid rate") and as-of; base rate
    and fringe come from the named wage decision once the bid holds one (7.4d, B59b)."""
    wage = _wage[0](bid, wage_class, wage_decision) if _wage else None
    row = next((r for r in bid_rates(bid) if wage_class and r.key == wage_class), None)
    if row is None:
        missing = _unknown(f"no bid rate for wage class {wage_class or '(blank)'}")
        return Rate(*(wage or (missing, missing)), missing)
    source = f"{row.source} – {row.card_name}"

    cleared = none_applies(bid) is not None

    def cite(t: Tracked, wage: bool) -> Tracked:
        t = replace(t, source_ref=source, as_of=row.as_of)
        if wage and not cleared and t.marker is Marker.NONE:
            return replace(t, marker=Marker.NOT_VERIFIED, reason=NO_WAGE_DECISION)
        return t

    burden = cite(getattr(row, "burden_pct"), False)  # noqa: B009 (TrackedField property)
    if wage is not None:  # 7.4d rule 1: base rate and fringe from the wage decision
        return Rate(wage[0], wage[1], burden)
    return Rate(
        cite(getattr(row, "base_rate"), True),  # noqa: B009
        cite(getattr(row, "fringe"), True),  # noqa: B009
        burden,
    )


def _component(driver: Tracked, label: str, calc: Callable[[], Tracked]) -> Tracked:
    if driver.marker is Marker.NOT_APPLICABLE:
        return Tracked.not_applicable(driver.reason or label)
    try:
        return calc()
    except NotApplicableFactor as exc:
        raise GridInputError({label: f"Not applicable cannot be a factor (5.1): {exc}"}) from exc


def compute(qty: Tracked, inputs: LineInputs, rate: Rate) -> dict[str, Tracked]:
    """The T5 formula columns (7.6) from a cost quantity, the inputs and the line's rate."""
    if qty.marker is Marker.NOT_APPLICABLE:
        raise GridInputError({"qty": "a quantity cannot be Not applicable (5.1 factor)"})
    hours = _component(inputs.prod_rate, "prod_rate", lambda: qty / inputs.prod_rate)
    labor = _component(
        inputs.prod_rate,
        "labor_cost",
        lambda: hours * (rate.base_rate + rate.fringe) * (ONE + rate.burden_pct),
    )
    mat = _component(inputs.mat_unit_cost, "mat_unit_cost", lambda: qty * inputs.mat_unit_cost)
    equip = _component(
        inputs.equip_hours, "equip_rate", lambda: inputs.equip_hours * inputs.equip_rate
    )
    direct = total([labor, mat, equip, inputs.sub_cost, inputs.odc]).as_tracked()
    return {
        "labor_hours": hours,
        "base_rate": rate.base_rate,
        "fringe": rate.fringe,
        "burden_pct": rate.burden_pct,
        "labor_cost": labor,
        "mat_cost": mat,
        "equip_cost": equip,
        "direct_cost": direct,
    }


def cost_quantity(bid: Bid, item: Item, inputs: LineInputs) -> tuple[Tracked, str]:
    """The line's cost quantity and unit by Quantity Source (7.6 quantity basis, C-11)."""
    src = inputs.quantity_source
    if src not in QTY_SOURCES:
        raise GridInputError({"quantity_source": f"must be one of {', '.join(QTY_SOURCES)}"})
    found = _lookup[0](bid, item.item_id) if _lookup and src == "Takeoff" else None
    # 8.9.4: only a linked total gives an item that is not from the takeoff a takeoff quantity
    if item.origin == ItemOrigin.EST and src != "Calculated" and found is None:
        raise GridInputError({"quantity_source": "an -EST item has no takeoff line: Calculated"})
    if src == "Takeoff":
        if item.origin != ItemOrigin.TAKEOFF and found is None:
            raise GridInputError({"quantity_source": "Takeoff needs a takeoff item"})
        return found if found is not None else (_unknown(NO_TAKEOFF), "")
    if src == "Owner":
        return _unknown(OWNER_QTY), ""
    qty = inputs.qty if inputs.qty is not None else _unknown("not entered")
    if qty.marker is not Marker.UNKNOWN and not (qty.source_ref or "").strip():
        raise GridInputError({"qty": "a Calculated quantity needs its formula and source"})
    return qty, inputs.unit


def _check_texts(texts: Mapping[str, str]) -> None:
    errors = {k: "not a T5 text column" for k in texts if k not in TEXT_COLUMNS}
    if texts.get("confidence", "") not in ("", *CONFIDENCE):
        errors["confidence"] = f"must be one of {', '.join(CONFIDENCE)}"
    if texts.get("marker", "") not in ("", *LINE_MARKERS):
        errors["marker"] = f"must be one of {', '.join(LINE_MARKERS)}"
    if errors:
        raise GridInputError(errors)


SELF_PERFORMED = {
    "labor_cost": "prod_rate",
    "mat_cost": "mat_unit_cost",
    "equip_cost": "equip_hours",
}


def service_quote_item(bid: Bid, item_id: str) -> bool:
    """7.4f F-10: the item's scope assignment on the latest version is "Service quote"."""
    version = bid.versions.order_by("-seq").first()
    return ScopeAssignment.objects.filter(
        bid=bid, version=version, item_id=item_id, performer="Service quote"
    ).exists()


def _service_line(calc: Mapping[str, Tracked]) -> None:
    """7.4f F-10 / 8.6: a Service quote item carries no self-performed labor, material or
    equipment cost; those columns are locked to Not applicable (AT-SC6)."""
    errors = {
        driver: f"{name.replace('_', ' ')}: Not applicable on a Service quote item (7.4f F-10)"
        for name, driver in SELF_PERFORMED.items()
        if calc[name].marker is not Marker.NOT_APPLICABLE
    }
    if errors:
        raise GridInputError(errors)


def new_est_item(bid: Bid, prefix: str, description: str, *, by: User) -> Item:
    """BS-012 (6.2): an item estimated with no takeoff line, <PKG>-<NNNN>-EST."""
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team may add estimate items"})
    if not description.strip():
        raise GridInputError({"description": "say what the item is"})
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        try:
            item_id = items.next_suffixed_id(bid.bid_id, prefix.strip().upper(), "-EST")
        except ValueError as exc:
            raise GridInputError({"prefix": str(exc)}) from exc
        return items.create_item(
            bid_id=bid.bid_id, item_id=item_id, origin=ItemOrigin.EST,
            description=description.strip(), current_rev="", created_by=by,
        )  # fmt: skip


# B136: fn(bid, by) after a T5 line is saved: the T6 bases and the T10 bid form follow it.
type AfterSave = Callable[[Bid, User], None]
_after_save: list[AfterSave] = []


def register_after_save(fn: AfterSave | None) -> None:
    _after_save.clear()
    if fn is not None:
        _after_save.append(fn)


# TODO(design): 7.6 does not say whether a negative input is allowed. Refused (BS-062): a
# deduct is priced as a change or a markup, never as negative hours, rates or costs.
NOT_NEGATIVE = ("prod_rate", "mat_unit_cost", "equip_hours", "equip_rate", "sub_cost", "odc")
NEGATIVE = "cannot be negative"


def _below_zero(value: object) -> bool:
    return isinstance(value, Tracked) and value.value is not None and value.value < 0


@transaction.atomic
def save_line(bid: Bid, item_id: str, inputs: LineInputs, *, by: User) -> EstimateLine:
    """Create or change the T5 line for an item: recompute every formula column and save the
    row once (change-logged, bid revision bumped). Refused (GridInputError) for a person not
    on the bid team, an unknown or superseded item, or input the formulas refuse."""
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team may edit estimate lines"})
    item = Item.objects.filter(bid=bid, item_id=item_id).first()
    if item is None or item.status != ItemStatus.ACTIVE:
        raise GridInputError({"item_id": "not an Active item of this bid"})
    _check_texts(inputs.texts)
    if inputs.business_unit and not BusinessUnit.objects.filter(code=inputs.business_unit):
        raise GridInputError({"business_unit": "not a business unit"})
    if below := {n: NEGATIVE for n in NOT_NEGATIVE if _below_zero(getattr(inputs, n))}:
        raise GridInputError(below)
    return _store(bid, item, inputs, by)


def _store(
    bid: Bid, item: Item, inputs: LineInputs, by: User, *, last: bool = True
) -> EstimateLine:
    """last False: more lines of the same change follow, so what is worked out after a save
    waits; the caller then calls after_save() once."""
    item_id = item.item_id
    qty, unit = cost_quantity(bid, item, inputs)
    texts = {k: inputs.texts.get(k, "") for k in TEXT_COLUMNS}
    calc = compute(qty, inputs, line_rate(bid, texts["wage_class"], texts["wage_decision"]))
    if service_quote_item(bid, item_id):
        _service_line(calc)

    line = EstimateLine.objects.filter(bid=bid, item_id=item_id).first()
    if line is None:
        line = EstimateLine(bid=bid, item_id=item_id, created_by=by)
    else:
        line.updated_by = by
    for k, v in texts.items():
        setattr(line, k, v)
    line.quantity_source = inputs.quantity_source
    line.unit = unit
    line.business_unit_id = inputs.business_unit or None
    line.estimator = inputs.estimator
    line.mat_asof = inputs.mat_asof
    line.equip_owned = inputs.equip_owned
    values = {
        "qty": qty,
        "prod_rate": inputs.prod_rate,
        "mat_unit_cost": inputs.mat_unit_cost,
        "equip_hours": inputs.equip_hours,
        "equip_rate": inputs.equip_rate,
        "sub_cost": inputs.sub_cost,
        "odc": inputs.odc,
        **calc,
    }
    for k, t in values.items():
        setattr(line, k, t)
    line.save()
    if last:
        after_save(bid, by)
    return line


def after_save(bid: Bid, by: User) -> None:
    for after in _after_save:
        after(bid, by)


def inputs_of(line: EstimateLine) -> LineInputs:
    """A saved line's own inputs, to work it out again as it is."""
    calculated = line.quantity_source == "Calculated"
    return LineInputs(
        quantity_source=line.quantity_source,
        **{name: getattr(line, name) for name in INPUT_COLUMNS},
        qty=getattr(line, "qty") if calculated else None,  # noqa: B009 (TrackedField)
        unit=line.unit if calculated else "",
        texts={k: getattr(line, k) for k in TEXT_COLUMNS},
        business_unit=line.business_unit_id,
        estimator=line.estimator,
        mat_asof=line.mat_asof,
        equip_owned=line.equip_owned,
    )


def use_wage_decision(bid: Bid, line: EstimateLine, text: str, *, by: User) -> EstimateLine:
    """Name another wage decision on a line and work it out again from its own inputs (B139)."""
    calculated = line.quantity_source == "Calculated"
    inputs = LineInputs(
        quantity_source=line.quantity_source,
        **{name: getattr(line, name) for name in INPUT_COLUMNS},
        qty=getattr(line, "qty") if calculated else None,  # noqa: B009 (TrackedField)
        unit=line.unit if calculated else "",
        texts={k: getattr(line, k) for k in TEXT_COLUMNS} | {"wage_decision": text},
        business_unit=line.business_unit_id,
        estimator=line.estimator,
        mat_asof=line.mat_asof,
        equip_owned=line.equip_owned,
    )
    return save_line(bid, line.item_id, inputs, by=by)


def _closed(bid: Bid) -> bool:
    """As repricing.refresh(): the latest version is submitted, decided or withdrawn."""
    from app.estimating.repricing import CLOSED  # noqa: PLC0415 (repricing imports this module)

    version = BidVersion.objects.filter(bid=bid).order_by("-seq").first()
    return version is not None and version.status in CLOSED


def refresh_takeoff_quantity(bid: Bid, item_id: str, *, by: User) -> EstimateLine | None:
    """B95: a changed T4 line reaches the item's Takeoff-sourced T5 line, as the T5 formula
    H = INDEX(T4!S, ...) does in the workbook (7.4b, 7.6): the line is worked out again from
    its own inputs (change-logged, bid revision bumped). None when there is no such line or
    the item is no longer Active; a refusal leaves the line as it was. A submitted, decided or
    withdrawn bid keeps the estimate it was submitted with (BS-112)."""
    if _closed(bid):
        return None
    line = EstimateLine.objects.filter(bid=bid, item_id=item_id, quantity_source="Takeoff").first()
    item = Item.objects.filter(bid=bid, item_id=item_id).first()
    if line is None or item is None or item.status != ItemStatus.ACTIVE:
        return None
    inputs = LineInputs(
        quantity_source="Takeoff",
        **{name: getattr(line, name) for name in INPUT_COLUMNS},
        texts={k: getattr(line, k) for k in TEXT_COLUMNS},
        business_unit=line.business_unit_id,
        estimator=line.estimator,
        mat_asof=line.mat_asof,
        equip_owned=line.equip_owned,
    )
    try:
        with transaction.atomic():
            return _store(bid, item, inputs, by)
    except GridInputError:
        return None


INPUT_COLUMNS = ("prod_rate", "mat_unit_cost", "equip_hours", "equip_rate", "sub_cost", "odc")


def lines(bid: Bid) -> list[EstimateLine]:
    return list(EstimateLine.objects.filter(bid=bid).order_by("item_id"))


def direct_cost_total(bid: Bid) -> Total:
    """5.1 total() of every line's Total Direct Cost, in one query (AT-X4); Unknown lines
    are counted as unpriced, never zero."""
    return total(getattr(line, "direct_cost") for line in lines(bid))  # noqa: B009


def load() -> None:
    """Called by apps.py: register the T5 total with the evaluation service (B18b)."""
    evaluation.register_total(TOTAL_LABEL, direct_cost_total)
