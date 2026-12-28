"""Service-quote header, T5-S lines and pricing (design 7.11 steps 1 and 4, 7.4b T5-S, 7.5).

- open_quote(bid_id, intake, by=): the bid team adds the ServiceQuote header to a bid.
- compute(values): T5-S Q = O*P and AB = Q+R+S+T+V+X+Y+AA in 5.1 Tracked arithmetic; any
  Unknown operand gives Unknown, a Not applicable component adds nothing (as T5 AH).
- save_line(bid, item_id, inputs, by=): item_id None creates the next SVC-<NNNN> item
  (6.2, 7.11 "Item IDs with the prefix SVC-") and its line; else changes that line. Every
  formula column is recomputed on each save.
- lines(bid), unknown_intake(line): the 4D.4 G per-line intake still Unknown.
- price_quote(bid, terms): the quote's price through its B23 strategy (7.11 step 4).

TODO(design): 7.11 step 4 "Unit Price strategy for per-part pricing (quantity = customer
RFQ or PO quantity, extended at the per-part rate)": each line is one B23 bid line with
selling price = AB and owner and internal quantity = F, so per-part rate = AB / F, rounded
by the buyer's rule (Unknown without one, 7.5).
TODO(design): 7.11 T&M "for field service": B23's T&M takes labor (rate, hours) and
materials with handling; T5-S has no materials column, so every non-labor cost element of
a line (R, S, T, V, X, Y, AA) is passed as a material cost. Lump Sum: price = sum of AB.
TODO(design): 7.11 / 7.4b give B and C (Customer, RFQ/PO Ref) on every line and the header
holds them too: a line keeps what was typed; nothing is copied from the header.
"""

import uuid
from collections.abc import Mapping

from django.db import IntegrityError, transaction

from app.core.audit import audit_context
from app.core.items import create_item, next_item_id
from app.core.models import Item, ItemOrigin, ItemStatus, User
from app.estimating.grids import team_people
from app.estimating.models import Bid
from app.estimating.pricing import BidformLine, PricingContext, TmLabor, strategy_for
from app.rules.contracts import Marker, NotApplicableFactor
from app.rules.tracked import Tracked, total
from app.servicequote.contracts import (
    TEXT_COLUMNS,
    TOTAL_COLUMNS,
    TRACKED_INPUTS,
    LineCosts,
    LineInputs,
    LineMarker,
    LineRefused,
    PricedServiceLine,
    PricingTerms,
    Process,
    QuoteIntake,
    QuotePrice,
    QuoteRefused,
    QuoteStrategy,
    ShopField,
    TestType,
)
from app.servicequote.models import CleaningTrial, ServiceLine, ServiceQuote

PREFIX = "SVC"
LISTS: Mapping[str, tuple[str, ...]] = {
    "process": tuple(p.value for p in Process),
    "test_type": tuple(t.value for t in TestType),
    "shop_field": tuple(s.value for s in ShopField),
    "marker": tuple(m.value for m in LineMarker if m.value),
}
# 4D.4 G: required per T5-S line, blocking the service-quote release (checked by T12-S).
INTAKE: Mapping[str, str] = {
    "customer_spec": "Required Specification",
    "cleanliness_requirement": "Cleanliness Requirement",
    "test_pressure": "Test Pressure",
    "test_medium": "Test Medium",
}


def require_team(bid: Bid, by: User) -> None:
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise QuoteRefused("only the bid team may change a service quote")


def quote_of(bid: Bid) -> ServiceQuote:
    found = ServiceQuote.objects.filter(bid=bid).first()
    if found is None:
        raise QuoteRefused("this bid is not a service quote (no 7.11 intake)")
    return found


def open_quote(bid_id: uuid.UUID, intake: QuoteIntake, *, by: User) -> uuid.UUID:
    """Add (or change) the service-quote header of a bid; the customer is required."""
    bid = Bid.objects.get(bid_id=bid_id)
    require_team(bid, by)
    if not intake.customer.strip():
        raise QuoteRefused("the customer is required (7.11 step 1)")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        quote = ServiceQuote.objects.filter(bid=bid).first()
        if quote is None:
            quote = ServiceQuote(bid=bid, created_by=by)
        else:
            quote.updated_by = by
        quote.customer = intake.customer.strip()
        quote.rfq_po_ref = intake.rfq_po_ref
        quote.po_terms = intake.po_terms
        quote.strategy = intake.strategy.value if intake.strategy else ""
        quote.save()
    return bid.bid_id


def _value(values: Mapping[str, Tracked], name: str) -> Tracked:
    return values.get(name) or Tracked.unknown("not entered")


def compute(values: Mapping[str, Tracked]) -> LineCosts:
    """Q and AB (7.4b T5-S). A Not applicable hours or rate makes Q Not applicable only
    when both are; one Not applicable factor is refused (5.1)."""
    hours, rate = _value(values, "labor_hours"), _value(values, "labor_rate")
    na = Marker.NOT_APPLICABLE
    if hours.marker is na and rate.marker is na:
        labor = Tracked.not_applicable(hours.reason or "no labor")
    else:
        try:
            labor = hours * rate
        except NotApplicableFactor as exc:
            msg = f"Not applicable cannot be a factor (5.1): {exc}"
            raise LineRefused({"labor_rate": msg}) from None
    parts = {"labor_cost": labor} | {n: _value(values, n) for n in TOTAL_COLUMNS[1:]}
    return LineCosts(labor, total(parts[n] for n in TOTAL_COLUMNS).as_tracked())


def _check(bid: Bid, inputs: LineInputs) -> None:
    errors = {k: "not a T5-S text column" for k in inputs.texts if k not in TEXT_COLUMNS}
    errors |= {
        k: "not a T5-S input column (formula columns are never typed)"
        for k in inputs.values
        if k not in TRACKED_INPUTS
    }
    for name, allowed in LISTS.items():
        if inputs.texts.get(name, "") not in ("", *allowed):
            errors[name] = f"must be one of {', '.join(allowed)}"
    trial = inputs.texts.get("trial_id", "")
    if trial and not CleaningTrial.objects.filter(quote_id=bid.bid_id, trial_id=trial):
        errors["trial_id"] = "not a cleaning trial of this quote"
    if errors:
        raise LineRefused(errors)


@transaction.atomic
def save_line(bid: Bid, item_id: str | None, inputs: LineInputs, *, by: User) -> str:
    """Create (item_id None) or change one T5-S line; returns its Item ID."""
    try:
        quote_of(bid)
        require_team(bid, by)
    except QuoteRefused as exc:
        raise LineRefused({"": str(exc)}) from None
    _check(bid, inputs)
    if below := {
        n: "cannot be negative"  # TODO(design): as estimate.NOT_NEGATIVE (BS-062)
        for n in TRACKED_INPUTS
        if (v := _value(inputs.values, n)).value is not None and v.value < 0
    }:
        raise LineRefused(below)
    costs = compute(inputs.values)
    with audit_context(person=str(by.pk), source="user"):
        if item_id is None:
            item_id = next_item_id(bid.bid_id, PREFIX)
            part = inputs.texts.get("part", "") or "service line"
            try:
                with transaction.atomic():
                    create_item(bid_id=bid.bid_id, item_id=item_id, origin=ItemOrigin.SVC,
                                description=part, current_rev="A", created_by=by)  # fmt: skip
            except IntegrityError:
                raise LineRefused({"": f"{item_id} was taken; save again"}) from None
            line = ServiceLine(bid=bid, item_id=item_id, created_by=by)
        else:
            item = Item.objects.filter(bid=bid, item_id=item_id).first()
            if item is None or item.status != ItemStatus.ACTIVE or item.origin != ItemOrigin.SVC:
                raise LineRefused({"item_id": "not an Active SVC- item of this quote"})
            line = ServiceLine.objects.filter(bid=bid, item_id=item_id).first() or ServiceLine(
                bid=bid, item_id=item_id, created_by=by
            )
            line.updated_by = by
        for name in TEXT_COLUMNS:
            setattr(line, name, inputs.texts.get(name, ""))
        for name in TRACKED_INPUTS:
            setattr(line, name, _value(inputs.values, name))
        setattr(line, "labor_cost", costs.labor_cost)  # noqa: B010 (TrackedField)
        setattr(line, "line_total", costs.line_total)  # noqa: B010
        line.save()
    return item_id


def lines(bid: Bid) -> list[ServiceLine]:
    return list(ServiceLine.objects.filter(bid=bid).order_by("item_id"))


def tracked(line: ServiceLine, name: str) -> Tracked:
    value: Tracked = getattr(line, name)
    return value


def unknown_intake(line: ServiceLine) -> list[str]:
    """4D.4 G intake still Unknown on the line (blank text, or an Unknown pressure)."""
    out = []
    for name, label in INTAKE.items():
        v = getattr(line, name)
        if (isinstance(v, Tracked) and v.value is None) or v == "":
            out.append(label)
    return out


def _context(
    strategy: QuoteStrategy, rows: list[ServiceLine], terms: PricingTerms
) -> PricingContext:
    line_totals = [tracked(r, "line_total") for r in rows]
    price = total(line_totals).as_tracked() if rows else Tracked.unknown("no service lines")
    bidform = tuple(
        BidformLine(
            r.item_id, tracked(r, "line_total"), tracked(r, "quantity"), tracked(r, "quantity")
        )  # fmt: skip
        for r in rows
    )
    labor = tuple(
        TmLabor(r.item_id, tracked(r, "labor_rate"), tracked(r, "labor_hours"))
        for r in rows
        if tracked(r, "labor_cost").marker is not Marker.NOT_APPLICABLE
    )
    materials = tuple(tracked(r, n) for r in rows for n in TOTAL_COLUMNS[1:])
    return PricingContext(
        payment_type=strategy.value,
        price=price,
        escalation_bearer=terms.escalation_bearer,
        bidform_lines=bidform,
        rounding=terms.rounding,
        tm_labor=labor,
        tm_materials=materials,
        material_handling=terms.material_handling,
        ceiling=terms.ceiling,
    )


def price_quote(bid: Bid, terms: PricingTerms, /) -> QuotePrice:
    """The quote's price by its strategy; no strategy chosen = Unknown with a HOLD."""
    quote = quote_of(bid)
    if not quote.strategy:
        hold = ("HOLD: pricing strategy not chosen (7.11 step 4)",)
        return QuotePrice(None, Tracked.unknown("pricing strategy not chosen"), findings=hold)
    strategy = QuoteStrategy(quote.strategy)
    impl = strategy_for(strategy.value)
    if impl is None:
        raise QuoteRefused(f"B23 strategy {strategy.value!r} is not registered")
    c = _context(strategy, lines(bid), terms)
    result = impl.price(c)
    na = Tracked.not_applicable("not a Unit Price quote")
    priced = tuple(
        PricedServiceLine(p.line_id, p.unit_rate, p.extended) for p in result.lines
    ) or tuple(PricedServiceLine(r.item_id, na, tracked(r, "line_total")) for r in lines(bid))
    findings = tuple(f"{f.kind.value}: {f.message}" for f in impl.validate(c))
    return QuotePrice(strategy, result.price, priced, findings)
