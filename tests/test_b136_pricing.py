"""B136: the price follows the estimate (bsbugs BS-009, BS-010, BS-017, BS-033, BS-034;
design 5.1, 7.6, 7.7). SAMPLE data only."""

from dataclasses import replace
from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b20a_estimate import _calc, _na
from test_b20b_estimate_grid import _est_row, _item
from test_b21a_markups import _row, _save
from test_b22_quotes import _adjust, _quote
from test_b24_reconcile import _line, _t

from app.estimating import estimate, evaluation, navigation, reconcile, repricing
from app.estimating.grids import GridInputError
from app.estimating.models import (
    ALLOC_METHODS,
    T6_BASE_SOURCES,
    Bid,
    BidCaptureValue,
    BidformLine,
    EstimateLine,
    Markup,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

pytestmark = pytest.mark.django_db
DIRECT, COST = T6_BASE_SOURCES


def _estimate(bid: Bid, team: Team, item: str, clin: str, material: str) -> None:
    """One SAMPLE line that costs exactly `material` (1 EA of material only)."""
    texts = {**_calc().texts, "bid_item": clin}
    inputs = _calc(
        qty=replace(_t("1"), source_ref="SAMPLE count"), prod_rate=_na("SAMPLE supply"),
        mat_unit_cost=_t(material), equip_hours=_na("SAMPLE none"), sub_cost=_na("SAMPLE none"),
        odc=_na("SAMPLE none"),
    )  # fmt: skip
    estimate.save_line(bid, item, replace(inputs, texts=texts), by=team.estimator)


def _priced(team: Team, bid_no: str) -> Bid:
    """Two bid lines (1,000 and 2,000), insurance 1.5 % of direct cost, fee 10 % of cost."""
    bid = _bid(team, bid_no)
    for item, clin, cost in (("MP-EST-0001", "0001", "1000"), ("MP-EST-0002", "0002", "2000")):
        _item(bid, team, item)
        _estimate(bid, team, item, clin, cost)
    _save(bid, team, _row("M-01", "Fee", "% of Cost", "0.10", base_from=COST))
    _save(bid, team, _row("M-02", "Insurance", "% of Cost", "0.015", base_from=DIRECT))
    blank = Tracked.unknown("not entered")
    for clin in ("0001", "0002"):
        line = _line("1", "1", bid_item=clin, unit_rate_basis="LumpSumLine",
                     alloc_indirects=blank, alloc_markup=blank)  # fmt: skip
        reconcile.save_line(bid, clin, line, by=team.estimator)
    return bid


def _val(row: object, name: str) -> Decimal | None:
    return reconcile.tracked(row, name).value


def _t10(bid: Bid) -> dict[str, BidformLine]:
    return {r.bid_line: r for r in reconcile.lines(bid)}


def test_b136_bases_and_bid_lines_are_worked_out(team: Team) -> None:
    """BS-009: no hand arithmetic from the estimate to the bid total."""
    bid = _priced(team, "SAMPLE-B136-1")
    rows = {r.markup_id: r for r in Markup.objects.filter(bid=bid)}
    assert _val(rows["M-02"], "amount") == Decimal("45")  # 1.5 % of 3,000
    assert _val(rows["M-01"], "base_amount") == Decimal("3045")  # saved before M-02, follows it
    assert _val(rows["M-01"], "amount") == Decimal("304.5")
    assert _val(_t10(bid)["0001"], "cost_rollup") == Decimal("1000")
    assert reconcile.tracked(_t10(bid)["0001"], "extended").marker is Marker.UNKNOWN

    client = _client(team.estimator, team.estimator_secret)
    grid = reverse("bid_grid", args=[bid.bid_id, "bidform"])
    assert 'id="spread"' in client.get(grid).content.decode()
    post = reverse("bid_price_tools", args=[bid.bid_id])
    data = {"action": "spread", "method": ALLOC_METHODS[0]}
    assert "are now spread" in client.post(post, data, follow=True).content.decode()
    lines = _t10(bid)
    assert _val(lines["0001"], "alloc_markup") == Decimal("101.5")
    assert _val(lines["0002"], "alloc_indirects") == Decimal("30")
    found = reconcile.reconcile(bid)
    assert found.failures == [] and found.bid_lines.value == Decimal("3349.5")

    # a changed estimate line reaches T6 and T10 at once (the rollup was stale until now)
    _estimate(bid, team, "MP-EST-0002", "0002", "2500.01")
    lines = _t10(bid)
    assert _val(lines["0002"], "cost_rollup") == Decimal("2500.01")
    assert reconcile.reconcile(bid).failures == []
    # back to typed: the amounts stay as they are
    client.post(post, {"action": "spread", "method": ""})
    bid.refresh_from_db()
    assert bid.alloc_method == "" and _val(_t10(bid)["0002"], "alloc_markup") is not None


def test_b136_spread_adds_up_and_never_hides_an_unknown() -> None:
    shares = repricing.spread(_t("100"), [_t("1"), _t("1"), _t("1")])
    assert [s.value for s in shares] == [Decimal("33.34"), Decimal("33.33"), Decimal("33.33")]
    assert total(shares).as_tracked().value == Decimal(100)
    unknown = repricing.spread(_t("100"), [_t("1"), Tracked.unknown("not priced")])
    assert all(s.marker is Marker.UNKNOWN for s in unknown)
    none = repricing.spread(_t("100"), [_t("5"), Tracked.known_zero("SAMPLE free")])
    assert none[0].value == Decimal(100) and none[1].marker is Marker.KNOWN_ZERO


def test_b136_an_indirect_is_never_a_percentage_of_the_indirects(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B136-2")
    with pytest.raises(GridInputError, match="cannot be a percentage"):
        _save(bid, team, _row("M-01", "Insurance", "% of Cost", "0.015", base_from=COST))
    row = _save(bid, team, _row("M-01", "Insurance", "% of Cost", "0.015", base_from=DIRECT))
    assert reconcile.tracked(row, "amount").marker is Marker.UNKNOWN  # nothing estimated yet


def test_b136_rounding_words(team: Team) -> None:
    assert reconcile.rounding_step("Round each line to the cent.") == Decimal("0.01")
    assert reconcile.rounding_step("Whole dollar") == Decimal(1)
    assert reconcile.rounding_step("as the buyer says") is None
    bid = _bid(team, "SAMPLE-B136-3")
    data = {"bid_line": "0001", "unit_rate_basis": "LumpSumLine", "line_type": "Base",
            "in_evaluated_total": "Y", "rounding_rule": "as the buyer says"}  # fmt: skip
    page = _client(team.estimator, team.estimator_secret).post(
        reverse("bid_grid_new", args=[bid.bid_id, "bidform"]), data
    )
    assert page.status_code == 400 and "write the step: 0.01" in page.content.decode()


def test_b136_company_rates_reach_t6_with_one_button(team: Team) -> None:
    """BS-017: the bid's own copy of the company bases, never the live company table."""
    bid = _bid(team, "SAMPLE-B136-4")
    version = bid.versions.order_by("-seq").first()
    rate = {"value": "0.12", "marker": Marker.NONE.value, "source": "SAMPLE", "as_of": None,
            "reason": None}  # fmt: skip
    unknown = {"value": None, "marker": Marker.UNKNOWN.value, "reason": "not entered"}
    BidCaptureValue.objects.update_or_create(
        bid=bid, version=version, field_id="company_markup_bases",
        defaults={"value_json": {"Overhead": {"basis": "% of Cost", "rate": rate},
                                 "Fee": {"basis": "% of Cost", "rate": unknown},
                                 "Insurance": {"basis": "% of Cost", "rate": rate}}},
    )  # fmt: skip
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "markups"])).content.decode()
    assert "Add the company&#x27;s standard rows" in page or "company's standard rows" in page
    post = reverse("bid_price_tools", args=[bid.bid_id])
    after = client.post(post, {"action": "standard"}, follow=True).content.decode()
    assert "Added: Overhead, Insurance" in after and 'id="standard-rows"' not in after
    rows = {r.category: r for r in Markup.objects.filter(bid=bid)}
    assert set(rows) == {"Overhead", "Insurance"}  # an Unknown rate is not carried in
    assert (rows["Overhead"].base_from, rows["Insurance"].base_from) == (COST, DIRECT)


def test_b136_the_kind_of_line_marks_the_unused_parts(team: Team) -> None:
    """BS-010: no "Not applicable" typed four times on every line."""
    bid = _bid(team, "SAMPLE-B136-5")
    _item(bid, team, "MP-EST-0001")
    data = _est_row(team, prod_rate="", equip_hours="", equip_rate="", sub_cost="", odc="")
    data |= {"item_id": "MP-EST-0001", "line_kind": "Material or supply only"}
    client = _client(team.estimator, team.estimator_secret)
    new = reverse("bid_grid_new", args=[bid.bid_id, "estimate"])
    assert "Kind of line" in client.get(new).content.decode()
    assert client.post(new, data).status_code == 302
    line = EstimateLine.objects.get(bid=bid)
    assert reconcile.tracked(line, "sub_cost").reason == "Material or supply only line"
    assert reconcile.tracked(line, "equip_cost").marker is Marker.NOT_APPLICABLE
    assert reconcile.tracked(line, "direct_cost").marker is not Marker.UNKNOWN
    # an amount already there is never overwritten
    edit = reverse("bid_grid_row", args=[bid.bid_id, "estimate", "MP-EST-0001"])
    refused = client.post(edit, data | {"sub_cost": "250"})
    assert refused.status_code == 400 and "has an amount" in refused.content.decode()


def test_b136_an_unpriced_selected_quote_holds_the_bid(team: Team) -> None:
    """BS-034 (5.1): sales tax Unknown on a selected quote is said, and holds step 6."""
    bid = _bid(team, "SAMPLE-B136-6")
    file = _file(bid, "SAMPLE-quote.pdf", team.estimator)
    for item in ("MP-EST-0001", "MP-EST-0002"):
        _item(bid, team, item)
    known = {
        "item_id": "MP-EST-0001",
        "bond": "Known zero: none",
    }
    _quote(
        bid, team, "L-01", file.file_id, selected="Y", selection_reason="SAMPLE", tax="", **known
    )
    note = repricing.price_notes(bid)
    assert len(note) == 1 and "1 selected quote has" in note[0] and "sales tax Unknown" in note[0]
    hold = next(h for h in evaluation.evaluate(bid).hold_reasons if repricing.CHECK in h.text)
    assert navigation.hold_place(bid, hold).target == "bid_grid:quotes"
    client = _client(team.estimator, team.estimator_secret)
    for key in ("estimate", "markups", "bidform", "quotes"):
        page = client.get(reverse("bid_grid", args=[bid.bid_id, key])).content.decode()
        assert "The price is not complete" in page, key
    # BS-033: an estimate line that names a quote of another item
    texts = {**_calc().texts, "sub_level_id": "L-01"}
    estimate.save_line(bid, "MP-EST-0002", replace(_calc(), texts=texts), by=team.estimator)
    assert "entered for MP-EST-0001" in repricing.other_item_quotes(bid)[0]
    _adjust(bid, team, "ADJ-1", "L-01", "10")
    assert repricing.unpriced_quotes(bid)
