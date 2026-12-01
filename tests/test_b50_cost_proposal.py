"""Block B50: 7.5b cost proposals, data certification and gate G-16 (AT-CP1, AT-CP2).

SAMPLE data only: invented bids, people, rates and files.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b21a_markups import team as team  # noqa: PLC0414

from app.estimating import acceptance, costproposal, evaluation, pricing, strategies
from app.estimating.acceptance import Outcome
from app.estimating.grids import GridInputError
from app.estimating.models import (
    Bid,
    BidAction,
    BidApproval,
    CostProposal,
    RegulatoryCheck,
    StepDefinition,
)
from app.estimating.release import latest_version
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

AT_CP3 = "CAS, accounting system and certified-data threshold (AT-CP3) Not verified"


def _money(amount: str, source: str | None = None) -> Tracked:
    return Tracked(Decimal(amount), Marker.NONE, source_ref=source)


def _cost_bid(team: Team, bid_no: str) -> Bid:
    bid = _bid(team, bid_no)
    bid.routing.q4_payment = costproposal.PAYMENT_TYPE
    bid.routing.save()
    return bid


def _check(bid: Bid, team: Team, applies: str) -> RegulatoryCheck:
    return RegulatoryCheck.objects.create(
        bid=bid,
        version=latest_version(bid),
        subject_type="Threshold",
        citation="SAMPLE certified cost or pricing data requirement",
        applies=applies,
        created_by=team.lead,
    )


def _elements(bid: Bid, team: Team, *, rate: Tracked) -> None:
    """Every 7.5b element with sourced rates, and one indirect rate (overhead)."""
    by = team.estimator
    costproposal.start(bid, by=by)
    add = costproposal.add_element
    add(bid, element="Direct labor", description="SAMPLE Pipefitter 100 h × 50",
        amount=_money("5000"), rate_source="SAMPLE company rate card", by=by)  # fmt: skip
    add(bid, element="Direct material", description="SAMPLE pipe", amount=_money("2000"), by=by)
    add(bid, element="Subcontracts", description="SAMPLE insulation", amount=_money("1000"), by=by)
    add(bid, element="Other direct costs", description="SAMPLE travel", amount=_money("300"), by=by)
    add(bid, element="Profit or fee", description="SAMPLE profit", amount=_money("800"), by=by)
    costproposal.add_indirect_rate(bid, name="SAMPLE Overhead", rate=rate,
                                   base=_money("5000"), by=by)  # fmt: skip


def _gate(bid: Bid) -> acceptance.TestResult:
    return costproposal.gate(Bid.objects.get(pk=bid.pk))


def _g16_holds(bid: Bid) -> list[str]:
    return [h.text for h in evaluation.evaluate(bid).hold_reasons if h.text.startswith("G-16")]


def _step_reasons(bid: Bid, number: int) -> list[str]:
    result = acceptance.run(bid, StepDefinition.objects.get(number=number))
    return [r for r in result.reasons if r.startswith("G-16:")]


@pytest.mark.django_db
def test_at_cp1_cost_proposal_elements(team: Team) -> None:
    """AT-CP1: a cost proposal with an Unknown indirect rate or rate source stays on HOLD."""
    unknown_rate = _cost_bid(team, "SAMPLE-CP1-A")
    _elements(unknown_rate, team, rate=pricing.unknown("SAMPLE overhead rate"))
    no_source = _cost_bid(team, "SAMPLE-CP1-B")
    _elements(no_source, team, rate=_money("0.15"))
    sourced = _cost_bid(team, "SAMPLE-CP1-C")
    _elements(sourced, team, rate=_money("0.15", "SAMPLE forward-pricing basis"))
    for bid in (unknown_rate, no_source, sourced):
        costproposal.decide_data_requirement(
            bid, "Other data", str(_check(bid, team, "No").check_id), by=team.lead
        )

    held = _gate(unknown_rate)
    assert held.outcome is Outcome.FAILED
    assert "Rate Unknown: indirect SAMPLE Overhead" in held.reasons
    assert _g16_holds(unknown_rate) == ["G-16 Cost-proposal inputs"]
    assert "G-16: Rate Unknown: indirect SAMPLE Overhead" in _step_reasons(unknown_rate, 6)

    held = _gate(no_source)
    assert held.outcome is Outcome.FAILED
    assert held.reasons == ("Rate source missing: indirect SAMPLE Overhead",)
    assert _g16_holds(no_source) == ["G-16 Cost-proposal inputs"]

    # Every element and rate source recorded: only the AT-CP3 checks (B72) remain.
    done = _gate(sourced)
    assert (done.outcome, done.reasons) == (Outcome.NOT_VERIFIED, (AT_CP3,))
    assert _step_reasons(sourced, 6) == []
    priced = pricing.price_bid(pricing.context_for(sourced))[0]
    assert (priced.price.value, priced.price.marker) == (Decimal("9850"), Marker.NONE)


@pytest.mark.django_db
def test_at_cp2_data_certification(team: Team) -> None:
    """AT-CP2: when the regulatory check says certified data is required, release fails
    without a data-currency date and the Authorized Official's certificate record."""
    bid = _cost_bid(team, "SAMPLE-CP2")
    _elements(bid, team, rate=_money("0.15", "SAMPLE forward-pricing basis"))
    costproposal.decide_data_requirement(
        bid, "Certified", str(_check(bid, team, "Yes").check_id), by=team.lead
    )
    evidence = _file(bid, "SAMPLE certificate.pdf", team.official)

    held = _gate(bid)
    assert held.reasons == (
        "Data-currency date not recorded",
        "Certificate of current cost or pricing data not recorded",
    )
    assert _g16_holds(bid) == ["G-16 Cost-proposal inputs"]
    assert _step_reasons(bid, 6) == ["G-16: Data-currency date not recorded"]
    with pytest.raises(GridInputError, match="data-currency date first"):
        costproposal.record_certificate(bid, str(evidence.pk), by=team.official)

    costproposal.record_data_currency_date(bid, timezone.localdate(), by=team.lead)
    assert _step_reasons(bid, 6) == [] and _step_reasons(bid, 7) == []
    held = _gate(bid)
    assert held.reasons == ("Certificate of current cost or pricing data not recorded",)
    assert _g16_holds(bid) == ["G-16 Cost-proposal inputs"]  # release still fails

    with pytest.raises(GridInputError, match="Authorized Official"):
        costproposal.record_certificate(bid, str(evidence.pk), by=team.lead)
    with pytest.raises(GridInputError, match="evidence file"):
        costproposal.record_certificate(bid, "no-such-file", by=team.official)
    record = costproposal.record_certificate(bid, str(evidence.pk), by=team.official)
    assert record.action == BidAction.COST_DATA_CERTIFICATE
    assert record.designation == "Authorized Official" and record.evidence_id == evidence.pk
    assert BidApproval.objects.filter(bid=bid).count() == 1
    done = _gate(bid)
    assert (done.outcome, done.reasons) == (Outcome.NOT_VERIFIED, (AT_CP3,))


@pytest.mark.django_db
def test_b50_g16_holds_step_6_and_price_approval(team: Team) -> None:
    bid = _cost_bid(team, "SAMPLE-CP-STEPS")
    assert _step_reasons(bid, 6) == ["G-16: Cost proposal not started for this bid version"]
    costproposal.start(bid, by=team.estimator)
    missing = _step_reasons(bid, 7)
    assert "G-16: Cost element missing: Direct labor" in missing
    assert "G-16: Data requirement (certified, other or none) not decided" in missing
    assert acceptance.run(bid, StepDefinition.objects.get(number=6)).outcome is Outcome.FAILED

    other = _bid(team, "SAMPLE-CP-LUMP")  # not a cost proposal: G-16 does not apply
    assert _step_reasons(other, 6) == []
    assert _gate(other).outcome is Outcome.PASSED
    assert _g16_holds(other) == []


@pytest.mark.django_db
def test_b50_refusals_and_database_rules(team: Team) -> None:
    bid = _cost_bid(team, "SAMPLE-CP-REFUSE")
    with pytest.raises(GridInputError, match="start the cost proposal"):
        costproposal.add_element(bid, element="Direct labor", description="x",
                                 amount=_money("1"), by=team.estimator)  # fmt: skip
    costproposal.start(bid, by=team.estimator, cost_type_work=True)
    with pytest.raises(GridInputError, match="one of"):
        costproposal.add_element(bid, element="Bonus", description="SAMPLE",
                                 amount=_money("1"), by=team.estimator)  # fmt: skip
    unsure = _check(bid, team, "Not verified")
    with pytest.raises(GridInputError, match="does not say certified data applies"):
        costproposal.decide_data_requirement(bid, "Certified", str(unsure.check_id), by=team.lead)
    with pytest.raises(GridInputError, match="regulatory_check of this bid"):
        costproposal.decide_data_requirement(bid, "No data", "", by=team.lead)
    with pytest.raises(GridInputError, match="only when certified"):
        costproposal.record_data_currency_date(bid, date(2026, 11, 2), by=team.lead)
    costproposal.decide_data_requirement(
        bid, "Certified", str(_check(bid, team, "Yes").check_id), by=team.lead
    )
    tomorrow = timezone.localdate() + timedelta(days=1)
    with pytest.raises(GridInputError, match="future"):
        costproposal.record_data_currency_date(bid, tomorrow, by=team.lead)

    costproposal.add_element(bid, element="Direct material", description="SAMPLE valves",
                             amount=_money("400"), by=team.estimator)  # fmt: skip
    found = strategies.CostProposalStrategy().validate(pricing.context_for(bid))
    assert "Allowability of SAMPLE valves Not verified" in {f.message for f in found}

    header = CostProposal.objects.get(bid=bid)
    header.data_check = None
    with pytest.raises(IntegrityError), transaction.atomic():
        header.save()
