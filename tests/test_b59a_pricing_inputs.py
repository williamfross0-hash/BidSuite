"""B59a: pricing inputs by payment type and gate G-4 (design 7.5a, 4D.4 B, 4D.5 G-4,
4D.6 pricing_terms). SAMPLE data only.

AT-C4: "For each payment type, removing one required input keeps step 6 and price approval
blocked" (one case per 7.5a strategy). AT-E8: "A JOC line priced against an unverified book
edition keeps HOLD". AT-E9: "A T&M estimate above its ceiling raises a Pricing Approver
finding".
"""

from collections.abc import Callable, Iterator
from decimal import Decimal

import pytest
from test_b18a_steps import Team, _accept, _ok, _through
from test_b21a_markups import _priced_bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b24_reconcile import _line
from test_b58a_regulatory import _baseline, _verify

from app.core.contracts import Designation
from app.estimating import acceptance, missing, pricingterms, reconcile, regulatory, scope, steps
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, CaptureField, StepDefinition
from app.estimating.pricing import FindingKind, price_bid, strategy_for
from app.estimating.reconcile import save_line
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

EDITION = "SAMPLE JOC book 2026 edition"
Inputs = list[tuple[str, dict[str, object]]]


def _t(v: str) -> Tracked:
    return Tracked(Decimal(v), Marker.NONE, source_ref="SAMPLE solicitation")


def _payment(bid: Bid, payment_type: str) -> None:
    routing = bid.routing
    routing.q4_payment = payment_type
    routing.save()


def _record(bid: Bid, team: Team, payment_type: str, inputs: Inputs) -> None:
    for key, kw in inputs:
        pricingterms.record_term(bid, payment_type, key, by=team.estimator, **kw)  # type: ignore[arg-type]


def _joc_check(bid: Bid, team: Team, edition: str = EDITION, verify: bool = True) -> str:
    """A SAMPLE regulatory_check for the JOC book edition (verified against a baseline)."""
    check = regulatory.add_check(bid, "FormEdition", "SAMPLE JOC book", by=team.lead)
    if verify:
        _baseline(bid, team)
        _verify(check, team, verified_value=edition)
    return str(check.check_id)


def _unit_price_bid(team: Team, bid_no: str) -> Bid:
    bid = _priced_bid(team, bid_no)
    save_line(bid, "0001", _line(), by=team.estimator)  # T10 owner qty 3, rounding 0.01
    return bid


# payment type -> (bid builder, complete inputs, the input removed (key, as Unknown))
def _cases(team: Team) -> dict[str, tuple[Callable[[Team, str], Bid], Callable[[Bid], Inputs]]]:
    def text(v: str) -> dict[str, object]:
        return {"text": v}

    def amount(v: str, **kw: object) -> dict[str, object]:
        return {"value": _t(v)} | kw

    return {
        "Lump sum / FFP": (
            _priced_bid,
            lambda bid: [
                ("escalation.bearer", text("Owner")),
                ("escalation.basis", text("SAMPLE clause H.7 escalation basis")),
            ],
        ),
        "Unit price": (_unit_price_bid, lambda bid: []),
        "GMP": (
            _priced_bid,
            lambda bid: [
                ("gmp.cost_of_work", amount("6000")),
                ("gmp.general_conditions", amount("500")),
                ("gmp.fee", amount("1500")),
                ("gmp.allowances", {"value": Tracked.known_zero("SAMPLE no allowances")}),
                ("gmp.contingency", amount("300")),
                ("gmp.contingency_owner", text("Owner")),
                ("design_basis.drawing_set", text("SAMPLE set M-100 to M-140")),
                ("design_basis.revision", text("SAMPLE Rev 2")),
                ("design_basis.maturity", text("SAMPLE 90 % CD")),
            ],
        ),
        "T&M / labor-hour": (
            _priced_bid,
            lambda bid: [
                ("tm.rate_schedule", amount("80", entry="SAMPLE Pipefitter")),
                ("tm.material_handling_pct", amount("0.1")),
                ("tm.ceiling", {"value": Tracked.not_applicable("SAMPLE contract has none")}),
            ],
        ),
        "FP with EPA": (
            _priced_bid,
            lambda bid: [
                ("epa.base_price", amount("7500")),
                ("epa.index_ref", text("SAMPLE index series 0001")),
                ("epa.formula_text", text("SAMPLE base x (index now / index at award)")),
                ("epa.formula_source", text("SAMPLE contract clause H.9, p. 12")),
            ],
        ),
        "JOC": (
            _priced_bid,
            lambda bid: [
                ("joc.book_edition", text(EDITION)),
                ("joc.book_edition_check", text(_joc_check(bid, team))),
                ("joc.coefficients", amount("1.05", entry="SAMPLE normal hours")),
                ("joc.non_prepriced_rule", text("SAMPLE: priced from quotes plus 10 %")),
            ],
        ),
        "IDIQ / task order": (
            _priced_bid,
            lambda bid: [
                ("idiq.master_terms_ref", text("SAMPLE IDIQ base contract section B")),
                ("idiq.order_terms_ref", text("SAMPLE task order 0003")),
                ("idiq.ceiling", amount("10000")),
                ("idiq.min", amount("1000")),
                ("idiq.max", amount("10000")),
            ],
        ),
        "Cost-plus-fee": (
            _priced_bid,
            lambda bid: [
                ("cpf.reimbursable_categories", amount("5000", entry="SAMPLE direct labor")),
                ("cpf.fee_basis", amount("500", text="SAMPLE fixed fee per clause B.2")),
            ],
        ),
        "Incentive": (
            _priced_bid,
            lambda bid: [
                ("inc.target_cost", amount("6000")),
                ("inc.target_fee", amount("600")),
                ("inc.share_ratio", text("SAMPLE 80/20")),
                ("inc.formula_text", text("SAMPLE fee = target fee + 20 % of underrun")),
            ],
        ),
    }


def _step(number: int) -> StepDefinition:
    return StepDefinition.objects.get(number=number)


def _held(bid: Bid, number: int) -> list[str]:
    return [r for r in acceptance.run(bid, _step(number)).reasons if r.startswith("G-4: ")]


def _remove(bid: Bid, team: Team, payment_type: str, key: str) -> None:
    """Make one required input Unknown again (rows are never deleted)."""
    if key.startswith("bidform."):  # the T10 line (B24b) holds Unit price inputs
        change = (
            {"owner_qty": Tracked.unknown("SAMPLE")}
            if key == "bidform.owner_qty"
            else {"rounding_rule": ""}
        )
        save_line(bid, "0001", _line(**change), by=team.estimator)
        return
    spec = pricingterms.SPECS[key]
    entry = {"tm.rate_schedule": "SAMPLE Pipefitter", "joc.coefficients": "SAMPLE normal hours",
             "cpf.reimbursable_categories": "SAMPLE direct labor"}.get(key, "")  # fmt: skip
    kw: dict[str, object] = {"entry": entry}
    if spec.kind in (pricingterms.AMOUNT, pricingterms.BOTH):
        kw["value"] = Tracked.unknown("SAMPLE removed")
    if spec.kind in (pricingterms.TEXT, pricingterms.BOTH):
        kw["text"] = "Unknown"
    pricingterms.record_term(bid, payment_type, key, by=team.estimator, **kw)  # type: ignore[arg-type]


@pytest.mark.django_db
def test_at_c4_pricing_inputs(team: Team) -> None:
    """AT-C4: for each 7.5a payment type, the complete inputs pass G-4; with each required
    input removed in turn, steps 6 and 7 stay blocked with that input named."""
    cases = _cases(team)
    assert {s for s in cases} == {
        "Lump sum / FFP", "Unit price", "GMP", "T&M / labor-hour", "FP with EPA", "JOC",
        "IDIQ / task order", "Cost-plus-fee", "Incentive",
    }  # fmt: skip
    n = 0
    for payment_type, (build, inputs) in cases.items():
        strategy = strategy_for(payment_type)
        assert strategy is not None
        for key in strategy.required_inputs:
            n += 1
            bid = build(team, f"SAMPLE-B59A-{n}")
            _payment(bid, payment_type)
            _record(bid, team, payment_type, inputs(bid))
            assert pricingterms.problems(bid) == [], payment_type
            assert _held(bid, 6) == [] and _held(bid, 7) == []
            _remove(bid, team, payment_type, key)
            reasons = pricingterms.problems(bid)
            assert any(f"({key})" in r for r in reasons), (payment_type, key, reasons)
            assert _held(bid, 6) and _held(bid, 7), (payment_type, key)
            assert pricingterms.gate(bid).outcome is acceptance.Outcome.FAILED
            panel = {e.field_key for e in missing.missing_inputs(bid)}
            assert key in panel, (payment_type, key)


@pytest.fixture
def stand_ins(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Walk steps 0–7 on the SAMPLE bid: scope-map probe, no AT-S6 (no T10 lines) and no
    G-12 (its item has no scope assignment); G-4 stays registered."""
    monkeypatch.setitem(steps.OUTPUT_PROBES, "scope_map", lambda bid: True)
    acceptance.unregister(reconcile.TEST_ID)
    acceptance.register_guard(6, scope.GATE_ID, None)
    yield
    acceptance.register_guard(6, scope.GATE_ID, scope.problems)
    reconcile.load()


@pytest.mark.django_db
def test_at_c4_blocks_step6_acceptance_and_price_approval(team: Team, stand_ins: None) -> None:
    """AT-C4 through the step engine: a Lump sum bid with no escalation bearer cannot accept
    step 6; once accepted, an input made Unknown again refuses the price approval."""
    bid = _priced_bid(team, "SAMPLE-B59A-WALK")
    _payment(bid, "Lump sum / FFP")
    _through(team, bid, 5)
    refused = _accept(team, bid, 6)
    assert not refused.ok and any(r.startswith("G-4: Escalation bearer") for r in refused.reasons)
    complete: Inputs = [
        ("escalation.bearer", {"text": "Company"}),
        ("escalation.basis", {"text": "SAMPLE basis"}),
    ]
    _record(bid, team, "Lump sum / FFP", complete)
    assert _accept(team, bid, 6).ok
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    steps.record_review(bid.bid_id, _ok(team.reviewer, "Second Reviewer"))
    _remove(bid, team, "Lump sum / FFP", "escalation.basis")
    result = steps.approve_price(bid.bid_id, _ok(team.pricing, "Pricing Approver"))
    assert not result.ok and any(r.startswith("G-4: Escalation basis") for r in result.reasons)
    _record(bid, team, "Lump sum / FFP", [("escalation.basis", {"text": "SAMPLE basis"})])
    assert steps.approve_price(bid.bid_id, _ok(team.pricing, "Pricing Approver")).ok


@pytest.mark.django_db
def test_at_e8_joc_book_edition(team: Team) -> None:
    """AT-E8: with the book edition check not verified (or verified for another edition),
    the JOC bid keeps HOLD and its price is Unknown."""
    for n, (verify, edition) in enumerate(((False, EDITION), (True, "SAMPLE 2019 edition"))):
        bid = _priced_bid(team, f"SAMPLE-B59A-E8-{n}")
        _payment(bid, "JOC")
        inputs = _cases(team)["JOC"][1](bid)
        check = _joc_check(bid, team, edition=edition, verify=verify)
        inputs = [(k, {"text": check} if k == "joc.book_edition_check" else kw) for k, kw in inputs]
        _record(bid, team, "JOC", inputs)
        reasons = pricingterms.problems(bid)
        assert "Unit-price book edition not verified before use" in reasons
        assert _held(bid, 6) and _held(bid, 7)
        result, _findings = price_bid(pricingterms.context(bid))
        assert result.price.marker is Marker.UNKNOWN


@pytest.mark.django_db
def test_at_e9_tm_ceiling(team: Team) -> None:
    """AT-E9: T&M = 60 h x 80 + material 1500 x 1.1 = 6450; a 5000 ceiling routes the
    finding to the Pricing Approver (and holds G-4); a 7000 ceiling passes."""
    bid = _priced_bid(team, "SAMPLE-B59A-E9")
    _payment(bid, "T&M / labor-hour")
    inputs = [(k, kw) for k, kw in _cases(team)["T&M / labor-hour"][1](bid) if k != "tm.ceiling"]
    _record(bid, team, "T&M / labor-hour", inputs + [("tm.ceiling", {"value": _t("5000")})])
    result, findings = price_bid(pricingterms.context(bid))
    assert result.price.value == Decimal("6450")
    routed = [f for f in findings if f.kind is FindingKind.ROUTE]
    assert [(f.message, f.route_to) for f in routed] == [
        ("Price exceeds the ceiling", Designation.PRICING_APPROVER)
    ]
    assert pricingterms.problems(bid) == ["Price exceeds the ceiling (to the Pricing Approver)"]
    _record(bid, team, "T&M / labor-hour", [("tm.ceiling", {"value": _t("7000")})])
    assert pricingterms.problems(bid) == []
    # a T5 wage class with no loaded rate leaves the rate schedule missing
    _record(bid, team, "T&M / labor-hour",
            [("tm.rate_schedule", {"value": _t("80"), "entry": "SAMPLE Welder"})])  # fmt: skip
    assert pricingterms.problems(bid) == []  # an extra class is fine; a missing one is not


@pytest.mark.django_db
def test_b59a_registry_refusals_and_unknown_payment_type(team: Team) -> None:
    """Every 7.5a key is a seeded capture_field row; refusals; Q4 Unknown holds G-4."""
    seeded = set(
        CaptureField.objects.filter(field_key__in=list(pricingterms.SPECS)).values_list(
            "field_key", flat=True
        )
    )
    assert seeded == set(pricingterms.SPECS)
    for payment_type in _cases(team):
        strategy = strategy_for(payment_type)
        assert strategy is not None and set(strategy.required_inputs) <= seeded
    bid = _priced_bid(team, "SAMPLE-B59A-REF")
    assert pricingterms.problems(bid) == [pricingterms.PAYMENT_UNKNOWN]
    _payment(bid, "Lump sum / FFP")
    with pytest.raises(GridInputError) as refused:
        pricingterms.record_term(bid, "Lump sum / FFP", "gmp.fee", by=team.estimator, value=_t("1"))
    assert "field_key" in refused.value.errors
    with pytest.raises(GridInputError) as refused:
        pricingterms.record_term(bid, "Lump sum / FFP", "escalation.bearer", by=team.estimator,
                                 text="SAMPLE the buyer")  # fmt: skip
    assert "text" in refused.value.errors
    with pytest.raises(GridInputError):
        pricingterms.record_term(bid, "Lump sum / FFP", "escalation.basis", by=team.outsider,
                                 text="SAMPLE")  # fmt: skip
    with pytest.raises(GridInputError) as refused:
        pricingterms.record_term(bid, "T&M / labor-hour", "tm.rate_schedule", by=team.estimator,
                                 value=_t("80"))  # fmt: skip
    assert "entry" in refused.value.errors
