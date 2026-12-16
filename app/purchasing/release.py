"""Gate G-15: a PO or subcontract package reaches READY FOR AUTHORIZED RELEASE only when its
9.8 release checklist passes (B52b).

4D.5 G-15: "READY FOR AUTHORIZED RELEASE for a package while any release check (9.8) fails"
is blocked, and the "Failed checks [are] listed on the package". 5.3: "A PO or subcontract
reaches READY FOR AUTHORIZED RELEASE only when its release checklist (9.8) passes (gate
G-15)."

- set_ready(): seeds the package's checklist, works it out, and asks the 5.3 PO machine for
  HOLD → READY FOR AUTHORIZED RELEASE through rules.status.require_transition with
  release_checklist_passed. A refusal raises ReleaseRefused carrying the failed checks.
- gate(): the failed checks shown on the package (empty when it may move).

- release() (B53a): READY FOR AUTHORIZED RELEASE → RELEASED, only with an uploaded issuance
  evidence file of the bid (5.3) and only while the checklist still passes (G-15 worked out
  again at release). The releaser and the file are kept in po_release (and the 9.2b
  issuance_evidence_attachment_id), so the receipt records (B53b) can refuse the releaser.

TODO(design): 9.8 / 5.3 do not say who moves a package to READY FOR AUTHORIZED RELEASE or
who releases it: any bid-team member (the buyer). 9.8 tiers "PO or subcontract release" are
for the award-record approver (B52a); the release itself needs no further approval here.
TODO(design): 9.8 does not say whether a READY package falls back to HOLD when a check later
fails: not built (the checklist is worked out again at release).
"""

import uuid
from datetime import date

from django.db import transaction

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.estimating.evaluation import PRACTICE_NEVER
from app.estimating.models import Bid
from app.estimating.transitions import file_of
from app.purchasing.flowdowns import _open
from app.purchasing.models import PoPackage, PoRelease
from app.purchasing.releasechecks import ReleaseCheckRefused, failed, seed
from app.rules.status import (
    EvidenceFile,
    EvidenceKind,
    Machine,
    PoStatus,
    TransitionEvidence,
    TransitionRefused,
    require_transition,
)

SOURCE = "Release checklist"  # change_log source (6.1)


class ReleaseRefused(ValueError):
    """G-15 or the 5.3 machine refused the move; checks lists the failed release checks."""

    def __init__(self, message: str, checks: list[str]) -> None:
        super().__init__(message)
        self.checks = checks


def gate(bid_id: uuid.UUID, package_id: str, today: date | None = None) -> list[str]:
    """G-15 on the package: the failed checks, or [] when the checklist passes."""
    return failed(bid_id, package_id, today)


def set_ready(
    bid_id: uuid.UUID, package_id: str, *, by: str, today: date | None = None
) -> PoPackage:
    """HOLD → READY FOR AUTHORIZED RELEASE, only when every check passes or is Not applicable."""
    if Bid.objects.filter(bid_id=bid_id, is_practice=True).exists():  # B82b2 (11.2a, 6.3)
        raise ReleaseRefused(PRACTICE_NEVER, [])
    bid, user = _open(bid_id, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        if PoPackage.objects.filter(bid=bid, package_id=package_id).exists():
            seed(bid, package_id, user)  # kept even when the move is refused
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        package = (
            PoPackage.objects.select_for_update().filter(bid=bid, package_id=package_id).first()
        )
        if package is None:
            raise ReleaseCheckRefused(f"{package_id} is not a package of this bid")
        checks = failed(bid.bid_id, package_id, today)
        evidence = TransitionEvidence(release_checklist_passed=not checks)
        try:
            require_transition(
                Machine.PO, PoStatus(package.status), PoStatus.READY, evidence, DbRoleTable()
            )
        except TransitionRefused as refused:
            raise ReleaseRefused(str(refused), checks) from refused
        package.status = PoStatus.READY.value
        package.updated_by = user
        package.save()
        return package


def release(
    bid_id: uuid.UUID,
    package_id: str,
    *,
    by: str,
    evidence_file_id: str,
    today: date | None = None,
) -> PoPackage:
    """READY FOR AUTHORIZED RELEASE → RELEASED with the issuance evidence file (5.3)."""
    if Bid.objects.filter(bid_id=bid_id, is_practice=True).exists():  # B82b2 (11.2a, 6.3)
        raise ReleaseRefused(PRACTICE_NEVER, [])
    bid, user = _open(bid_id, by)
    evidence = file_of(bid, evidence_file_id)
    if evidence is None:
        raise ReleaseRefused("the issuance evidence must be a current file of this bid", [])
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        package = (
            PoPackage.objects.select_for_update().filter(bid=bid, package_id=package_id).first()
        )
        if package is None:
            raise ReleaseCheckRefused(f"{package_id} is not a package of this bid")
        checks = failed(bid.bid_id, package_id, today)
        if checks:
            raise ReleaseRefused("the release checklist (9.8) no longer passes (gate G-15)", checks)
        proof = TransitionEvidence(
            files=(EvidenceFile(EvidenceKind.ISSUANCE, str(evidence.file_id)),),
            release_checklist_passed=True,
        )
        try:
            require_transition(
                Machine.PO, PoStatus(package.status), PoStatus.RELEASED, proof, DbRoleTable()
            )
        except TransitionRefused as refused:
            raise ReleaseRefused(str(refused), []) from refused
        package.status = PoStatus.RELEASED.value
        package.issuance_evidence_attachment_id = str(evidence.file_id)
        package.updated_by = user
        package.save()
        PoRelease.objects.create(bid=bid, package_id=package_id, evidence=evidence, created_by=user)
        return package
