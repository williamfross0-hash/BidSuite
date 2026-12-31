"""T14b (design 8.9.4 Linked total, 7.6, 5.1): an Estimate line that takes the sum of many takeoff
lines. SAMPLE data only."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import _viewer

from app.estimating import estimate, scope
from app.estimating.grids import GridInputError
from app.estimating.models import BidVersion, EstimateLine
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked
from app.takeoff import estimatelinks, linkedtotals
from app.takeoff.detail import change_line, quantity_with_waste, save_line
from app.takeoff.lineedit import mark_superseded
from app.takeoff.linkedtotals import LinkRefused
from app.takeoff.models import LinkedTotal

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def links() -> Iterator[None]:
    estimatelinks.load()
    yield
    estimate.register_quantity_lookup(None)
    scope.register_takeoff_check(None)


def _n(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE)


def _take(bid: Any, team: Team, quantity: Tracked, *, unit: str = "LF", location: str = "Roof",
          package: str = "PIPE", waste: str = "0.10") -> Any:  # fmt: skip
    return save_line(bid, package=package, description="SAMPLE pipe", method="Counted", unit=unit,
                     raw_quantity=quantity, waste=_n(waste), confidence="High", by=team.manager,
                     texts={"location": location})  # fmt: skip


def _est(bid: Any, team: Team) -> EstimateLine:
    """An -EST line priced at 10 units per labor-hour and $2 of material a unit."""
    item = estimate.new_est_item(bid, "PIPE", "SAMPLE all roof pipe", by=team.estimator)
    none = Tracked.not_applicable("SAMPLE")
    inputs = estimate.LineInputs(
        "Calculated", qty=Tracked(Decimal(1), Marker.NONE, "SAMPLE"), unit="LF",
        prod_rate=none, mat_unit_cost=_n("2"), equip_hours=none, equip_rate=none, sub_cost=none,
        odc=none,
    )  # fmt: skip
    return estimate.save_line(bid, item.item_id, inputs, by=team.estimator)


def _now(line: EstimateLine) -> tuple[Tracked, str, Tracked]:
    row = EstimateLine.objects.get(bid=line.bid, item_id=line.item_id)
    return getattr(row, "qty"), row.unit, getattr(row, "direct_cost")  # noqa: B009


def test_t14b_the_line_takes_the_sum_and_follows_it(team: Team) -> None:
    sheet, _client_, _url = _viewer(team)
    bid = sheet.bid
    first, second = _take(bid, team, _n("100")), _take(bid, team, _n("50"))
    _take(bid, team, _n("999"), location="Level 1")  # another place: not counted
    line = _est(bid, team)
    linkedtotals.save(bid, line.item_id, {"location": "Roof"}, by=team.estimator)
    qty, unit, cost = _now(line)
    assert (qty.value, unit, cost.value) == (Decimal(165), "LF", Decimal(330))  # (100 + 50) x 1.10
    assert qty.source_ref == "T4 Quantity with Waste, 2 takeoff lines: location Roof"
    # the same total the takeoff itself gives
    link = LinkedTotal.objects.get()
    assert linkedtotals.sums(list(linkedtotals.lines(link)))["LF"].known_subtotal == Decimal(165)
    # a changed, a new, a moved and a superseded line each reach it
    change_line(first, by=team.manager, values={"raw_quantity": _n("200")})
    assert _now(line)[0].value == Decimal(275)
    third = _take(bid, team, _n("10"))
    assert _now(line)[0].value == Decimal(286)
    change_line(third, by=team.manager, values={"location": "Level 1"})
    assert _now(line)[0].value == Decimal(275)
    mark_superseded(second, reason="SAMPLE", by=team.manager)
    qty, _unit, cost = _now(line)
    assert (qty.value, cost.value) == (Decimal(220), Decimal(440))
    # turned off, an -EST line has no quantity of its own: Unknown, never the old number
    linkedtotals.turn_off(bid, line.item_id, by=team.estimator)
    qty, _unit, cost = _now(line)
    assert qty.marker is Marker.UNKNOWN and cost.marker is Marker.UNKNOWN
    row = LinkedTotal.objects.get()  # kept, not deleted
    assert not row.on and row.updated_by == team.estimator


def test_t14b_unknown_never_becomes_a_number(team: Team) -> None:
    sheet, _client_, _url = _viewer(team)
    bid = sheet.bid
    pipe = _take(bid, team, _n("100"))
    line = _est(bid, team)
    linkedtotals.save(bid, line.item_id, {"package": "PIPE"}, by=team.estimator)
    assert _now(line)[0].value == Decimal(110)
    unknown = _take(bid, team, Tracked.unknown("SAMPLE hidden"))
    qty, _unit, cost = _now(line)
    assert qty.marker is cost.marker is Marker.UNKNOWN
    assert "1 of the linked total's 2 takeoff lines" in (qty.reason or "")
    mark_superseded(unknown, reason="SAMPLE", by=team.manager)
    assert _now(line)[0].value == Decimal(110)
    # feet and pieces are never added together
    pieces = _take(bid, team, _n("4"), unit="EA")
    qty = _now(line)[0]
    assert qty.marker is Marker.UNKNOWN and "different units: EA, LF" in (qty.reason or "")
    # nor is a line priced per foot given a number of pieces
    mark_superseded(pipe, reason="SAMPLE", by=team.manager)
    qty, unit, cost = _now(line)
    assert qty.marker is cost.marker is Marker.UNKNOWN and unit == "LF"
    assert qty.reason == "the linked total is in EA and the estimate line is priced per LF"
    # and no line at all is Unknown, not 0
    mark_superseded(pieces, reason="SAMPLE", by=team.manager)
    qty = _now(line)[0]
    assert qty.marker is Marker.UNKNOWN and "no takeoff line matches" in (qty.reason or "")
    # a quantity that is Not verified stays so
    _take(bid, team, Tracked(Decimal(10), Marker.NOT_VERIFIED))
    qty = _now(line)[0]
    assert (qty.value, qty.marker) == (Decimal(11), Marker.NOT_VERIFIED)


def test_t14b_tag_and_layer_and_an_item_of_the_takeoff(team: Team) -> None:
    sheet, client, url = _viewer(team)
    bid = sheet.bid
    body = {"tool": "Count", "package": "MECH", "confidence": "High", "description": "SAMPLE"}
    items = []
    for n, more in ((3, {"tag": "D-1"}), (2, {"tag": "D-1", "layer": "Air"}), (5, {"tag": "D-2"})):
        marks = {"marks": _pts(*[(i + 1, 1) for i in range(n)])}
        made = _post(client, url, {**body, "geometry": marks, **more})
        items.append(made.json()["item_id"])
    _take(bid, team, _n("7"), package="MECH")  # by hand: no tag and no layer

    def count(**parts: str) -> int:
        return linkedtotals.lines(linkedtotals.draft(bid, items[0], parts)).count()

    estimate.save_line(bid, items[0], estimate.LineInputs("Takeoff"), by=team.estimator)
    assert count(tag="D-1") == 2 and count(layer="Air") == 1
    assert count(layer="MECH") == 2  # no layer named: the package's own
    assert count(package="MECH") == 4 and count(package="MECH", tag="D-2") == 1
    assert linkedtotals.choices(bid)["layer"] == ["Air", "MECH"]
    row = EstimateLine.objects.get(bid=bid, item_id=items[0])
    own = _now(row)[0]
    linkedtotals.save(bid, items[0], {"tag": "D-1"}, by=team.estimator)
    summed = _now(row)[0]
    parts = [quantity_with_waste(ln)
             for ln in linkedtotals.lines(LinkedTotal.objects.get())]  # fmt: skip
    assert len(parts) == 2 and summed.marker is parts[0].marker
    linkedtotals.turn_off(bid, items[0], by=team.estimator)
    assert _now(row)[0] == own  # back to its own quantity


def test_t14b_description_and_unit_keep_different_things_apart(team: Team) -> None:
    """The owner's decision of 2026-12-30: stainless is not added to other pipe, nor feet to
    pieces."""
    sheet, client, _url = _viewer(team)
    bid = sheet.bid
    pipe = _take(bid, team, _n("100"))
    steel = _take(bid, team, _n("50"))
    change_line(steel, by=team.manager, values={"description": "SAMPLE stainless pipe"})
    _take(bid, team, _n("4"), unit="EA")
    line = _est(bid, team)
    linkedtotals.save(bid, line.item_id, {"location": "Roof"}, by=team.estimator)
    assert _now(line)[0].marker is Marker.UNKNOWN  # feet and pieces
    linkedtotals.save(bid, line.item_id, {"location": "Roof", "unit": "LF"}, by=team.estimator)
    assert _now(line)[0].value == Decimal(165)  # feet only, of both pipes
    parts = {"description": "SAMPLE pipe", "unit": "LF"}
    linkedtotals.save(bid, line.item_id, parts, by=team.estimator)
    qty = _now(line)[0]
    assert qty.value == Decimal(110)
    assert (qty.source_ref or "").endswith("1 takeoff line: description SAMPLE pipe, unit LF")
    assert list(linkedtotals.lines(LinkedTotal.objects.get())) == [pipe]
    # a line that is renamed leaves the total
    change_line(pipe, by=team.manager, values={"description": "SAMPLE copper"})
    assert _now(line)[0].marker is Marker.UNKNOWN
    assert linkedtotals.choices(bid)["unit"] == ["EA", "LF"]
    page = reverse("takeoff_linked_totals", args=[bid.bid_id])
    alone = client.get(page, {"item": line.item_id, "unit": "LF"})
    assert alone.status_code == 400 and "more than the unit" in alone.content.decode()


def test_bs113_the_reason_names_a_missing_waste(team: Team) -> None:
    """A measured quantity with no Waste % stays Unknown with waste, and the reason says why."""
    bid = _viewer(team)[0].bid
    _take(bid, team, _n("100"))
    save_line(bid, package="PIPE", description="SAMPLE pipe", method="Counted", unit="LF",
              raw_quantity=_n("50"), confidence="High", by=team.manager,
              texts={"location": "Roof"})  # fmt: skip
    line = _est(bid, team)
    linkedtotals.save(bid, line.item_id, {"location": "Roof", "unit": "LF"}, by=team.estimator)
    found, _unit = linkedtotals.quantity(LinkedTotal.objects.get())
    assert found.marker is Marker.UNKNOWN and found.value is None
    assert (found.reason or "").endswith("Unknown quantity with waste; 1 has no Waste % yet")


def test_t14b_a_line_counted_twice_is_a_warning(team: Team) -> None:
    sheet, client, _url = _viewer(team)
    bid = sheet.bid
    first, second = _take(bid, team, _n("100")), _take(bid, team, _n("50"))
    line = _est(bid, team)
    linkedtotals.save(bid, line.item_id, {"location": "Roof"}, by=team.estimator)
    assert linkedtotals.double_counted(bid) == []
    estimate.save_line(bid, first.item_id, estimate.LineInputs("Takeoff"), by=team.estimator)
    found = linkedtotals.double_counted(bid)
    assert found == [f"Takeoff line {first.item_id} is counted in the linked total of "
                     f"{line.item_id} and in its own estimate line: check that it is not "
                     "priced twice"]  # fmt: skip
    grid = client.get(reverse("bid_grid", args=[bid.bid_id, "estimate"])).content.decode()
    assert found[0] in grid
    linkedtotals.save(bid, first.item_id, {"package": "PIPE"}, by=team.estimator)
    twice = linkedtotals.double_counted(bid)
    assert len(twice) == 2 and any(t.startswith(f"Takeoff line {second.item_id}") for t in twice)


def test_t14b_the_page_shows_before_it_saves(team: Team) -> None:
    sheet, client, _url = _viewer(team)
    bid = sheet.bid
    page = reverse("takeoff_linked_totals", args=[bid.bid_id])
    assert 'id="no-lines"' in client.get(page).content.decode()
    first = _take(bid, team, _n("100"))
    line = _est(bid, team)
    ask = {"item": line.item_id, "location": "Roof"}
    look = client.get(page, ask)
    html = look.content.decode()
    assert f"{line.item_id} would take 110 LF" in html and first.item_id in html
    assert not LinkedTotal.objects.exists()  # looking saves nothing
    seen = look.context["look"]["seen"]
    change_line(first, by=team.manager, values={"raw_quantity": _n("300")})
    stale = client.post(page, {**ask, "seen": seen})
    assert stale.status_code == 400 and "changed since you looked" in stale.content.decode()
    seen = client.get(page, ask).context["look"]["seen"]
    assert client.post(page, {**ask, "seen": seen}).status_code == 302
    assert _now(line)[0].value == Decimal(330)
    shown = client.get(page).content.decode()
    assert f'data-item="{line.item_id}"' in shown and "location Roof" in shown
    for bad, says in (
        ({"item": line.item_id}, None),
        ({"item": line.item_id, "location": "Nowhere"}, "no takeoff line matches"),
        ({"item": "SAMPLE-NONE", "location": "Roof"}, "choose a line of the Estimate"),
    ):
        got = client.get(page, bad)
        assert got.status_code == (400 if says else 200)
        assert says is None or says in got.content.decode()
    assert client.post(page, {"item": line.item_id, "seen": seen}).status_code == 400
    assert client.post(page, {"item": line.item_id, "action": "off"}).status_code == 302
    assert client.post(page, {"item": line.item_id, "action": "off"}).status_code == 400
    assert _client(team.admin, team.admin_secret).get(page).status_code == 403


def test_t14b_a_submitted_bid_is_not_changed(team: Team) -> None:
    sheet, _client_, _url = _viewer(team)
    bid = sheet.bid
    _take(bid, team, _n("100"))
    line = _est(bid, team)
    other = _est(bid, team)
    linkedtotals.save(bid, other.item_id, {"location": "Roof"}, by=team.estimator)
    version = BidVersion.objects.filter(bid=bid).order_by("-seq").first()
    assert version is not None
    BidVersion.objects.filter(pk=version.pk).update(status=BidStatus.SUBMITTED.value)
    with pytest.raises(LinkRefused, match="its estimate is not changed"):
        linkedtotals.save(bid, line.item_id, {"location": "Roof"}, by=team.estimator)
    assert LinkedTotal.objects.get().item_id == other.item_id
    _take(bid, team, _n("50"))  # after submission: the submitted quantity stands
    assert _now(other)[0].value == Decimal(110)


def test_t14b_an_est_line_still_needs_a_linked_total(team: Team) -> None:
    """Without one, an -EST item keeps the rule it had: a Calculated quantity (7.6)."""
    sheet, _client_, _url = _viewer(team)
    line = _est(sheet.bid, team)
    with pytest.raises(GridInputError) as refused:
        estimate.save_line(sheet.bid, line.item_id, estimate.LineInputs("Takeoff"),
                           by=team.estimator)  # fmt: skip
    assert "no takeoff line" in refused.value.errors["quantity_source"]
