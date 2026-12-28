"""B20a: T5 estimate lines and their calculations (design 7.4 estimate_line, 7.4b T5, 7.6,
4D.3 "Bid labor rates", 5.1). SAMPLE data only; no real rates or wage decisions.

Done when (B20 "Labor, equipment, material math tested"):
test_b20a_labor_equipment_material_math, with the Unknown, Not applicable and quantity-basis
rules in the tests after it.
"""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from test_b11a_signin import _account
from test_b17c2b_typed_snapshots import _card
from test_b18a_steps import Team, _bid

from app.core.items import create_item, supersede
from app.core.models import ChangeLog, Item, ItemOrigin
from app.estimating import estimate, evaluation, revision
from app.estimating import wagedecisions as wd
from app.estimating.estimate import LineInputs, save_line
from app.estimating.grids import GridInputError
from app.estimating.models import T5_TRACKED, Bid, BidDeleteRefused, EstimateLine
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]
WAGE = "SAMPLE Pipefitter"


def _t(v: str, marker: Marker = Marker.NONE, src: str | None = None) -> Tracked:
    return Tracked(Decimal(v), marker, source_ref=src)


def _na(reason: str) -> Tracked:
    return Tracked.not_applicable(reason)


@pytest.fixture
def team() -> Team:
    t = Team()
    # SAMPLE company labor card: base 40, fringe 10, burden 30 % (copied at bid start).
    _card(t.admin, timezone.localdate(), [(WAGE, "40", "10", "30")], "SAMPLE card")
    return t


@pytest.fixture
def no_lookup() -> Iterator[None]:
    yield
    estimate.register_quantity_lookup(None)


def _item(bid: Bid, team: Team, item_id: str, origin: ItemOrigin = ItemOrigin.EST) -> Item:
    return create_item(
        bid_id=bid.bid_id,
        item_id=item_id,
        origin=origin,
        description=f"SAMPLE item {item_id}",
        current_rev="A",
        created_by=team.estimator,
    )


def _no_wage_decision(bid: Bid, team: Team) -> None:
    """The Contracts Lead records that no wage decision applies (B148, BS-058)."""
    wd.record_not_applicable(bid, by=team.lead, reason="SAMPLE: no wage decision applies")


def _calc(amount: str = "120", **kw: Any) -> LineInputs:
    texts = {"wage_class": WAGE, "wage_decision": "SAMPLE-WD-1 Mod 0"} | kw.pop("texts", {})
    base: dict[str, Any] = {
        "quantity_source": "Calculated",
        "qty": _t(amount, src="SAMPLE formula: 4 runs x 30 LF, sheet M-101"),
        "unit": "LF",
        "prod_rate": _t("2"),
        "mat_unit_cost": _t("12.5"),
        "equip_hours": _t("8"),
        "equip_rate": _t("45.25"),
        "sub_cost": Tracked.known_zero("SAMPLE: no subcontract on this line"),
        "odc": _t("100"),
        "texts": texts,
    }
    return LineInputs(**(base | kw))


def _v(line: EstimateLine, name: str) -> Tracked:
    t: Tracked = getattr(line, name)
    return t


def test_b20a_labor_equipment_material_math(
    team: Team, no_lookup: None, django_capture_on_commit_callbacks: Commit
) -> None:
    """7.6 / Product 3 T5: labor hours = qty / units per labor-hour; labor cost = hours x
    (base + fringe) x (1 + burden); material = qty x unit cost; equipment = hours x rate;
    direct cost = the five components. Rates come from the bid rate table with its source;
    a Takeoff quantity is looked up, never typed; the T5 total is on the evaluation."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B20A-1")
    _no_wage_decision(bid, team)
    _item(bid, team, "MP-EST-0001")
    _item(bid, team, "MP-0002", ItemOrigin.TAKEOFF)
    before = revision.current(bid.bid_id)

    line = save_line(bid, "MP-EST-0001", _calc(), by=team.estimator)
    line.refresh_from_db()
    got = {n: _v(line, n).value for n in ("qty", "labor_hours", "labor_cost", "mat_cost")}
    assert got == {
        "qty": Decimal("120"),
        "labor_hours": Decimal("60"),  # 120 LF / 2 LF per labor-hour
        "labor_cost": Decimal("3900"),  # 60 h x (40 + 10) x 1.30
        "mat_cost": Decimal("1500"),  # 120 x 12.50
    }
    assert _v(line, "equip_cost").value == Decimal("362")  # 8 h x 45.25
    assert _v(line, "direct_cost").value == Decimal("5862")  # 3900 + 1500 + 362 + 0 + 100
    assert {_v(line, n).marker for n in ("labor_cost", "mat_cost", "equip_cost")} == {Marker.NONE}
    assert _v(line, "direct_cost").marker is Marker.NONE
    base = _v(line, "base_rate")
    assert (base.value, base.source_ref, base.as_of) == (
        Decimal("40"),
        "Company rate card – SAMPLE card",
        timezone.localdate(),
    )
    assert _v(line, "burden_pct").value == Decimal("0.3")
    assert (line.unit, line.quantity_source) == ("LF", "Calculated")
    assert _v(line, "qty").source_ref == "SAMPLE formula: 4 runs x 30 LF, sheet M-101"

    # Fractions keep full precision through the chain and are stored half-up to 4 places.
    odd = save_line(
        bid, "MP-EST-0001", _calc("10", prod_rate=_t("3"), equip_hours=_na("SAMPLE: none")),
        by=team.estimator,
    )  # fmt: skip
    odd.refresh_from_db()
    assert _v(odd, "labor_hours").value == Decimal("3.3333")
    assert _v(odd, "labor_cost").value == Decimal("216.6667")  # 10/3 x 50 x 1.3
    assert _v(odd, "direct_cost").value == Decimal("441.6667")  # + 125 + 0 + 100
    assert _v(odd, "equip_cost").marker is Marker.NOT_APPLICABLE

    # Takeoff quantity: T4 Quantity with Waste and Unit by Item ID (registered lookup).
    estimate.register_quantity_lookup(
        lambda b, i: (
            (_t("10.5", src="SAMPLE T4 Quantity with Waste"), "EA")
            if (b.pk, i) == (bid.pk, "MP-0002")
            else None
        )
    )
    tk = save_line(
        bid, "MP-0002", _calc(quantity_source="Takeoff", qty=None, unit=""), by=team.estimator
    )
    tk.refresh_from_db()
    assert (_v(tk, "qty").value, tk.unit, _v(tk, "mat_cost").value) == (
        Decimal("10.5"),
        "EA",
        Decimal("131.25"),
    )

    assert revision.current(bid.bid_id) > before  # writes bump the bid revision (B18b)
    assert ChangeLog.objects.filter(record_type="estimating.EstimateLine").exists()
    t = estimate.direct_cost_total(bid)
    assert (t.known_subtotal, t.unknown_count, t.component_count) == (
        Decimal("441.6667") + _v(tk, "direct_cost").value,  # type: ignore[operator]
        0,
        2,
    )
    totals = {x.label: x.text for x in evaluation.evaluate(bid).totals}
    assert totals[estimate.TOTAL_LABEL].endswith(" known")


def test_b20a_unknown_never_becomes_zero(team: Team) -> None:
    """5.1: any Unknown operand gives Unknown; division by zero gives Unknown; a total shows
    the known subtotal plus the count of unpriced lines. Rates without a wage decision are
    Not verified, and a wage class with no bid rate is Unknown."""
    bid = _bid(team, "SAMPLE-B20A-2")
    for i in ("MP-EST-0001", "MP-EST-0002", "MP-EST-0003", "MP-0004"):
        _item(bid, team, i, ItemOrigin.TAKEOFF if i == "MP-0004" else ItemOrigin.EST)

    nv = save_line(bid, "MP-EST-0001", _calc(texts={"wage_decision": ""}), by=team.estimator)
    assert _v(nv, "base_rate").marker is Marker.NOT_VERIFIED
    assert _v(nv, "base_rate").reason == estimate.NO_WAGE_DECISION
    assert _v(nv, "burden_pct").marker is Marker.NONE  # burden cites no wage decision
    assert (_v(nv, "labor_cost").value, _v(nv, "labor_cost").marker) == (
        Decimal("3900"),
        Marker.NOT_VERIFIED,
    )
    assert _v(nv, "direct_cost").marker is Marker.NOT_VERIFIED

    zero = save_line(bid, "MP-EST-0002", _calc(prod_rate=_t("0")), by=team.estimator)
    assert _v(zero, "labor_hours").marker is Marker.UNKNOWN  # division by zero
    assert _v(zero, "labor_cost").value is None
    assert _v(zero, "direct_cost").marker is Marker.UNKNOWN
    assert _v(zero, "mat_cost").value == Decimal("1500")  # other columns still work

    nowage = save_line(
        bid, "MP-EST-0003", _calc(texts={"wage_class": "SAMPLE Welder"}), by=team.estimator
    )
    assert _v(nowage, "base_rate").marker is Marker.UNKNOWN
    assert _v(nowage, "labor_cost").marker is Marker.UNKNOWN

    nolookup = save_line(
        bid, "MP-0004", _calc(quantity_source="Takeoff", qty=None), by=team.estimator
    )
    assert _v(nolookup, "qty").marker is Marker.UNKNOWN and nolookup.unit == ""
    assert {_v(nolookup, n).value for n in ("labor_hours", "mat_cost", "direct_cost")} == {None}
    assert _v(nolookup, "equip_cost").value == Decimal("362")  # not driven by quantity

    t = estimate.direct_cost_total(bid)
    assert (t.known_subtotal, t.unknown_count, t.not_verified_count, t.complete) == (
        Decimal("5862"),
        3,
        1,
        False,
    )
    totals = {x.label: x.text for x in evaluation.evaluate(bid).totals}
    assert totals[estimate.TOTAL_LABEL] == "5862.0000 known + 3 unpriced items"


def test_b20a_not_applicable_components(team: Team) -> None:
    """7.4b T5 AH: a Not applicable component counts with a reason; 5.1: Not applicable is
    refused as a factor. A component is Not applicable when its driving input is."""
    bid = _bid(team, "SAMPLE-B20A-3")
    _item(bid, team, "MP-EST-0001")
    mat_only = _calc(
        prod_rate=_na("SAMPLE: furnish only, no field labor"),
        equip_hours=_na("SAMPLE: no equipment"),
        sub_cost=_na("SAMPLE: self-performed"),
        odc=_na("SAMPLE: none"),
    )
    line = save_line(bid, "MP-EST-0001", mat_only, by=team.estimator)
    assert _v(line, "labor_hours").marker is Marker.NOT_APPLICABLE
    assert _v(line, "labor_cost").reason == "SAMPLE: furnish only, no field labor"
    assert (_v(line, "direct_cost").value, _v(line, "direct_cost").marker) == (
        Decimal("1500"),
        Marker.NONE,
    )
    for bad, col in (
        (_calc(equip_rate=_na("SAMPLE")), "equip_rate"),  # hours known, rate N/A
        (_calc(mat_unit_cost=_t("1"), qty=_na("SAMPLE")), "qty"),  # quantity is a factor
    ):
        with pytest.raises(GridInputError) as err:
            save_line(bid, "MP-EST-0001", bad, by=team.estimator)
        assert col in err.value.errors
    line.refresh_from_db()
    assert _v(line, "direct_cost").value == Decimal("1500")  # refused writes change nothing


def test_b20a_quantity_basis_and_refusals(team: Team, no_lookup: None) -> None:
    """7.6 quantity basis (C-11): -EST lines are Calculated with a formula and source; Owner
    quantities never cost the work; Takeoff needs a takeoff item. Only the bid team edits
    Active items, and the T5 lists are enforced."""
    bid = _bid(team, "SAMPLE-B20A-4")
    _item(bid, team, "MP-EST-0001")
    tk = _item(bid, team, "MP-0002", ItemOrigin.TAKEOFF)
    old = _item(bid, team, "MP-EST-0003")
    supersede(old)

    owner = save_line(bid, "MP-0002", _calc(quantity_source="Owner"), by=team.estimator)
    assert (_v(owner, "qty").marker, _v(owner, "qty").reason) == (
        Marker.UNKNOWN,
        estimate.OWNER_QTY,
    )
    assert _v(owner, "mat_cost").marker is Marker.UNKNOWN
    assert tk.item_id == owner.item_id

    stranger, _ = _account("b20a-stranger")
    cases: list[tuple[str, LineInputs, str, Any]] = [
        ("MP-EST-0001", _calc(quantity_source="Takeoff"), "quantity_source", team.estimator),
        ("MP-EST-0001", _calc(qty=_t("5")), "qty", team.estimator),  # no formula or source
        ("MP-EST-0001", _calc(quantity_source="Typed"), "quantity_source", team.estimator),
        ("MP-EST-0001", _calc(texts={"confidence": "Sure"}), "confidence", team.estimator),
        ("MP-EST-0001", _calc(texts={"marker": "0"}), "marker", team.estimator),
        ("MP-EST-0001", _calc(texts={"labor_cost": "1"}), "labor_cost", team.estimator),
        ("MP-EST-0001", _calc(business_unit="NOT-A-UNIT"), "business_unit", team.estimator),
        ("MP-EST-0003", _calc(), "item_id", team.estimator),  # superseded
        ("MP-EST-9999", _calc(), "item_id", team.estimator),  # no such item
        ("MP-EST-0001", _calc(), "", stranger),  # not on the bid team
    ]
    for item_id, inputs, col, who in cases:
        with pytest.raises(GridInputError) as err:
            save_line(bid, item_id, inputs, by=who)
        assert col in err.value.errors, (item_id, col)
    unknown = save_line(
        bid, "MP-EST-0001", _calc(qty=Tracked.unknown("SAMPLE: RFI open")), by=team.estimator
    )
    assert _v(unknown, "qty").marker is Marker.UNKNOWN  # an Unknown needs no formula yet
    assert EstimateLine.objects.filter(bid=bid).count() == 2


def test_b20a_estimate_line_item_reference_and_checks(team: Team) -> None:
    """6.2: the line refers to an item of the same bid (composite foreign key); lines are
    never deleted; the QtySource list is a CHECK."""
    bid = _bid(team, "SAMPLE-B20A-5")
    _item(bid, team, "MP-EST-0001")
    _item(bid, team, "MP-EST-0002")
    line = save_line(bid, "MP-EST-0001", _calc(), by=team.estimator)
    with pytest.raises(BidDeleteRefused):
        line.delete()
    raw: dict[str, Any] = {
        "bid": bid,
        "quantity_source": "Calculated",
        "created_by": team.estimator,
        **{f"{n}_m": Marker.UNKNOWN.value for n in T5_TRACKED},
    }
    with pytest.raises(IntegrityError), transaction.atomic():
        EstimateLine.objects.create(item_id="NO-SUCH-ITEM", **raw)
        connection.check_constraints()
    with pytest.raises(IntegrityError), transaction.atomic():
        EstimateLine.objects.create(item_id="MP-EST-0002", **(raw | {"quantity_source": "X"}))
    assert EstimateLine.objects.filter(bid=bid).count() == 1
