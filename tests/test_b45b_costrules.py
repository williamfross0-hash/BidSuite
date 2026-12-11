"""B45b: the 9.3 cost and quantity rules (design 9.3, 9.2a Purchasing and Quotes groups).

Done when: one named test per 9.3 bullet passes (no AT-P ID names 9.3):
- test_b45b_takeoff_quantity_used_as_delivered (bullet 1),
- test_b45b_known_subtotal_vs_complete_delivered_cost (bullet 2, with the government tax rule),
- test_b45b_one_estimate_basis_quote_per_included_item (bullet 3),
- test_b45b_variance_by_item_and_package_flagged (bullet 4),
- test_b45b_latest_order_date_back_scheduled (bullet 5).
SAMPLE data only.
"""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from test_b18a_steps import Team, _bid
from test_b20a_estimate import team  # noqa: F401
from test_b42a_purchasing import _awarded, _row, _takeoff, _v
from test_b43_vendors_quotes import OUTSIDE, _item, _started

from app.core.audit import audit_context
from app.estimating.contracts import FundingSource, RoutingAnswers
from app.estimating.models import Bid
from app.purchasing.buyout import (
    BASE,
    FLAG,
    FULLY,
    NO_THRESHOLD,
    PARTIALLY,
    UNPRICED,
    VARIANCE_UNKNOWN,
    estimate_totals,
    variance,
)
from app.purchasing.contracts import FallbackReason, Responsibility
from app.purchasing.initialbuild import start_purchasing
from app.purchasing.quoteprices import COMPLETE, PriceRefused, quote_cost, set_price
from app.purchasing.quotes import place_quote
from app.purchasing.schedule import ScheduleRefused, latest_order_date, set_schedule
from app.purchasing.selection import select_quote
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

pytestmark = pytest.mark.django_db
QUOTE = "SAMPLE quote letter"


def _d(value: str, src: str = QUOTE) -> Tracked:
    return Tracked(Decimal(value), Marker.NONE, source_ref=src)


def _na(reason: str = "SAMPLE: none on this quote") -> Tracked:
    return Tracked.not_applicable(reason)


def _quote(bid: Bid, item: str, by: str, slot: int = 1, name: str = OUTSIDE) -> str:
    """An outside-list quote (Prioritize mode, fallback reason given)."""
    q = place_quote(bid.bid_id, item, slot, supplier_name=name, by=by,
                    fallback_reason=FallbackReason.TOO_FEW)  # fmt: skip
    return q.quote_id


def _priced(bid: Bid, item: str, by: str, price: str, slot: int = 1, name: str = OUTSIDE,
            **more: Any) -> str:  # fmt: skip
    """A quote with every component known: 1 selling unit = 1 base unit, no minimum."""
    quote_id = _quote(bid, item, by, slot, name)
    values = {"unit_price": _d(price), "conversion": _d("1"), "minimum_order": _na(),
              "discounts": _na(), "freight": _d("0.00"), "other_charges": _na(),
              "tax": Tracked.known_zero("SAMPLE: resale certificate on file")}  # fmt: skip
    set_price(bid.bid_id, quote_id, by=by, **{**values, **more})
    return quote_id


def _edit(bid: Bid, item_id: str, by: str, **fields: Any) -> None:
    """A person's edit of the item's Identification / Decision fields (a grid page)."""
    row = _row(bid, item_id)
    for name, value in fields.items():
        setattr(row, name, value)
    with audit_context(person=by, source="SAMPLE grid"):
        row.save()


def test_b45b_takeoff_quantity_used_as_delivered(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B45B-1")
    documented = _v(_row(bid, item), "documented_qty")
    assert documented.value == Decimal("4.2")  # takeoff 4 EA with 5 % waste, as delivered
    quote_id = _priced(bid, item, by, "10.00")
    cost = quote_cost(bid.bid_id, quote_id)
    # required quantity = takeoff S unchanged; only the selling units ordered round up
    assert cost.order_qty.value == 5 and cost.extension.value == Decimal("50.00")
    assert cost.normalized_unit_price.value == Decimal("10.00")
    assert _v(_row(bid, item), "documented_qty") == documented  # never re-rounded
    # supplier pack (box of 10) and minimum order (2 boxes) at the quote level
    boxes = _quote(bid, item, by, 2, "SAMPLE Box Supply Co")
    set_price(bid.bid_id, boxes, by=by, unit_price=_d("90.00"), conversion=_d("10"),
              pack_content="SAMPLE box of 10", minimum_order=_d("2"))  # fmt: skip
    cost = quote_cost(bid.bid_id, boxes)
    assert cost.order_qty.value == Decimal(2) and cost.extension.value == Decimal("180.00")
    assert cost.normalized_unit_price.value == Decimal("9")
    with pytest.raises(PriceRefused):  # a factor is never Not applicable
        set_price(bid.bid_id, _quote(bid, item, by, 3, "SAMPLE Third Co"), by=by,
                  conversion=_na())  # fmt: skip


def test_b45b_known_subtotal_vs_complete_delivered_cost(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B45B-2")
    quote_id = _quote(bid, item, by)
    set_price(bid.bid_id, quote_id, by=by, unit_price=_d("10.00"), conversion=_d("1"),
              minimum_order=_na(), discounts=_na(), other_charges=_na())  # fmt: skip
    cost = quote_cost(bid.bid_id, quote_id)  # freight and tax not entered: Unknown
    assert cost.known_subtotal == Decimal("50.00") and cost.unknown_count == 2
    assert not cost.complete and cost.delivered.marker is Marker.UNKNOWN
    assert cost.label == "Known subtotal (2 component(s) Unknown)"
    set_price(bid.bid_id, quote_id, by=by, freight=_d("7.50"))  # a blank filled in later
    with pytest.raises(PriceRefused):  # a recorded value is never changed
        set_price(bid.bid_id, quote_id, by=by, unit_price=_d("9.00"))
    set_price(bid.bid_id, quote_id, by=by, tax=Tracked.known_zero("SAMPLE: resale cert"))
    cost = quote_cost(bid.bid_id, quote_id)
    assert cost.complete and cost.label == COMPLETE
    assert cost.delivered.value == Decimal("57.50")

    # government project: tax exemption never assumed (Federal bid)
    fed = _awarded(_bid(team, "SAMPLE-B45B-2F", routing=RoutingAnswers(
        FundingSource.DIRECT_FEDERAL, defense_buyer=False, dfars_clauses=False)))  # fmt: skip
    fed_item = _takeoff(fed, team).item_id
    start_purchasing(fed.bid_id, by=by)
    fed_quote = _quote(fed, fed_item, by)
    for assumed in (Tracked.known_zero("government job"), _na("government job")):
        with pytest.raises(PriceRefused, match="never assumed"):
            set_price(fed.bid_id, fed_quote, by=by, tax=assumed)
    documented = Tracked(Decimal(0), Marker.KNOWN_ZERO, source_ref="SAMPLE exemption cert",
                         reason="SAMPLE tax-exempt certificate in the contract")  # fmt: skip
    set_price(fed.bid_id, fed_quote, by=by, tax=documented)


def test_b45b_one_estimate_basis_quote_per_included_item(team: Team) -> None:  # noqa: F811
    bid, base, by = _started(team, "SAMPLE-B45B-3")
    first = _priced(bid, base, by, "20.00")  # 4.2 → 5 × 20 = 100
    second = _priced(bid, base, by, "16.00", slot=2, name="SAMPLE Second Co")  # 80
    select_quote(bid.bid_id, base, first, by=by)
    select_quote(bid.bid_id, base, second, by=by, estimate_basis=True)
    alt = _item(bid, by, "SAMPLE alternate 1 strainer")
    owner = _item(bid, by, "SAMPLE owner-furnished meter")
    partial = _item(bid, by, "SAMPLE base item, freight not quoted")
    unpriced = _item(bid, by, "SAMPLE base item, no quote")
    left_out = _item(bid, by, "SAMPLE item, inclusion not confirmed")
    for item_id in (alt, owner, partial, unpriced, left_out):
        _edit(bid, item_id, by, documented_qty=_d("1", "SAMPLE spec"))
    for item_id in (base, alt, owner, partial, unpriced):
        _edit(bid, item_id, by, include_in_estimate=True)
    _edit(bid, alt, by, alternate="Alternate 1")
    _edit(bid, owner, by, responsibility=Responsibility.OWNER_FURNISHED.value)
    for item_id, price in ((alt, "30.00"), (owner, "40.00"), (left_out, "999.00")):
        select_quote(bid.bid_id, item_id, _priced(bid, item_id, by, price), by=by)
    select_quote(bid.bid_id, partial, _priced(bid, partial, by, "5.00", freight=Tracked.unknown(
        "SAMPLE: freight to be quoted")), by=by)  # fmt: skip

    groups = {g.group: g for g in estimate_totals(bid.bid_id)}
    assert list(groups) == [BASE, "Alternate 1", Responsibility.OWNER_FURNISHED.value]
    base_total = groups[BASE]
    assert [i.quote_id for i in base_total.items if i.item_id == base] == [second]
    assert base_total.known_subtotal == Decimal("85.00")  # 80 + 5; slot 1 (100) not added
    assert base_total.delivered.marker is Marker.UNKNOWN  # partial and unpriced items
    assert (base_total.fully, base_total.partially, base_total.unpriced) == (1, 1, 1)
    states = {i.item_id: i.state for i in base_total.items}
    assert states == {base: FULLY, partial: PARTIALLY, unpriced: UNPRICED}
    assert groups["Alternate 1"].delivered.value == Decimal("30.00")
    assert groups[Responsibility.OWNER_FURNISHED.value].delivered.value == Decimal("40.00")
    assert all(left_out not in {i.item_id for i in g.items} for g in groups.values())


def test_b45b_variance_by_item_and_package_flagged(team: Team) -> None:  # noqa: F811
    bid, first, by = _started(team, "SAMPLE-B45B-4")
    second = _item(bid, by, "SAMPLE gate valve")
    third = _item(bid, by, "SAMPLE check valve, no quote selected")
    for item_id, amount in ((first, "40.00"), (second, "100.00"), (third, "10.00")):
        _edit(
            bid,
            item_id,
            by,
            include_in_estimate=True,
            work_package="SAMPLE WP-1",
            documented_qty=_d("1", "SAMPLE spec"),
            basis_amount=_d(amount, "SAMPLE T5"),
        )
    _edit(bid, third, by, work_package="SAMPLE WP-2")
    select_quote(bid.bid_id, first, _priced(bid, first, by, "50.00"), by=by)  # +10
    select_quote(bid.bid_id, second, _priced(bid, second, by, "98.00"), by=by)  # −2

    report = variance(bid.bid_id, threshold=_d("5.00", "SAMPLE company threshold"))
    rows = {v.key: v for v in report.items}
    assert (rows[first].variance.value, rows[first].flag) == (Decimal("10.00"), FLAG)
    assert (rows[second].variance.value, rows[second].flag) == (Decimal("-2.00"), "")
    assert rows[third].variance.marker is Marker.UNKNOWN  # no Selected quote: never zero
    assert rows[third].flag == VARIANCE_UNKNOWN
    packages = {v.key: v for v in report.packages}
    assert (packages["SAMPLE WP-1"].variance.value, packages["SAMPLE WP-1"].flag) == (
        Decimal("8.00"), FLAG)  # fmt: skip
    assert packages["SAMPLE WP-2"].flag == VARIANCE_UNKNOWN
    unset = {v.key: v.flag for v in variance(bid.bid_id).items}  # no threshold set
    assert unset[first] == unset[second] == NO_THRESHOLD


def test_b45b_latest_order_date_back_scheduled(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B45B-5")
    assert latest_order_date(bid.bid_id, item).marker is Marker.UNKNOWN  # nothing entered
    need = TrackedDate(date(2027, 3, 31), Marker.NONE, source_ref="SAMPLE schedule A-100")
    set_schedule(bid.bid_id, item, by=by, need_by=need, submittal_prep=_d("5", "user-entered"),
                 review=_d("10", "SAMPLE spec 01 33 00"), fabrication=_d("20", QUOTE),
                 resubmittal=_na("SAMPLE: no resubmittal allowance in spec"))  # fmt: skip
    assert latest_order_date(bid.bid_id, item).marker is Marker.UNKNOWN  # shipping Unknown
    with pytest.raises(ScheduleRefused):  # a duration without a source is refused
        set_schedule(bid.bid_id, item, by=by, shipping=Tracked(Decimal(3), Marker.NONE))
    set_schedule(bid.bid_id, item, by=by, shipping=_d("3", "user-entered"))
    latest = latest_order_date(bid.bid_id, item)
    assert latest.value == date(2027, 2, 21)  # 31 Mar − (5 + 10 + 20 + 3) calendar days
    assert (latest.marker, latest.source_ref) == (Marker.NONE, "calculated")
