"""B18a: step engine, Appendix D3 step seed, reopen rules and the acceptance-test framework
(design 7.3, 7.3b, D3, D4, 11.6 permission matrix). SAMPLE data only."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date

import pytest
from test_b11a_signin import _account
from test_b17b_wizard import People
from test_b17c1_parties import _start

from app.core.access import grant_designation
from app.core.contracts import Designation
from app.core.models import ChangeLog, CompanyRole, User
from app.core.roledefaults import save_role_default
from app.estimating import acceptance, pricingterms, reconcile, steps
from app.estimating.acceptance import BidContext, Outcome, TestResult
from app.estimating.bids import confirm_bid_type
from app.estimating.contracts import BidRole, BidType, ProcurementPhase, TeamAssignment
from app.estimating.models import (
    Bid,
    BidStep,
    ChangeEvent,
    ChangeTrigger,
    StepApproval,
    StepDefinition,
)
from app.estimating.parties import start_parties
from app.estimating.steps import StepRefused
from app.rules.approvals import ApprovalRecord

pytestmark = pytest.mark.django_db


@contextmanager
def no_g4_guard() -> Iterator[None]:
    """Since B59a gate G-4 holds steps 6 and 7 while the SAMPLE bid's Q4 names no pricing
    strategy (4D.4 B inputs missing); B59a's tests cover that hold."""
    for step in (6, 7):
        acceptance.register_guard(step, pricingterms.GATE_ID, None)
    try:
        yield
    finally:
        for step in (6, 7):
            acceptance.register_guard(step, pricingterms.GATE_ID, pricingterms.problems)


@pytest.fixture(autouse=True)
def step6_stand_in() -> Iterator[None]:
    """Since B24a the app registers AT-S6 (bid-form reconciliation); these step-engine
    tests walk step 6 without T10 lines, so they use the Not built yet stand-in (and,
    since B59a, no G-4 guard)."""
    acceptance.unregister(reconcile.TEST_ID)
    with no_g4_guard():
        yield
    reconcile.load()


class Team(People):
    """B17b's SAMPLE accounts plus a Bid Manager, Compliance Officer and Bid Coordinator."""

    def __init__(self) -> None:
        super().__init__()
        self.manager, _ = _account("b18-manager")
        self.compliance, _ = _account("b18-compliance")
        self.coordinator, _ = _account("b18-coordinator")
        grant_designation(self.admin, self.manager, Designation.BID_MANAGER)
        grant_designation(self.admin, self.compliance, Designation.COMPLIANCE_OFFICER)
        save_role_default(
            self.admin,
            CompanyRole.BID_COORDINATOR,
            None,
            date.today(),
            [str(self.coordinator.pk)],
            "SAMPLE",
        )


@pytest.fixture
def team() -> Team:
    return Team()


@pytest.fixture
def scope_map(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A SAMPLE scope map exists (the takeoff block registers the real probe)."""
    monkeypatch.setitem(steps.OUTPUT_PROBES, "scope_map", lambda bid: True)
    yield


def _bid(team: Team, bid_no: str, **changes: object) -> Bid:
    members = (
        TeamAssignment(str(team.reviewer.pk), Designation.SECOND_REVIEWER),
        TeamAssignment(str(team.pricing.pk), Designation.PRICING_APPROVER),
        TeamAssignment(str(team.official.pk), Designation.AUTHORIZED_OFFICIAL),
        TeamAssignment(str(team.lead.pk)),
        TeamAssignment(str(team.manager.pk)),
        TeamAssignment(str(team.compliance.pk)),
        TeamAssignment(str(team.coordinator.pk)),
    )
    start = replace(_start(team, BidRole.PRIME, bid_no), team=members, **changes)  # type: ignore[arg-type]
    return Bid.objects.get(bid_id=start_parties(start, by=str(team.estimator.pk)))


def _ok(user: User, designation: str) -> ApprovalRecord:
    return ApprovalRecord(
        action="Accept step",
        person=str(user.pk),
        official_name=f"SAMPLE {user.username}",
        designation=designation,
        on=date.today(),
        evidence_file="SAMPLE-evidence.pdf",
    )


def _accept(team: Team, bid: Bid, number: int) -> TestResult:
    who = {
        0: (team.compliance, "Compliance Officer"),
        1: (team.manager, "Bid Manager"),
        2: (team.coordinator, "Bid Coordinator"),
        3: (team.lead, "Contracts Lead"),
        4: (team.estimator, "Estimator"),
        5: (team.estimator, "Estimator"),
        6: (team.estimator, "Estimator"),
    }[number]
    steps.start_step(bid.bid_id, number, by=str(team.estimator.pk))
    return steps.try_accept(bid.bid_id, number, _ok(*who), decision="Bid" if number == 1 else "")


def _through(team: Team, bid: Bid, last: int) -> None:
    for number in range(last + 1):
        assert _accept(team, bid, number).ok


def _price_approved(team: Team, bid: Bid) -> None:
    _through(team, bid, 6)
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    steps.record_review(bid.bid_id, _ok(team.reviewer, "Second Reviewer"))
    assert steps.approve_price(bid.bid_id, _ok(team.pricing, "Pricing Approver")).ok


def _active(bid: Bid, number: int) -> list[StepApproval]:
    return list(StepApproval.objects.filter(bid=bid, step_id=number, cleared_at__isnull=True))


# --- Seed (Appendix D3, 7.3b, 11.6 permission matrix) --------------------------------


def test_b18a_step_seed_matches_d3_and_the_permission_matrix() -> None:
    rows = {d.number: d for d in StepDefinition.objects.all()}
    assert sorted(rows) == list(range(11))
    assert {n: d.accountable_designation for n, d in rows.items()} == {
        0: "Compliance Officer",
        1: "Bid Manager",
        2: "Bid Coordinator",
        3: "Contracts Lead",
        4: "Estimator",
        5: "Estimator",
        6: "Estimator",
        7: "Second Reviewer",
        8: "Bid Coordinator",
        9: "Authorized Official",
        10: "Bid Manager",
    }
    assert rows[5].start_after == [
        "decision:bid",
        "output:scope_map|output:preliminary_scope_map",
    ]
    assert rows[6].start_after == ["step:2", "step:3", "step:4", "step:5"]
    assert rows[7].failure_action == "Return to steps 4–6"
    assert [n for n, d in rows.items() if d.required_before_price_approval] == list(range(8))
    assert rows[6].acceptance_test_id == "AT-S6" and rows[2].acceptance_test_id == "D3-S2"


# --- AT-E4 (11.3): addendum rework ---------------------------------------------------


def test_at_e4_addendum_rework(team: Team, scope_map: None) -> None:
    bid = _bid(team, "SAMPLE-B18-E4")
    _price_approved(team, bid)
    assert len(_active(bid, 7)) == 2

    change = steps.record_change(
        bid.bid_id, ChangeTrigger.ADDENDUM, by=str(team.estimator.pk), detail="SAMPLE SF 30 A0001"
    )
    assert change.steps_reopened == [2, 3, 4, 5, 6]  # Q5 from the bid's own snapshot
    state = steps.states(bid)
    assert [state[n] for n in (2, 3, 4, 5, 6)] == ["reopened"] * 5
    assert state[7] == "reopened" and state[0] == state[1] == "accepted"
    for number in (2, 3, 4, 5, 6, 7):  # their approvals and the Pricing Approver's cleared
        assert _active(bid, number) == []
    cleared = StepApproval.objects.filter(bid=bid, cleared_by_change=change)
    assert {a.step_id for a in cleared} == {2, 3, 4, 5, 6, 7}
    assert len(_active(bid, 0)) == len(_active(bid, 1)) == 1  # not touched
    logged = ChangeLog.objects.filter(record_type="estimating.StepApproval", bid_id=str(bid.bid_id))
    assert logged.filter(field="cleared_at", new__isnull=False).count() == 7
    with pytest.raises(StepRefused, match="price approval waits for: step:2"):
        steps.approve_price(bid.bid_id, _ok(team.pricing, "Pricing Approver"))

    # Reopened steps are worked and accepted again
    assert _accept(team, bid, 2).ok and steps.states(bid)[2] == "accepted"

    # The other Q6–Q8 rows (accepted defaults, read from the bid's snapshot)
    assert steps.steps_for(bid, ChangeTrigger.REVISED_DRAWING) == (2, 4, 5, 6)
    assert steps.steps_for(bid, ChangeTrigger.LATE_QUOTE) == (2, 4, 5, 6)
    assert steps.steps_for(bid, ChangeTrigger.WAGE_CHANGE) == (2, 3, 6)
    assert steps.steps_for(bid, ChangeTrigger.PRICE_CHANGE) == (6, 7)
    with pytest.raises(StepRefused, match="bid team"):
        steps.record_change(
            bid.bid_id, ChangeTrigger.LATE_QUOTE, by=str(team.outsider.pk), detail="SAMPLE"
        )


# --- AT-E5 (11.3): step 5 start gate -------------------------------------------------


def test_at_e5_step5_start_gate(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    bid = _bid(team, "SAMPLE-B18-E5")
    me = str(team.estimator.pk)
    with pytest.raises(StepRefused, match="decision:bid"):
        steps.start_step(bid.bid_id, 2, by=me)
    _through(team, bid, 1)
    steps.start_step(bid.bid_id, 4, by=me)  # 2, 3 and 4 start after the bid decision
    with pytest.raises(StepRefused, match="scope_map"):
        steps.start_step(bid.bid_id, 5, by=me)
    assert steps.states(bid)[5] == "not_started"

    monkeypatch.setitem(steps.OUTPUT_PROBES, "preliminary_scope_map", lambda b: True)
    assert steps.start_step(bid.bid_id, 5, by=me).state == "in_progress"  # 7.3b, Q9

    no_bid = _bid(team, "SAMPLE-B18-E5N")
    steps.start_step(no_bid.bid_id, 0, by=me)
    steps.try_accept(no_bid.bid_id, 0, _ok(team.compliance, "Compliance Officer"))
    steps.start_step(no_bid.bid_id, 1, by=me)
    steps.try_accept(no_bid.bid_id, 1, _ok(team.manager, "Bid Manager"), decision="No bid")
    with pytest.raises(StepRefused, match="decision:bid"):
        steps.start_step(no_bid.bid_id, 2, by=me)


def test_at_e5_qualifications_only_does_not_enforce_step5_start(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B18-QO", procurement_phase=ProcurementPhase.QUALIFICATIONS_ONLY)
    _through(team, bid, 1)
    assert steps.start_step(bid.bid_id, 5, by=str(team.estimator.pk)).state == "in_progress"


# --- AT-E6 (11.3): price approval gate -----------------------------------------------


def test_at_e6_price_approval_gate(team: Team, scope_map: None) -> None:
    bid = _bid(team, "SAMPLE-B18-E6")
    me = str(team.estimator.pk)
    _through(team, bid, 5)
    steps.start_step(bid.bid_id, 6, by=me)  # drafted early is fine (7.3b)
    pricing = _ok(team.pricing, "Pricing Approver")
    with pytest.raises(StepRefused, match="waits for: step:6"):
        steps.approve_price(bid.bid_id, pricing)
    with pytest.raises(StepRefused, match="step:6"):
        steps.start_step(bid.bid_id, 7, by=me)

    assert steps.try_accept(bid.bid_id, 6, _ok(team.estimator, "Estimator")).ok
    steps.start_step(bid.bid_id, 7, by=me)
    with pytest.raises(StepRefused, match="Second Reviewer's review record"):
        steps.approve_price(bid.bid_id, pricing)
    with pytest.raises(StepRefused, match="Second Reviewer"):  # the designation on this bid
        steps.record_review(bid.bid_id, _ok(team.pricing, "Second Reviewer"))
    with pytest.raises(StepRefused, match="7 is accepted by the second review"):
        steps.try_accept(bid.bid_id, 7, _ok(team.reviewer, "Second Reviewer"))

    steps.record_review(bid.bid_id, _ok(team.reviewer, "Second Reviewer"))
    assert steps.states(bid)[7] == "awaiting_approval"
    with pytest.raises(StepRefused, match="Pricing Approver on this bid"):
        steps.approve_price(bid.bid_id, _ok(team.reviewer, "Pricing Approver"))
    result = steps.approve_price(bid.bid_id, pricing)
    assert result.outcome is Outcome.NOT_VERIFIED  # D3-S7 variance part not built yet
    assert steps.states(bid)[7] == "accepted"
    assert [a.action for a in _active(bid, 7)] == ["Second review", "Price approval"]


def test_b18a_second_reviewer_is_not_the_preparer(team: Team, scope_map: None) -> None:
    bid = _bid(team, "SAMPLE-B18-IND")
    _through(team, bid, 6)
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    # The starter holds Second Reviewer too; give him the bid designation by hand (SAMPLE)
    bid.team.create(user=team.estimator, designation="Second Reviewer", created_by=team.estimator)
    with pytest.raises(StepRefused, match="not be the preparer"):
        steps.record_review(bid.bid_id, _ok(team.estimator, "Second Reviewer"))


# --- AT-E7 (11.3): step 7 failure ----------------------------------------------------


def test_at_e7_step7_failure(team: Team, scope_map: None) -> None:
    bid = _bid(team, "SAMPLE-B18-E7")
    _through(team, bid, 6)
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    steps.record_review(bid.bid_id, _ok(team.reviewer, "Second Reviewer"))
    with pytest.raises(StepRefused, match="reason"):
        steps.fail_step(bid.bid_id, 7, by=str(team.reviewer.pk), reason=" ")
    change = steps.fail_step(
        bid.bid_id, 7, by=str(team.reviewer.pk), reason="SAMPLE variance not explained"
    )
    assert change is not None and change.trigger == "Step 7 failure"
    assert change.steps_reopened == [4, 5, 6]
    state = steps.states(bid)
    assert [state[n] for n in (4, 5, 6)] == ["reopened"] * 3
    assert state[7] == "failed" and state[2] == state[3] == "accepted"
    for number in (4, 5, 6, 7):
        assert _active(bid, number) == []
    assert BidStep.objects.get(bid=bid, step_id=7).note == "Return to steps 4–6"
    assert steps.start_step(bid.bid_id, 4, by=str(team.estimator.pk)).state == "in_progress"


# --- AT-E28 (step part): a bid-type change reopens step 3 ----------------------------


def test_at_e28_bid_type_change_reopens_step3(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B18-E28")
    lead = str(team.lead.pk)
    confirm_bid_type(bid.bid_id, BidType.COMMERCIAL, by=lead)  # first confirmation
    assert not ChangeEvent.objects.filter(bid=bid).exists()
    _through(team, bid, 3)
    confirm_bid_type(bid.bid_id, BidType.STATE_LOCAL, by=lead, reason="SAMPLE state funding")
    change = ChangeEvent.objects.get(bid=bid)
    assert (change.trigger, change.steps_reopened) == ("Bid type change", [3])
    state = steps.states(bid)
    assert state[3] == "reopened" and state[2] == "accepted" and _active(bid, 3) == []


# --- Acceptance-test framework and permissions ---------------------------------------


class _FailingStep2:
    id = "D3-S2"

    def evaluate(self, ctx: BidContext) -> TestResult:
        return TestResult.failed([f"SAMPLE row on {ctx.bid.bid_no} not Applicable"])


def test_b18a_acceptance_test_failure_and_not_built_tests(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B18-AT")
    _through(team, bid, 1)
    assert _active(bid, 1)[0].test_outcome == "Not verified"
    assert "D3-S1 not built yet" in _active(bid, 1)[0].test_notes
    acceptance.register(_FailingStep2())
    try:
        result = _accept(team, bid, 2)
    finally:
        acceptance.unregister("D3-S2")
    assert result.outcome is Outcome.FAILED and not result.ok
    row = BidStep.objects.get(bid=bid, step_id=2)
    assert (row.state, row.note) == ("failed", "Row stays Not verified; RFI logged")
    assert _active(bid, 2) == []
    assert _accept(team, bid, 2).ok  # restarted and accepted with the stand-in test


def test_b18a_only_the_designation_on_this_bid_accepts(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B18-PM")
    me = str(team.estimator.pk)
    steps.start_step(bid.bid_id, 0, by=me)
    with pytest.raises(StepRefused, match="Compliance Officer"):
        steps.try_accept(bid.bid_id, 0, _ok(team.manager, "Compliance Officer"))
    with pytest.raises(StepRefused, match="needs the Compliance Officer"):
        steps.try_accept(bid.bid_id, 0, _ok(team.compliance, "Bid Manager"))
    steps.try_accept(bid.bid_id, 0, _ok(team.compliance, "Compliance Officer"))
    steps.start_step(bid.bid_id, 1, by=me)
    with pytest.raises(StepRefused, match="Bid or No bid"):
        steps.try_accept(bid.bid_id, 1, _ok(team.manager, "Bid Manager"))
    steps.try_accept(bid.bid_id, 1, _ok(team.manager, "Bid Manager"), decision="Bid")
    steps.start_step(bid.bid_id, 2, by=me)
    with pytest.raises(StepRefused, match="Bid Coordinator"):  # not in the group
        steps.try_accept(bid.bid_id, 2, _ok(team.lead, "Bid Coordinator"))
    with pytest.raises(StepRefused, match="bid team"):
        steps.start_step(bid.bid_id, 3, by=str(team.outsider.pk))
