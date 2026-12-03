"""B23: pricing strategies (design 7.5, Appendix D2) and the 7.5b CostProposal strategy.
SAMPLE data only; no real prices, rates, books or contract formulas.

Done when ("Each strategy unit-tested"): one test per strategy, test_b23_<strategy>, then
the registry, Unknown propagation and the bid context.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b21a_markups import _priced_bid
from test_b21a_markups import team as team  # noqa: PLC0414 (pytest fixture)

from app.core.contracts import Designation
from app.estimating import pricing, strategies
from app.estimating.pricing import (
    Allowability,
    Allowance,
    BidformLine,
    CostLine,
    DesignBasis,
    FindingKind,
    GmpComponent,
    IndirectRate,
    JocTask,
    PricingContext,
    Reimbursable,
    StoredFormula,
    TmLabor,
    UnresolvedScope,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

U = Tracked.unknown("SAMPLE not captured")


def _n(v: str, src: str | None = None) -> Tracked:
    return Tracked(Decimal(v), Marker.NONE, source_ref=src)


def _price(c: PricingContext) -> Tracked:
    return pricing.price_bid(c)[0].price


def _msgs(c: PricingContext, kind: FindingKind | None = None) -> list[str]:
    return [f.message for f in pricing.price_bid(c)[1] if kind is None or f.kind is kind]


def test_b23_registry_has_eight_payment_types_and_cost_proposal() -> None:
    assert set(pricing.payment_types()) >= {
        "Lump sum / FFP", "Unit price", "GMP", "T&M / labor-hour", "FP with EPA", "JOC",
        "Cost-plus-fee", "Incentive", "Cost proposal",
    }  # fmt: skip
    for s in strategies.STRATEGIES:
        assert s.required_inputs and pricing.strategy_for(s.payment_type) is s
    res, f = pricing.price_bid(PricingContext(payment_type="SAMPLE barter"))
    assert res.price.marker is Marker.UNKNOWN and f[0].kind is FindingKind.HOLD


def test_b23_lump_sum() -> None:
    c = PricingContext(payment_type="Lump sum / FFP", price=_n("7500"))
    assert _price(c).value == Decimal("7500")
    assert _msgs(c) == ["Escalation bearer not identified"]
    for bearer in ("", "Unknown"):
        assert _msgs(replace(c, escalation_bearer=bearer))
    assert _msgs(replace(c, escalation_bearer="SAMPLE owner")) == []
    assert _price(replace(c, price=U)).marker is Marker.UNKNOWN


def test_b23_fixed_price_epa() -> None:
    c = PricingContext(payment_type="FP with EPA", price=_n("1000"))
    assert _msgs(c) == ["EPA index and formula not stated"]
    formula = StoredFormula("SAMPLE base x (index now / index at award)")
    res = pricing.price_bid(replace(c, epa_formula=formula))[0]
    assert res.price.value == Decimal("1000")  # stored, never applied
    assert res.stored_formula == formula
    # B59a (7.5a): "formula_source missing" holds
    assert _msgs(replace(c, epa_formula=formula)) == ["EPA formula source missing (7.5a)"]
    verified = replace(formula, source_ref="SAMPLE contract p. 12")
    assert _msgs(replace(c, epa_formula=verified)) == []


def test_b23_unit_price() -> None:
    lines = (
        BidformLine("SAMPLE-1", _n("1000"), _n("3"), _n("3.3")),
        BidformLine("SAMPLE-2", _n("500"), _n("4"), _n("4")),
    )
    c = PricingContext(payment_type="Unit price", bidform_lines=lines, rounding=Decimal("0.01"))
    res = pricing.price_bid(c)[0]
    one, two = res.lines
    assert one.unit_rate.value == Decimal("333.33")  # 1000 / OWNER qty 3, buyer step 0.01
    assert one.extended.value == Decimal("999.99")  # owner qty x unit rate, never internal
    assert one.qty_variance.value == Decimal("-0.3")
    assert two.extended.value == Decimal("500.00")
    assert res.price.value == Decimal("1499.99")
    assert _msgs(c, FindingKind.RISK) == ["Line SAMPLE-1: owner vs internal quantity variance -0.3"]
    assert _price(replace(c, rounding=None)).marker is Marker.UNKNOWN
    assert "Buyer rounding rule not stated" in _msgs(replace(c, rounding=None))
    assert _price(replace(c, bidform_lines=())).marker is Marker.UNKNOWN  # never zero
    zero = (replace(lines[0], owner_qty=_n("0")),)
    assert _price(replace(c, bidform_lines=zero)).marker is Marker.UNKNOWN  # ÷ 0


def _gmp_context() -> PricingContext:
    comps = tuple(
        GmpComponent(name, _n(v))
        for name, v in zip(
            pricing.GMP_COMPONENTS, ("8000", "1000", "500", "300", "200"), strict=True
        )
    )
    return PricingContext(
        payment_type="GMP",
        gmp_components=comps,
        allowances=(
            Allowance("SAMPLE A", _n("100"), True),
            Allowance("SAMPLE B", _n("200"), True),
            Allowance("SAMPLE out", _n("999"), False),
        ),
        gmp_contingency_owner="SAMPLE owner",
        design_basis=DesignBasis("SAMPLE set", "Rev 2"),
        unresolved_scope=(UnresolvedScope("SC-1", "SAMPLE owner", "Allowance"),),
    )


def test_b23_gmp() -> None:
    c = _gmp_context()
    assert _price(c).value == Decimal("10000")
    assert _msgs(c) == []
    missing = replace(c, gmp_components=c.gmp_components[:4])  # no contingency row
    assert _price(missing).marker is Marker.UNKNOWN
    assert "GMP component Contingency Unknown" in _msgs(missing)
    bad = replace(
        c,
        allowances=c.allowances[:1],
        gmp_contingency_owner="",
        design_basis=DesignBasis("SAMPLE set"),
        unresolved_scope=(UnresolvedScope("SC-2", "", "Unknown"),),
    )
    assert _msgs(bad) == [
        "Unresolved scope SC-2: no owner or treatment",
        "Allowance total not reconciled to GMP breakdown",
        "Contingency ownership not stated",
        "Design basis (drawing set and revision) not stated",
    ]


def test_b23_time_and_materials() -> None:
    c = PricingContext(
        payment_type="T&M / labor-hour",
        tm_labor=(
            TmLabor("SAMPLE fitter", _n("80"), _n("10")),
            TmLabor("SAMPLE helper", _n("50"), _n("4")),
        ),
        tm_materials=(_n("1000"),),
        material_handling=_n("0.10"),
        ceiling=_n("2500"),
    )
    assert _price(c).value == Decimal("2100")  # 800 + 200 + 1000 x 1.10
    assert _msgs(c) == []
    assert _msgs(replace(c, ceiling=_n("2000"))) == ["Price exceeds the ceiling"]
    assert _msgs(replace(c, ceiling=U)) == ["Ceiling check Unknown: price or ceiling Unknown"]
    assert _msgs(replace(c, ceiling=Tracked.not_applicable("SAMPLE no ceiling"))) == []
    assert _price(replace(c, material_handling=U)).marker is Marker.UNKNOWN
    hours_unknown = (TmLabor("SAMPLE fitter", _n("80"), U),)
    assert _price(replace(c, tm_labor=hours_unknown)).marker is Marker.UNKNOWN


def test_b23_joc() -> None:
    tasks = (
        JocTask("SAMPLE-T1", _n("100"), _n("5"), _n("1.1")),
        JocTask("SAMPLE-T2", _n("40"), _n("2"), _n("0.9")),
    )
    c = PricingContext(
        payment_type="JOC",
        joc_book_edition="SAMPLE 2026 book",
        joc_book_verified=True,
        joc_nonprepriced_rules="SAMPLE rules",
        joc_tasks=tasks,
    )
    assert _price(c).value == Decimal("622")  # 550 + 72
    assert _msgs(c) == []
    unverified = replace(c, joc_book_verified=False)
    assert _price(unverified).marker is Marker.UNKNOWN  # never used unverified
    assert _msgs(unverified) == ["Unit-price book edition not verified before use"]
    assert _msgs(replace(c, joc_nonprepriced_rules="")) == ["Non-prepriced rules not stated"]


def _cost_plus(payment_type: str) -> PricingContext:
    return PricingContext(
        payment_type=payment_type,
        reimbursables=(
            Reimbursable("SAMPLE labor", _n("4000"), Allowability.ALLOWABLE),
            Reimbursable("SAMPLE travel", _n("1000"), Allowability.ALLOWABLE),
            Reimbursable("SAMPLE entertainment", _n("250"), Allowability.UNALLOWABLE),
        ),
        fee_basis="SAMPLE fixed fee",
        fee=_n("400"),
    )


def test_b23_cost_plus_fee() -> None:
    c = _cost_plus("Cost-plus-fee")
    res = pricing.price_bid(c)[0]
    assert res.price.value == Decimal("5400")  # reimbursable 5000 + fee 400
    assert res.excluded is not None and res.excluded.value == Decimal("250")
    assert _msgs(c, FindingKind.HOLD) == []
    flagged = pricing.price_bid(replace(c, cpppc_flag=True, fee_basis=""))[1]
    route = [f for f in flagged if f.kind is FindingKind.ROUTE]
    assert route and route[0].route_to is Designation.CONTRACTS_LEAD
    assert "Fee basis not stated" in [f.message for f in flagged]
    assert _price(replace(c, fee=U)).marker is Marker.UNKNOWN
    assert any("G-16" in m for m in _msgs(c, FindingKind.NOT_VERIFIED))


def test_b23_incentive() -> None:
    c = _cost_plus("Incentive")
    assert _msgs(c, FindingKind.HOLD) == ["Target and share ratio not stated"]
    formula = StoredFormula("SAMPLE target 5000, share 80/20")
    res = pricing.price_bid(replace(c, incentive_formula=formula))[0]
    assert res.price.value == Decimal("5400") and res.stored_formula == formula  # not applied
    assert "Incentive formula Not verified until read from the contract" in _msgs(
        replace(c, incentive_formula=formula)
    )


def test_b23_cost_proposal() -> None:
    lines = (
        CostLine(
            "Direct labor",
            "SAMPLE fitter 10 h",
            _n("10") * _n("50", "SAMPLE card"),
            Allowability.ALLOWABLE,
            rate_source="SAMPLE card",
        ),
        CostLine("Direct material", "SAMPLE pipe", _n("300"), Allowability.ALLOWABLE),
        CostLine("Subcontracts", "SAMPLE insulation", _n("200"), Allowability.ALLOWABLE),
        CostLine("Other direct costs", "SAMPLE permit", _n("50"), Allowability.ALLOWABLE),
        CostLine("Other direct costs", "SAMPLE gifts", _n("75"), Allowability.UNALLOWABLE),
        CostLine("Profit or fee", "SAMPLE profit", _n("100"), Allowability.ALLOWABLE),
    )
    c = PricingContext(
        payment_type="Cost proposal",
        cost_lines=lines,
        indirect_rates=(IndirectRate("SAMPLE overhead", _n("0.5", "SAMPLE FPRA"), _n("500")),),
        data_requirement="Certified",
        data_currency_date=date(2026, 11, 30),
        cost_type_work=True,
    )
    res = pricing.price_bid(c)[0]
    assert res.price.value == Decimal("1400")  # 500 + 300 + 200 + 50 + 250 + 100
    assert res.excluded is not None and res.excluded.value == Decimal("75")
    assert _msgs(c, FindingKind.HOLD) == []
    bad = replace(
        c,
        cost_lines=(replace(lines[0], rate_source=""),),
        indirect_rates=(IndirectRate("SAMPLE G&A", _n("0.1"), U),),
        data_currency_date=None,
        fccm_claimed=True,
    )
    holds = _msgs(bad, FindingKind.HOLD)
    for text in (
        "Cost element missing: Direct material",
        "Cost element missing: Facilities capital cost of money",
        "Rate source missing: SAMPLE fitter 10 h",
        "Rate source missing: indirect SAMPLE G&A",
        "Data-currency date not recorded",
    ):
        assert text in holds
    assert _price(bad).marker is Marker.UNKNOWN  # an Unknown base spreads
    assert "Data requirement (certified, other or none) not decided" in _msgs(
        replace(c, data_requirement="")
    )


def test_b23_design_build_needs_design_basis() -> None:
    c = PricingContext(
        payment_type="Lump sum / FFP",
        price=_n("1"),
        escalation_bearer="SAMPLE company",
        design_build=True,
    )
    assert _msgs(c) == ["Design-build: design basis not stated"]
    full = DesignBasis(
        "SAMPLE set",
        "Rev 1",
        "SAMPLE 60 %",
        "SAMPLE none",
        _n("100"),
        Tracked.known_zero("SAMPLE none carried"),
    )
    assert _msgs(replace(c, design_basis=full)) == []
    assert _msgs(replace(c, design_basis=DesignBasis(maturity="SAMPLE 30 %"))) == [
        "Design-build: delegated design not stated",
        "Design-build: design fee not stated",
        "Design-build: design contingency not stated",
    ]


@pytest.mark.django_db
def test_b23_context_for_bid(team: Team) -> None:
    bid = _priced_bid(team, "SAMPLE-B23-1")
    c = pricing.context_for(bid)
    assert c.payment_type == ""  # SAMPLE Q4 is free text, not a payment type
    assert c.price.value == Decimal("7500")
    routing = bid.routing
    routing.q4_payment = "Lump sum / FFP"
    routing.cpppc_flag = True
    routing.save()
    bid.refresh_from_db()
    c = pricing.context_for(bid)
    assert c.payment_type == "Lump sum / FFP" and c.cpppc_flag
    res, findings = pricing.price_bid(c)
    assert res.price.value == Decimal("7500")
    assert [f.message for f in findings] == ["Escalation bearer not identified"]
