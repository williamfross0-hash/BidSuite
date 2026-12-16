"""Bid status transitions with their evidence (block B25a; design 5.3, B08 status rules).

5.3 (Bid): "READY only when the release checklist passes and every required approval
record exists; SUBMITTED only with a receipt-evidence attachment; AWARDED/NOT AWARDED only
with an attached notice or tabulation". HOLD and READY are worked out by the evaluation
service (B18b compute_status, never stored by hand); submit() and record_outcome() move the
latest bid version and the bid to SUBMITTED, AWARDED or NOT AWARDED through B08's
require_transition(), and keep the evidence file on the version.

Build choices (B25a plan, standing approval 2026-11-30), each TODO(design):
- 5.3 names no designation for SUBMITTED: the bid's Authorized Official presses Submit
  (7.4c T12: "before the Authorized Official releases the bid"); AWARDED / NOT AWARDED is
  recorded by a bid-team member.
- 7.4 bid_version.receipt_attachment_id is a text column (B17c2a): it holds the B13a file
  ID, checked against the bid. 7.4 has no column for the award notice: the extension
  bid_version.outcome_attachment_id holds it.

B25b: withdraw() – 5.3 "WITHDRAWN only with an approval record by the Authorized Official
designation and a withdrawal evidence file" (AT-X2). The bid's Authorized Official presses
Withdraw with the file; that creates the bid_approval row (action "Withdraw bid") and moves
the bid in one transaction. TODO(design): one file serves as the approval record's evidence
and as the withdrawal evidence (5.3 and 5.4 do not say whether they are separate files).
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import BidFile, User
from app.estimating.evaluation import PRACTICE_NEVER, compute_status
from app.estimating.models import Bid, BidAction, BidApproval, BidTeamMember, BidVersion
from app.rules.approvals import ApprovalRecord
from app.rules.status import (
    BidStatus,
    EvidenceFile,
    EvidenceKind,
    Machine,
    TransitionEvidence,
    TransitionRefused,
    TransitionResult,
    require_transition,
)


def _refuse(*reasons: str) -> TransitionRefused:
    return TransitionRefused(TransitionResult(False, reasons))


def is_authorized_official(bid: Bid, user: User) -> bool:
    """The person is the bid's Authorized Official and the role table says they hold it."""
    official = Designation.AUTHORIZED_OFFICIAL
    on_bid = BidTeamMember.objects.filter(bid=bid, user=user, designation=official).exists()
    return on_bid and DbRoleTable().holds(str(user.pk), official)


def file_of(bid: Bid, file_id: str) -> BidFile | None:
    """A current (not superseded) file of this bid, or None."""
    return _file(bid, file_id)


def _file(bid: Bid, file_id: str) -> BidFile | None:
    """A current (not superseded) file of this bid, or None."""
    if not str(file_id).isdecimal():
        return None
    return BidFile.objects.filter(
        bid_ref=str(bid.bid_id), file_id=int(file_id), superseded=False
    ).first()


def _files(kind: EvidenceKind, found: BidFile | None) -> tuple[EvidenceFile, ...]:
    return () if found is None else (EvidenceFile(kind, str(found.file_id)),)


def _version(bid: Bid) -> BidVersion:
    version = bid.versions.order_by("-seq").first()
    if version is None:
        raise _refuse("the bid has no version")
    return version


def _move(bid: Bid, version: BidVersion, target: BidStatus, by: User, **columns: str) -> None:
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        for name, value in columns.items():
            setattr(version, name, value)
        version.status = target.value
        version.updated_by = by
        version.save()
        bid.status = target.value
        bid.updated_by = by
        bid.save()


def submit(bid: Bid, receipt_file_id: str, *, by: User) -> BidVersion:
    """READY → SUBMITTED with the receipt evidence (5.3). Raises TransitionRefused."""
    roles = DbRoleTable()
    if bid.is_practice:
        raise _refuse(PRACTICE_NEVER)
    if not is_authorized_official(bid, by):
        raise _refuse("only the bid's Authorized Official submits the bid")
    version = _version(bid)
    receipt = _file(bid, receipt_file_id)
    stored = BidStatus(bid.status)  # HOLD and READY are worked out, later states are stored
    current = compute_status(bid) if stored in (BidStatus.HOLD, BidStatus.READY) else stored
    evidence = TransitionEvidence(
        files=_files(EvidenceKind.RECEIPT, receipt),
        release_checklist_passed=current is BidStatus.READY,
    )
    require_transition(Machine.BID, current, BidStatus.SUBMITTED, evidence, roles)
    if receipt is None:  # require_transition refused a missing file; for mypy
        raise _refuse("SUBMITTED needs an uploaded receipt evidence file")
    _move(bid, version, BidStatus.SUBMITTED, by, receipt_attachment_id=str(receipt.file_id))
    return version


def record_outcome(bid: Bid, *, awarded: bool, notice_file_id: str, by: User) -> BidVersion:
    """SUBMITTED → AWARDED or NOT AWARDED with the notice or tabulation (5.3); AWARDED
    opens the award setup (7.12, B49a)."""
    if not BidTeamMember.objects.filter(bid=bid, user=by).exists():
        raise _refuse("only the bid team records the award result")
    version = _version(bid)
    notice = _file(bid, notice_file_id)
    target = BidStatus.AWARDED if awarded else BidStatus.NOT_AWARDED
    evidence = TransitionEvidence(files=_files(EvidenceKind.NOTICE_OR_TABULATION, notice))
    require_transition(Machine.BID, BidStatus(bid.status), target, evidence, DbRoleTable())
    if notice is None:
        raise _refuse(f"{target} needs an uploaded notice or tabulation file")
    with transaction.atomic():
        _move(bid, version, target, by, outcome_attachment_id=str(notice.file_id))
        if awarded:  # 7.12: an AWARDED version gives the bid its award-setup record (B49a)
            from app.estimating.award import open_setup  # noqa: PLC0415 (award imports this)

            open_setup(bid, version, by=by)
    return version


def approval_record(row: BidApproval) -> ApprovalRecord:
    """The B08 value object of a stored bid approval."""
    return ApprovalRecord(
        action=row.action,
        person=str(row.person_id),
        official_name=row.official_name,
        designation=row.designation,
        on=row.on,
        evidence_file=str(row.evidence_id),
    )


def withdraw(bid: Bid, withdrawal_file_id: str, *, by: User) -> BidApproval:
    """HOLD, READY or SUBMITTED → WITHDRAWN (5.3, AT-X2). Raises TransitionRefused."""
    version = _version(bid)
    stored = BidStatus(bid.status)
    current = compute_status(bid) if stored in (BidStatus.HOLD, BidStatus.READY) else stored
    found = _file(bid, withdrawal_file_id)
    row = None
    if is_authorized_official(bid, by) and found is not None:
        row = BidApproval(
            bid=bid,
            version=version,
            action=BidAction.WITHDRAW,
            person=by,
            official_name=by.get_full_name() or by.username,
            designation=Designation.AUTHORIZED_OFFICIAL.value,
            on=timezone.localdate(),
            evidence=found,
            created_by=by,
        )
    evidence = TransitionEvidence(
        files=_files(EvidenceKind.WITHDRAWAL, found),
        withdrawal_approval=None if row is None else approval_record(row),
    )
    require_transition(Machine.BID, current, BidStatus.WITHDRAWN, evidence, DbRoleTable())
    if row is None:  # refused above; for mypy
        raise _refuse("WITHDRAWN needs the Authorized Official's record and a withdrawal file")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row.save()
        _move(bid, version, BidStatus.WITHDRAWN, by)
    return row
