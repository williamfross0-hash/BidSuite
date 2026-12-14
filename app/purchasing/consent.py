"""9.8 check 12: consent to subcontract or advance notification (block B75a; AT-P21).

9.8 check 12: "Consent to subcontract or advance notification obtained where the prime
contract's subcontracts clause requires it for this package (PUR-02 extracts the clause and
its triggers; the consent letter or notice is the evidence)."

- set_requirement(): a person records whether the clause requires consent or advance
  notification for the package (Yes with its kind, or No), with the basis (the clause, as
  PUR-02 extracted it) and optionally its T1 requirement row.
- attach_letter(): the consent letter or notice (a current file of the bid) and its date.
- result(): worked out each read from the newest row: no row = Not verified; not required =
  Not applicable; required and no letter = Fail; required with a letter = Pass.
Rows are never edited (the newest decides), so every change stays on file.

TODO(design): 9.8 does not say who records the requirement or the letter: any bid-team member
(as the other release records), 9.8 check 12 may not be marked Confirmed by hand any more.
TODO(design): PUR-02 extracts the clause as a Flowdown row, but a flowdown row (9.2b) has no
"requires consent" field: the requirement is its own record, citing the T1 row if any.
"""

import re
import uuid
from datetime import date

from django.db import transaction

from app.core.audit import audit_context
from app.estimating.transitions import file_of
from app.purchasing.flowdowns import _open
from app.purchasing.models import ConsentKind, PoPackage, SubConsent

SOURCE = "Release checklist"  # change_log source (6.1)
PREFIX = "CST-"
_NUMBER = re.compile(rf"^{PREFIX}(\d+)$")


class ConsentRefused(ValueError):
    """A requirement or letter was refused; the message says why."""


def newest(bid_id: uuid.UUID, package_id: str) -> SubConsent | None:
    return (
        SubConsent.objects.filter(bid_id=bid_id, package_id=package_id)
        .order_by("-created_at", "-consent_id")
        .first()
    )


def _next_id(bid_id: uuid.UUID) -> str:
    ids = SubConsent.objects.filter(bid_id=bid_id).values_list("consent_id", flat=True)
    numbers = [int(m.group(1)) for i in ids if (m := _NUMBER.match(i))]
    return f"{PREFIX}{max(numbers, default=0) + 1:04d}"


def set_requirement(
    bid_id: uuid.UUID,
    package_id: str,
    *,
    by: str,
    required: bool,
    basis: str,
    kind: ConsentKind | None = None,
    source_req_id: str | None = None,
) -> SubConsent:
    """Record whether the prime's subcontracts clause requires consent or notice (9.8 check 12)."""
    bid, user = _open(bid_id, by)
    if not PoPackage.objects.filter(bid=bid, package_id=package_id).exists():
        raise ConsentRefused(f"{package_id} is not a package of this bid")
    if not basis.strip():
        raise ConsentRefused("give the basis: the subcontracts clause, or why none applies")
    if required and kind is None:
        raise ConsentRefused("say whether the clause asks for consent or advance notification")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return SubConsent.objects.create(
            bid=bid, consent_id=_next_id(bid.bid_id), package_id=package_id,
            required=required, kind=ConsentKind(kind).value if required and kind else "",
            basis=basis.strip(), source_req_id=source_req_id or None, created_by=user,
        )  # fmt: skip


def attach_letter(
    bid_id: uuid.UUID, package_id: str, *, by: str, evidence_file_id: str, obtained_on: date
) -> SubConsent:
    """Attach the consent letter or notice (a current file of the bid) with its date."""
    bid, user = _open(bid_id, by)
    current = newest(bid.bid_id, package_id)
    if current is None or not current.required:
        raise ConsentRefused("the package has no recorded consent or notification requirement")
    evidence = file_of(bid, evidence_file_id)
    if evidence is None:
        raise ConsentRefused("the consent letter or notice must be a current file of this bid")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return SubConsent.objects.create(
            bid=bid, consent_id=_next_id(bid.bid_id), package_id=package_id,
            required=True, kind=current.kind, basis=current.basis,
            source_req_id=current.source_req_id, evidence=evidence, obtained_on=obtained_on,
            created_by=user,
        )  # fmt: skip


def result(bid_id: uuid.UUID, package_id: str) -> tuple[str, list[str]]:
    """Check 12 from the records: (Pass | Fail | Not verified | Not applicable, reasons)."""
    row = newest(bid_id, package_id)
    if row is None:
        return "Not verified", ["the prime's subcontracts clause has not been checked (PUR-02)"]
    if not row.required:
        return "Not applicable", [f"not required: {row.basis}"]
    if row.evidence_id is None:
        return "Fail", [f"{row.kind} required ({row.basis}); no consent letter or notice attached"]
    return "Pass", []
