"""Phase outcome and "Start next phase" for qualifications-only bids (block B61b; design
7.3a.5, 7.3a.2, 4D.5 G-11; AT-Q5, AT-Q6).

7.3a.5: "The sources define no 'short-listed' status, so the outcome of a qualifications
phase is recorded, not turned into a new status":
- Shortlisted (written notice): the version stays SUBMITTED, phase_outcome Shortlisted;
  "Start next phase" creates the Phase 2 version, copying the carried-forward data with
  provenance and no approvals (start_next_phase).
- Not short-listed (written notice): NOT AWARDED and step 10 closeout (AT-Q6).
- No notice yet: SUBMITTED, outcome Unknown (the stored NULL; phase_badge shows Unknown).
- Withdrawn (Authorized Official record): WITHDRAWN through transitions.withdraw (B25b);
  7.3a.6's phase_outcome CHECK has no "Withdrawn", so the badge reads it from the status.
"Bid-level status shown on My Bids is the latest version's status, plus a phase badge
('Phase 1 – Shortlisted')": phase_badge(bid).

Build choices (B61b plan, standing approval 2026-12-04), each TODO(design):
- 7.3a.3 step 1 "the Bid Manager decides Phase 1 and, if short-listed, Phase 2": only the
  bid's Bid Manager presses Start next phase. The outcome is recorded by the bid team, as
  transitions.record_outcome (B25a).
- Step 10's seed start_after is status:SUBMITTED, so a Not short-listed outcome starts
  step 10 first, then moves the version to NOT AWARDED, in one transaction.
- The new Phase 2 version starts HOLD, and the bid's stored status follows it (7.3a.5);
  bid.procurement_phase and bid.price_required_this_phase keep their start values (the
  phase belongs to the version, 7.3a.2). Steps stay per bid (B18a): only steps 6 and 7
  reopen (B59c1); 7.3a does not say whether step 8 reopens for the Phase 2 package.
- 11.6 deadline reminder for "No notice yet": not built.
"""

from __future__ import annotations

from django.db import transaction

from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import evaluation, steps, transitions, versions
from app.estimating.contracts import ProcurementPhase
from app.estimating.models import (
    Bid,
    BidStep,
    BidTeamMember,
    BidVersion,
    EvaluationFactor,
    QualificationClaim,
    StepState,
    VersionReason,
)
from app.rules.contracts import Marker
from app.rules.status import BidStatus

SHORTLISTED, NOT_SHORTLISTED, UNKNOWN = "Shortlisted", "NotShortlisted", "Unknown"
WITHDRAWN = "Withdrawn"  # shown only; WITHDRAWN status (7.3a.5), not a stored outcome
CLOSEOUT_STEP = 10
LABELS = {
    ProcurementPhase.PHASE1.value: "Phase 1",
    ProcurementPhase.PHASE2.value: "Phase 2",
    ProcurementPhase.QUALIFICATIONS_ONLY.value: "Qualifications only",
    ProcurementPhase.PREQUALIFICATION.value: "Prequalification",
}
OUTCOME_WORDS = {NOT_SHORTLISTED: "Not short-listed"}


class PhaseRefused(Exception):
    """A phase outcome or Start next phase refused (the reason is in words)."""


def _latest(bid: Bid) -> BidVersion:
    version = bid.versions.order_by("-seq").first()
    if version is None:
        raise PhaseRefused("the bid has no version")
    return version


def _submitted_qualifications(bid: Bid) -> BidVersion:
    version = _latest(bid)
    if version.procurement_phase not in evaluation.G3_PHASES:
        raise PhaseRefused("a phase outcome is recorded on a qualifications-only version (7.3a.5)")
    if version.status != BidStatus.SUBMITTED.value:
        raise PhaseRefused("the phase outcome is recorded after the version is SUBMITTED")
    if version.phase_outcome not in (None, UNKNOWN):
        raise PhaseRefused(f"this version's outcome is already recorded ({version.phase_outcome})")
    return version


def record_phase_outcome(bid: Bid, outcome: str, *, notice_file_id: str, by: User) -> BidVersion:
    """7.3a.5: record Shortlisted (stays SUBMITTED) or NotShortlisted (NOT AWARDED, step 10
    opened) on the written notice, a current file of the bid."""
    if outcome not in (SHORTLISTED, NOT_SHORTLISTED):
        raise PhaseRefused(
            "record Shortlisted or NotShortlisted; a withdrawal is the Authorized "
            "Official's record (Withdraw the bid)"
        )
    if not BidTeamMember.objects.filter(bid=bid, user=by).exists():
        raise PhaseRefused("only the bid team records the phase outcome")
    notice = transitions.file_of(bid, notice_file_id)
    if notice is None:
        raise PhaseRefused("the outcome needs the written notice as a current file of this bid")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        version = _submitted_qualifications(bid)
        if outcome == NOT_SHORTLISTED:
            _open_closeout(bid, by)
            version = transitions.record_outcome(
                bid, awarded=False, notice_file_id=str(notice.file_id), by=by
            )
        version.phase_outcome = outcome
        version.phase_outcome_doc_id = str(notice.file_id)
        version.updated_by = by
        version.save()
        return version


def _open_closeout(bid: Bid, by: User) -> None:
    """Start step 10 while the bid is still SUBMITTED (its seed start_after)."""
    row = BidStep.objects.filter(bid=bid, step_id=CLOSEOUT_STEP).first()
    if row is not None and row.state in (StepState.IN_PROGRESS, StepState.ACCEPTED):
        return
    steps.start_step(bid.bid_id, CLOSEOUT_STEP, by=str(by.pk))


def start_next_phase(bid: Bid, *, by: User, detail: str) -> versions.NewVersion:
    """7.3a.5 "Start next phase" on a Shortlisted version (AT-Q5): the Phase 2 priced
    version (price_required true, T12 check 5 seeded blank), the carried-forward data
    copied with provenance and no approvals (G-11)."""
    if not steps._may_act(bid, str(by.pk), Designation.BID_MANAGER.value):
        raise PhaseRefused("only the bid's Bid Manager starts the next phase (7.3a.3 step 1)")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        version = _latest(bid)
        if version.phase_outcome != SHORTLISTED or version.status != BidStatus.SUBMITTED.value:
            raise PhaseRefused(
                "Start next phase needs a SUBMITTED version with the outcome Shortlisted"
            )
        try:
            made = versions.new_version(
                bid,
                VersionReason.PHASE2.value,
                by=by,
                detail=detail,
                phase=ProcurementPhase.PHASE2.value,
                price_required=True,
            )
        except versions.VersionRefused as refused:
            raise PhaseRefused(str(refused)) from refused
        bid.status = made.version.status  # 7.3a.5: the latest version's status
        bid.updated_by = by
        bid.save()
        return made


def _copy_qualifications(old: BidVersion, new: BidVersion, by: User) -> int:
    """G-11 copier: factors, then their claims (composite FK). Evidence and provenance are
    kept; the review is an approval and is not copied, so each claim is Not verified."""
    count = 0
    for factor in EvaluationFactor.objects.filter(version=old).order_by("factor_id"):
        versions.copy_row(factor, new, by)
        count += 1
    for claim in QualificationClaim.objects.filter(version=old).order_by("claim_id"):
        versions.copy_row(
            claim, new, by, clear=("reviewed_by", "reviewed_at"), marker=Marker.NOT_VERIFIED.value
        )
        count += 1
    return count


def phase_badge(bid: Bid) -> str:
    """7.3a.5 phase badge for the latest version, e.g. "Phase 1 – Shortlisted"; blank
    for a version that is not part of a phased competition."""
    version = _latest(bid)
    label = LABELS.get(version.procurement_phase)
    if label is None:
        return ""
    outcome = version.phase_outcome
    if version.status == BidStatus.WITHDRAWN.value:
        outcome = WITHDRAWN
    elif outcome is None and version.procurement_phase in evaluation.G3_PHASES:
        outcome = UNKNOWN if version.status == BidStatus.SUBMITTED.value else None
    return label if outcome is None else f"{label} – {OUTCOME_WORDS.get(outcome, outcome)}"


def load() -> None:
    """Called by apps.py before versioncopy.load() (B59c2 keeps its copiers last)."""
    versions.register_copy("qualification", _copy_qualifications)
