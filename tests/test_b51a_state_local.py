"""B51a: state and local wage decisions and the contract-terms checklist (design 7.4h).
SAMPLE data only: no real state act, wage determination, contract or citation.

Done when: test_at_st1_state_prevailing_wage and test_at_st3_contract_terms_checklist pass
(AT-ST2 and release check 18 are B51b).
"""

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from test_b17c2b_typed_snapshots import _card
from test_b18a_steps import Team, _accept, _bid, _through
from test_b19a_grids import _file
from test_b20a_estimate import WAGE
from test_b31a_forms import _federal
from test_b58a_regulatory import _baseline, _verify
from test_b59b_wage_decisions import _money

from app.estimating import acceptance, evaluation, regulatory, statelocal
from app.estimating import wagedecisions as wd
from app.estimating.contracts import BidType, FundingSource, RoutingAnswers
from app.estimating.grids import GridInputError
from app.estimating.models import (
    Bid,
    BidDeleteRefused,
    ContractTerm,
    Risk,
    StepDefinition,
    WageDecision,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
STATE_ACT = "SAMPLE State Prevailing Wage Act § 1"


@pytest.fixture
def team() -> Team:
    t = Team()
    _card(t.admin, timezone.localdate(), [(WAGE, "40", "10", "30")], "SAMPLE card")
    return t


def _state_bid(team: Team, bid_no: str) -> Bid:
    routing = RoutingAnswers(FundingSource.STATE_LOCAL, defense_buyer=False, dfars_clauses=False)
    bid = _bid(team, bid_no, routing=routing)
    assert bid.bid_type == BidType.STATE_LOCAL
    return bid


def _state_decision(bid: Bid, team: Team, authority: str = "State") -> WageDecision:
    d = wd.add_decision(
        bid,
        by=team.estimator,
        identifier="SAMPLE-ST-0001",
        modification_no="0",
        locality="SAMPLE County",
        construction_type="Building",
        issuing_authority=authority,
        authority_ref="SAMPLE State Department of Labor determination SAMPLE-ST-0001",
    )
    wd.add_rate(d, WAGE, by=team.estimator, base_rate=_money("44"), fringe=_money("12"))
    wd.record_check(d, by=team.lead)
    file = _file(bid, "SAMPLE-state-determination.pdf", team.lead)
    wd.determine(d, by=team.lead, authority="SAMPLE: state act, state public project",
                 file_id=str(file.pk))  # fmt: skip
    d.refresh_from_db()
    return d


def _g5(bid: Bid) -> evaluation.CheckLine:
    return {g.check_id: g for g in evaluation.evaluate(bid).gates}[wd.GATE_ID]


def _step3(bid: Bid) -> list[str]:
    result = acceptance.run(bid, StepDefinition.objects.get(number=3))
    return [r for r in result.reasons if r.startswith(f"{statelocal.GUARD_ID}: ")]


def test_at_st1_state_prevailing_wage(team: Team) -> None:
    """AT-ST1: a state-issued wage determination can govern; its applicability stays Not
    verified until a regulatory check exists (and is verified and applies)."""
    bid = _state_bid(team, "SAMPLE-B51-001")
    d = _state_decision(bid, team)
    assert (d.status, d.issuing_authority) == ("Governing", "State")
    assert d.authority_ref.startswith("SAMPLE State Department of Labor")

    marker, why = wd.applicability(d)
    assert marker is Marker.NOT_VERIFIED and "no verified regulatory check" in why
    gate = _g5(bid)
    assert gate.outcome == "Not verified"
    assert any("applicability Not verified" in r for r in gate.reasons)

    _baseline(bid, team)
    check = regulatory.add_check(bid, "WageDecision", STATE_ACT, by=team.lead, material="Y")
    wd.link_applicability(d, check, by=team.estimator)
    d.refresh_from_db()
    marker, why = wd.applicability(d)
    assert marker is Marker.NOT_VERIFIED and "not checked yet" in why  # exists, not verified

    _verify(check, team, applies="No")
    d.refresh_from_db()
    assert wd.applicability(d)[0] is Marker.NOT_VERIFIED  # verified, but does not apply

    check.refresh_from_db()
    _verify(check, team, applies="Yes", verified_value="SAMPLE: applies to this project")
    d.refresh_from_db()
    assert wd.applicability(d) == (Marker.NONE, "")
    assert not any("applicability" in r for r in _g5(bid).reasons)
    assert _g5(bid).outcome == "Passed"


def test_b51a_wage_authority_rules(team: Team) -> None:
    """Federal decisions keep 7.4d (no 7.4h check); bad authorities and checks are refused;
    a modification keeps its authority and needs its own applicability check."""
    bid = _state_bid(team, "SAMPLE-B51-002")
    with pytest.raises(GridInputError) as bad:
        wd.add_decision(bid, by=team.estimator, identifier="SAMPLE-X", modification_no="0",
                        locality="SAMPLE", construction_type="Building",
                        issuing_authority="County")  # fmt: skip
    assert "issuing_authority" in bad.value.errors
    with pytest.raises(IntegrityError), transaction.atomic():
        WageDecision.objects.create(
            bid=bid,
            version=bid.versions.get(),
            identifier="X",
            modification_no="0",
            locality="X",
            construction_type="X",
            issuing_authority="County",
            created_by=team.estimator,
        )

    fed = wd.add_decision(
        bid,
        by=team.estimator,
        identifier="SAMPLE-WD-0001",
        modification_no="0",
        locality="SAMPLE",
        construction_type="Building",
    )
    assert fed.issuing_authority == "Federal" and wd.applicability(fed) == (Marker.NONE, "")

    _baseline(bid, team)
    check = regulatory.add_check(bid, "WageDecision", STATE_ACT, by=team.lead)
    clause = regulatory.add_check(bid, "Clause", "SAMPLE 52.000-1", by=team.lead)
    with pytest.raises(GridInputError) as federal:
        wd.link_applicability(fed, check, by=team.estimator)
    assert "issuing_authority" in federal.value.errors

    local = _state_decision(bid, team, authority="Local")
    with pytest.raises(GridInputError) as wrong:
        wd.link_applicability(local, clause, by=team.estimator)
    assert "applicability_check" in wrong.value.errors
    with pytest.raises(GridInputError):
        wd.link_applicability(local, check, by=team.outsider)

    mod = wd.receive_modification(local, by=team.estimator, modification_no="1")
    assert (mod.issuing_authority, mod.authority_ref) == ("Local", local.authority_ref)
    assert mod.applicability_check is None
    assert wd.applicability(mod)[0] is Marker.NOT_VERIFIED


def test_at_st3_contract_terms_checklist(team: Team) -> None:
    """AT-ST3: an unanswered material contract-terms item keeps step 3 open on non-federal
    work; answering it with a citation releases the hold. Federal work is not held."""
    bid = _state_bid(team, "SAMPLE-B51-003")
    found = statelocal.seed(bid, by=team.estimator)
    assert [t.item for t in found] == list(statelocal.ITEMS) and len(found) == 10
    assert statelocal.seed(bid, by=team.estimator) == found  # seeded once
    assert _step3(bid) == []  # nothing material yet

    term = statelocal.answer(bid, 1, by=team.estimator, material="Y")  # material, Unknown
    assert term.risk_id == "CT-01"
    risk = Risk.objects.get(bid=bid, risk_id="CT-01")
    assert (risk.material, risk.owner) == ("Y", team.estimator)
    assert "liquidated damages" in risk.description
    held = _step3(bid)
    assert held == [
        "7.4h: contract-terms item 1 (liquidated damages) is material and unanswered (7.4h)"
    ]

    _through(team, bid, 2)
    result = _accept(team, bid, 3)
    assert not result.ok and any(r.startswith("7.4h: ") for r in result.reasons)

    term = statelocal.answer(bid, 1, by=team.estimator, material="Y",
                             answer="SAMPLE: 500 per calendar day",
                             citation="SAMPLE contract § 00 72 00 art. 9")  # fmt: skip
    assert term.answered_on == timezone.localdate() and term.answered_by == team.estimator
    assert Risk.objects.filter(bid=bid, risk_id__startswith="CT-").count() == 1  # opened once
    assert _step3(bid) == []
    assert _accept(team, bid, 3).ok

    # Commercial work is held the same way; Federal work is not (7.4h: non-federal only).
    commercial = _bid(team, "SAMPLE-B51-004")
    assert commercial.bid_type == BidType.COMMERCIAL
    statelocal.seed(commercial, by=team.estimator)
    statelocal.answer(commercial, 6, by=team.estimator, material="Y")
    assert _step3(commercial) == [
        "7.4h: contract-terms item 6 (retainage) is material and unanswered (7.4h)"
    ]
    federal = _federal(team, "SAMPLE-B51-005")
    with pytest.raises(GridInputError):
        statelocal.seed(federal, by=team.estimator)
    assert _step3(federal) == []


def test_b51a_contract_terms_refusals(team: Team) -> None:
    """Answer and citation go together; material is Y, N or Unknown; bid team only; the
    database refuses an uncited answer; an item is never deleted."""
    bid = _state_bid(team, "SAMPLE-B51-006")
    statelocal.seed(bid, by=team.estimator)
    with pytest.raises(GridInputError) as uncited:
        statelocal.answer(bid, 2, by=team.estimator, answer="SAMPLE: mutual")
    assert "citation" in uncited.value.errors
    with pytest.raises(GridInputError) as unanswered:
        statelocal.answer(bid, 2, by=team.estimator, citation="SAMPLE § 1")
    assert "answer" in unanswered.value.errors
    with pytest.raises(GridInputError) as material:
        statelocal.answer(bid, 2, by=team.estimator, material="Maybe")
    assert "material" in material.value.errors
    with pytest.raises(GridInputError):
        statelocal.answer(bid, 11, by=team.estimator)
    with pytest.raises(GridInputError):
        statelocal.answer(bid, 2, by=team.outsider, material="Y")
    with pytest.raises(GridInputError):
        statelocal.seed(bid, by=team.outsider)

    # Not material: no risk row and no hold; marking it N after an answer keeps the answer.
    term = statelocal.answer(bid, 3, by=team.estimator, material="N")
    assert term.risk_id == "" and _step3(bid) == []
    # A T9 row already named CT-04 is not reused.
    taken_risk = Risk(bid=bid, risk_id="CT-04", description="SAMPLE", basis="SAMPLE",
                      owner=team.estimator, created_by=team.estimator)  # fmt: skip
    for name in ("low", "likely", "high", "carried"):
        setattr(taken_risk, name, Tracked.unknown("SAMPLE"))
    taken_risk.save()
    with pytest.raises(GridInputError) as taken:
        statelocal.answer(bid, 4, by=team.estimator, material="Y")
    assert "material" in taken.value.errors
    assert ContractTerm.objects.get(bid=bid, seq=4).material == "Unknown"

    row = ContractTerm.objects.get(bid=bid, seq=5)
    with pytest.raises(BidDeleteRefused):
        row.delete()
    row.answer = "SAMPLE uncited"
    with pytest.raises(IntegrityError), transaction.atomic():
        row.save()
