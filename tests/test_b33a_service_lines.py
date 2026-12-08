"""B33a: service-quote header, T5-S lines, pricing, catalog and cleaning trials (design 7.11
steps 1, 3, 4, 5; 7.4b T5-S; 4D.4 G; 7.5; 5.1). SAMPLE data only: no real customer, part,
specification, rate or price.

Done when (B33a part of B33): test_b33a_t5s_line_math and test_b33a_lines_are_svc_items
(the T5-S formulas and SVC- Item IDs), with pricing, catalog and trials after them. AT-S1
(B33b, SVC-01) and AT-SQ1 (B33c, T12-S) are the later parts' tests.
"""

from decimal import Decimal

import pytest
from test_b18a_steps import Team, _bid

from app.core.models import ChangeLog, Item, ItemOrigin
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.servicequote import catalog, lines
from app.servicequote.contracts import (
    LineInputs,
    LineRefused,
    PricingTerms,
    QuoteIntake,
    QuotePrice,
    QuoteRefused,
    QuoteStrategy,
    TrialInputs,
)
from app.servicequote.models import CatalogStep, CleaningTrial, ServiceLine, ServiceQuote

pytestmark = pytest.mark.django_db


@pytest.fixture
def team() -> Team:
    return Team()


def _t(v: str, marker: Marker = Marker.NONE) -> Tracked:
    return Tracked(Decimal(v), marker, source_ref="SAMPLE")


def _quote(team: Team, bid_no: str, strategy: QuoteStrategy | None = None) -> Bid:
    bid = _bid(team, bid_no)
    intake = QuoteIntake("SAMPLE Customer", "SAMPLE-RFQ-1", "SAMPLE net 30", strategy)
    lines.open_quote(bid.bid_id, intake, by=team.estimator)
    return bid


# A SAMPLE oxygen-clean line: 4 h x 50 = 200; + 10 + 20 + 30 + 5 + 15 + 0 known + 25 = 305.
FULL = {
    "quantity": _t("10"),
    "test_pressure": _t("150"),
    "labor_hours": _t("4"),
    "labor_rate": _t("50"),
    "clean_room_cost": _t("10"),
    "consumables_cost": _t("20"),
    "lab_cost": _t("30"),
    "packaging_cost": _t("5"),
    "documentation_cost": _t("15"),
    "mobilization_cost": Tracked.known_zero("SAMPLE shop job"),
    "crew_days": Tracked.not_applicable("SAMPLE shop job"),
    "equipment_cost": _t("25"),
}
TEXTS = {
    "part": "SAMPLE valve body",
    "process": "Oxygen Clean",
    "test_type": "Hydrostatic",
    "shop_field": "Shop",
    "customer_spec": "SAMPLE-SPEC-1",
    "cleanliness_requirement": "SAMPLE level",
    "test_medium": "SAMPLE water",
    "documentation": "CoC; FAI",
}


def test_b33a_t5s_line_math() -> None:
    costs = lines.compute(FULL)
    assert costs.labor_cost.value == Decimal("200")
    assert costs.line_total.value == Decimal("305")
    assert costs.line_total.marker is Marker.NONE
    # Unknown never becomes zero: one missing element makes AB Unknown (7.4b COUNT(...)=8).
    missing = lines.compute({k: v for k, v in FULL.items() if k != "lab_cost"})
    assert missing.line_total.value is None and missing.line_total.marker is Marker.UNKNOWN
    no_rate = lines.compute({k: v for k, v in FULL.items() if k != "labor_rate"})
    assert no_rate.labor_cost.marker is Marker.UNKNOWN
    assert no_rate.line_total.marker is Marker.UNKNOWN
    # Not verified spreads; Not applicable adds nothing (5.1).
    nv = lines.compute(FULL | {"lab_cost": _t("30", Marker.NOT_VERIFIED)})
    assert nv.line_total.value == Decimal("305") and nv.line_total.marker is Marker.NOT_VERIFIED
    na = lines.compute(FULL | {"lab_cost": Tracked.not_applicable("SAMPLE no lab")})
    assert na.line_total.value == Decimal("275")
    both = Tracked.not_applicable("SAMPLE subcontracted")
    no_labor = lines.compute(FULL | {"labor_hours": both, "labor_rate": both})
    assert no_labor.labor_cost.marker is Marker.NOT_APPLICABLE
    assert no_labor.line_total.value == Decimal("105")
    with pytest.raises(LineRefused) as refused:
        lines.compute(FULL | {"labor_rate": both})
    assert "labor_rate" in refused.value.errors


def test_b33a_lines_are_svc_items(team: Team) -> None:
    bid = _quote(team, "SAMPLE-SQ-1")
    first = lines.save_line(bid, None, LineInputs(TEXTS, FULL), by=team.estimator)
    second = lines.save_line(bid, None, LineInputs({"part": "SAMPLE flange"}), by=team.estimator)
    assert (first, second) == ("SVC-0001", "SVC-0002")
    item = Item.objects.get(bid=bid, item_id=first)
    assert item.origin == ItemOrigin.SVC and item.description == "SAMPLE valve body"
    row = ServiceLine.objects.get(bid=bid, item_id=first)
    assert lines.tracked(row, "line_total").value == Decimal("305")
    assert (row.process, row.test_type, row.documentation) == ("Oxygen Clean", "Hydrostatic",
                                                               "CoC; FAI")  # fmt: skip
    assert lines.unknown_intake(row) == []
    # A line with no customer spec keeps it Unknown (4D.4 G, 7.11 step 1).
    blank = ServiceLine.objects.get(bid=bid, item_id=second)
    assert lines.unknown_intake(blank) == [
        "Required Specification",
        "Cleanliness Requirement",
        "Test Pressure",
        "Test Medium",
    ]
    assert lines.tracked(blank, "line_total").marker is Marker.UNKNOWN
    # Change a line: formulas recomputed; change-logged with the bid.
    lines.save_line(bid, first, LineInputs(TEXTS, FULL | {"labor_hours": _t("6")}),
                    by=team.estimator)  # fmt: skip
    row.refresh_from_db()
    assert lines.tracked(row, "labor_cost").value == Decimal("300")
    assert ChangeLog.objects.filter(
        record_type="servicequote.ServiceLine", bid_id=str(bid.bid_id)
    ).exists()
    assert [r.item_id for r in lines.lines(bid)] == ["SVC-0001", "SVC-0002"]


def test_b33a_line_refusals(team: Team) -> None:
    bid = _quote(team, "SAMPLE-SQ-2")
    refusals: tuple[tuple[dict[str, str], dict[str, Tracked], str], ...] = (
        ({"process": "SAMPLE boil"}, {}, "process"),
        ({"test_type": "SAMPLE"}, {}, "test_type"),
        ({"shop_field": "Yard"}, {}, "shop_field"),
        ({"marker": "Known zero"}, {}, "marker"),
        ({"trial_id": "TR-0009"}, {}, "trial_id"),
        ({"color": "SAMPLE"}, {}, "color"),
        ({}, {"line_total": _t("1")}, "line_total"),
        ({}, {"labor_cost": _t("1")}, "labor_cost"),
    )
    for texts, values, key in refusals:
        with pytest.raises(LineRefused) as refused:
            lines.save_line(bid, None, LineInputs(texts, values), by=team.estimator)
        assert key in refused.value.errors
    with pytest.raises(LineRefused, match="bid team"):
        lines.save_line(bid, None, LineInputs(TEXTS), by=team.outsider)
    with pytest.raises(LineRefused, match="SVC- item"):
        lines.save_line(bid, "SVC-0099", LineInputs(TEXTS), by=team.estimator)
    plain = _bid(team, "SAMPLE-SQ-3")
    with pytest.raises(LineRefused, match="not a service quote"):
        lines.save_line(plain, None, LineInputs(TEXTS), by=team.estimator)
    with pytest.raises(QuoteRefused, match="customer"):
        lines.open_quote(plain.bid_id, QuoteIntake(" "), by=team.estimator)
    with pytest.raises(QuoteRefused, match="bid team"):
        lines.open_quote(plain.bid_id, QuoteIntake("SAMPLE"), by=team.outsider)
    assert not ServiceLine.objects.filter(bid=bid).exists()
    assert not Item.objects.filter(bid=bid).exists()


def test_b33a_pricing_strategies(team: Team) -> None:
    bid = _quote(team, "SAMPLE-SQ-4")
    lines.save_line(bid, None, LineInputs(TEXTS, FULL), by=team.estimator)  # AB 305, qty 10
    held = lines.price_quote(bid, PricingTerms())
    assert held.strategy is None and held.price.marker is Marker.UNKNOWN
    assert held.findings == ("HOLD: pricing strategy not chosen (7.11 step 4)",)

    def priced(strategy: QuoteStrategy, terms: PricingTerms) -> QuotePrice:
        intake = QuoteIntake("SAMPLE Customer", strategy=strategy)
        lines.open_quote(bid.bid_id, intake, by=team.estimator)
        return lines.price_quote(bid, terms)

    lump = priced(QuoteStrategy.LUMP_SUM, PricingTerms(escalation_bearer="Company"))
    assert lump.price.value == Decimal("305") and lump.findings == ()
    assert lump.lines[0].per_part_rate.marker is Marker.NOT_APPLICABLE
    assert priced(QuoteStrategy.LUMP_SUM, PricingTerms()).findings == (
        "HOLD: Escalation bearer not identified",
    )
    unit = priced(QuoteStrategy.UNIT_PRICE, PricingTerms(rounding=Decimal("0.01")))
    assert unit.lines[0].per_part_rate.value == Decimal("30.50")  # AB / F
    assert unit.lines[0].extended.value == Decimal("305.00")
    assert unit.price.value == Decimal("305.00")
    unrounded = priced(QuoteStrategy.UNIT_PRICE, PricingTerms())
    assert unrounded.price.marker is Marker.UNKNOWN  # buyer rounding rule Unknown (7.5)
    tm = priced(
        QuoteStrategy.TIME_AND_MATERIALS,
        PricingTerms(material_handling=_t("0.10"), ceiling=_t("1000")),
    )
    # labor 4 x 50 = 200; other elements 105 x 1.10 = 115.5
    assert tm.price.value == Decimal("315.5") and tm.findings == ()
    assert priced(QuoteStrategy.TIME_AND_MATERIALS, PricingTerms()).price.value is None
    lines.save_line(bid, None, LineInputs({"part": "SAMPLE"}), by=team.estimator)
    assert priced(QuoteStrategy.LUMP_SUM, PricingTerms()).price.marker is Marker.UNKNOWN


def test_b33a_catalog_and_trials(team: Team) -> None:
    assert catalog.seed_catalog(example_pack=False) == 0
    assert not CatalogStep.objects.exists()
    assert catalog.seed_catalog(example_pack=True) == 15
    assert catalog.seed_catalog(example_pack=True) == 0
    oxygen = CatalogStep.objects.get(name="Oxygen cleaning")
    assert oxygen.example and catalog.step_lists(oxygen) == ("Oxygen Clean", "")
    relief = CatalogStep.objects.get(name="Relief valve recertification")
    assert catalog.step_lists(relief) == ("", "Valve Recertification")
    with pytest.raises(Exception, match="never deleted"):
        oxygen.delete()

    bid = _quote(team, "SAMPLE-SQ-5")
    trial = catalog.record_trial(bid, TrialInputs("SAMPLE 3 brackets"), by=team.estimator)
    assert trial == "TR-0001"
    assert catalog.record_trial(bid, TrialInputs("SAMPLE 2 tubes"), by=team.estimator) == (
        "TR-0002"
    )
    row = catalog.update_trial(
        bid, trial, results="SAMPLE passed", process_proven="SAMPLE process A", by=team.estimator
    )
    assert (row.results, row.process_proven) == ("SAMPLE passed", "SAMPLE process A")
    item = lines.save_line(
        bid, None, LineInputs(TEXTS | {"trial_id": trial}, FULL), by=team.estimator
    )
    assert ServiceLine.objects.get(bid=bid, item_id=item).trial_id == trial
    with pytest.raises(QuoteRefused, match="parts"):
        catalog.record_trial(bid, TrialInputs(" "), by=team.estimator)
    with pytest.raises(QuoteRefused, match="bid team"):
        catalog.record_trial(bid, TrialInputs("SAMPLE"), by=team.outsider)
    with pytest.raises(QuoteRefused, match="not a trial"):
        catalog.update_trial(bid, "TR-0042", results="", process_proven="", by=team.estimator)
    assert CleaningTrial.objects.filter(quote_id=bid.bid_id).count() == 2
    assert ServiceQuote.objects.get(bid=bid).customer == "SAMPLE Customer"
