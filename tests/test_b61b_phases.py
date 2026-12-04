"""B61b: phase outcome and "Start next phase" (design 7.3a.5, 4D.5 G-11). SAMPLE data only:
invented bids, factors, claims, notices and people.

Done when: test_at_q5_carry_forward and test_at_q6_not_shortlisted pass, and B61a's
AT-Q1 to AT-Q4 and AT-C3 (tests/test_b61a_qualifications.py) still pass.
"""

from typing import cast

import pytest
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b61a_qualifications import _ready_bid

from app.core.models import BidFile
from app.estimating import evaluation, phases, release, steps, transitions
from app.estimating.models import (
    Bid,
    EstimateLine,
    EvaluationFactor,
    QualificationClaim,
    StepApproval,
)
from app.estimating.phases import PhaseRefused
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _submitted(team: Team, bid_no: str) -> tuple[Bid, BidFile]:
    """A READY Prequalification version (B61a AT-Q1 walk), submitted with a receipt; the
    returned file is the SAMPLE written notice."""
    bid, _evidence = _ready_bid(team, bid_no)
    receipt = _file(bid, "SAMPLE-receipt.pdf", team.estimator)
    transitions.submit(bid, str(receipt.file_id), by=team.official)
    return bid, _file(bid, "SAMPLE-phase-notice.pdf", team.estimator)


def test_at_q5_carry_forward(team: Team) -> None:
    """AT-Q5: "Start next phase" on a Shortlisted version creates a priced version with
    draft pricing copied, no approvals copied, and T12 check 5 re-enabled."""
    bid, notice = _submitted(team, "SAMPLE-B61B-Q5")
    assert phases.phase_badge(bid) == "Prequalification – Unknown"  # no notice yet
    with pytest.raises(PhaseRefused, match="Shortlisted"):
        phases.start_next_phase(bid, by=team.manager, detail="SAMPLE: invited to Phase 2")
    phases.record_phase_outcome(bid, "Shortlisted", notice_file_id=str(notice.file_id),
                                by=team.manager)  # fmt: skip
    phase1 = bid.versions.get(seq=1)
    assert (phase1.status, phase1.phase_outcome) == (BidStatus.SUBMITTED.value, "Shortlisted")
    assert phase1.phase_outcome_doc_id == str(notice.file_id)
    assert phases.phase_badge(bid) == "Prequalification – Shortlisted"
    with pytest.raises(PhaseRefused, match="Bid Manager"):
        phases.start_next_phase(bid, by=team.estimator, detail="SAMPLE")

    made = phases.start_next_phase(bid, by=team.manager, detail="SAMPLE: invited to Phase 2")
    new = made.version
    assert (new.seq, new.reason, new.procurement_phase) == (2, "Phase2", "Phase2")
    assert new.price_required is True and new.phase_outcome is None
    bid.refresh_from_db()
    assert new.status == bid.status == BidStatus.HOLD.value  # bid-level = latest version
    assert not evaluation.qualifications_only(bid)
    assert phases.phase_badge(bid) == "Phase 2"
    # Draft pricing carried forward: the T5 line is still Unknown, the inputs are copied.
    qty = cast(Tracked, EstimateLine.objects.get(bid=bid).qty)
    assert qty.marker is Marker.UNKNOWN
    assert made.copied["release_terms"] == 1 and made.copied["qualification"] == 2
    # Factors and claims copied with provenance and evidence, but no review (approval).
    old_claim = QualificationClaim.objects.get(version=phase1, claim_id="C-1")
    claim = QualificationClaim.objects.get(version=new, claim_id="C-1")
    assert old_claim.reviewed_by is not None
    assert claim.reviewed_by is None and claim.reviewed_at is None
    assert claim.marker == Marker.NOT_VERIFIED.value
    assert claim.evidence_attachment_id == old_claim.evidence_attachment_id
    assert claim.created_by_id == old_claim.created_by_id == team.estimator.pk
    assert EvaluationFactor.objects.filter(version=new, factor_id="F-1").exists()
    # No approvals copied: step 7 (the review) reopened, its approval cleared.
    assert steps.states(bid)[7] == "reopened"
    assert not StepApproval.objects.filter(bid=bid, step_id=7, cleared_at__isnull=True).exists()
    # T12 check 5 re-enabled: seeded blank on the priced version, and it fails until passed.
    t12 = {r.check_id: (r.result, r.na_reason) for r in release.rows(bid)}
    assert t12["05"] == ("", "") and t12["06"] == ("", "")
    found = evaluation.evaluate(bid)
    assert found.status == BidStatus.HOLD.value
    with pytest.raises(PhaseRefused, match="Shortlisted"):  # only once per Shortlisted version
        phases.start_next_phase(bid, by=team.manager, detail="SAMPLE again")


def test_at_q6_not_shortlisted(team: Team) -> None:
    """AT-Q6: a written notice of non-selection moves the version to NOT AWARDED and opens
    step 10."""
    bid, notice = _submitted(team, "SAMPLE-B61B-Q6")
    assert steps.states(bid)[10] == "not_started"
    with pytest.raises(PhaseRefused, match="written notice"):
        phases.record_phase_outcome(bid, "NotShortlisted", notice_file_id="999999",
                                    by=team.manager)  # fmt: skip
    phases.record_phase_outcome(bid, "NotShortlisted", notice_file_id=str(notice.file_id),
                                by=team.manager)  # fmt: skip
    bid.refresh_from_db()
    version = bid.versions.get(seq=1)
    assert version.status == bid.status == BidStatus.NOT_AWARDED.value
    assert version.phase_outcome == "NotShortlisted"
    assert version.phase_outcome_doc_id == version.outcome_attachment_id == str(notice.file_id)
    assert steps.states(bid)[10] == "in_progress"
    assert phases.phase_badge(bid) == "Prequalification – Not short-listed"
    with pytest.raises(PhaseRefused, match="Shortlisted"):
        phases.start_next_phase(bid, by=team.manager, detail="SAMPLE")
    with pytest.raises(PhaseRefused):  # the outcome is a record: not recorded twice
        phases.record_phase_outcome(bid, "Shortlisted", notice_file_id=str(notice.file_id),
                                    by=team.manager)  # fmt: skip


def test_b61b_outcome_refusals(team: Team) -> None:
    """The outcome needs a SUBMITTED qualifications-only version and the bid team;
    Withdrawn is the Authorized Official's withdrawal, not a recorded outcome."""
    bid, _evidence = _ready_bid(team, "SAMPLE-B61B-R")
    notice = _file(bid, "SAMPLE-phase-notice.pdf", team.estimator)
    with pytest.raises(PhaseRefused, match="SUBMITTED"):
        phases.record_phase_outcome(bid, "Shortlisted", notice_file_id=str(notice.file_id),
                                    by=team.manager)  # fmt: skip
    with pytest.raises(PhaseRefused, match="Withdraw"):
        phases.record_phase_outcome(bid, "Withdrawn", notice_file_id=str(notice.file_id),
                                    by=team.manager)  # fmt: skip
    with pytest.raises(PhaseRefused, match="bid team"):
        phases.record_phase_outcome(bid, "Shortlisted", notice_file_id=str(notice.file_id),
                                    by=team.outsider)  # fmt: skip
    assert phases.phase_badge(bid) == "Prequalification"  # HOLD/READY: no outcome yet
    transitions.withdraw(bid, str(notice.file_id), by=team.official)
    assert phases.phase_badge(bid) == "Prequalification – Withdrawn"


def test_b61b_copier_registered_before_b59c2() -> None:
    from app.estimating.versioncopy import COPIES
    from app.estimating.versions import COPIERS

    names = list(COPIERS)
    assert names.index("qualification") < names.index(COPIES[0][0])
