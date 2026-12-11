"""Flowdowns: one row per clause per PO or subcontract package (9.2, 9.2a §12, 9.6; B44b).

add_flowdown() adds a clause to a package (FLD-<NNNN>); a clause already on the package is
refused, so each package holds a clause once. The clause enters as Not verified: clause
numbers, versions and thresholds are Not verified until a person checks them (9.4, §0).
Customer quality flowdowns (AS9100-related PO clauses, 9.6) are added the same way, citing
the customer requirement row in T1 (source_req_id) and the PO document (source_doc_id), so
they pass to the company's own suppliers and outside processors beside FAR/DFARS clauses.

set_applies() records the person's decision: Yes or No needs a rationale, and the reviewer
is the person who decided; Not verified clears the decision. set_check() records the
clause's version/date check (a regulatory_check of the same bid). flowdowns() lists the
sheet rows; rows of a WITHDRAWN package are marked history (9.2b change rules).

TODO(design): 9.2a "Covers at least the §2 screens plus equal opportunity and incorporated
agency clauses": no clause list is seeded (clause numbers are Not verified and come from
the contract, PUR-02 B46); coverage is a 9.2a pre-delivery check ("flowdown coverage", B45).
TODO(design): 9.2b fixes no Flowdown ID form: built FLD-<NNNN>, one more than the highest.
TODO(design): 9.2a "trigger" (dollar threshold, commercial item status, work type, CUI/FCI
access, site work) has no value list: free text.
"""

import re
import uuid
from dataclasses import dataclass

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid, ComplianceReq, Document, RegulatoryCheck
from app.purchasing.contracts import FlowdownApplies, RecipientType
from app.purchasing.initialbuild import _bid, _person
from app.purchasing.models import Flowdown, PoPackage
from app.purchasing.vendors import workbook
from app.rules.status import PoStatus

SOURCE = "Flowdowns"  # change_log source (6.1), as vendors.SOURCE
FLOWDOWN_PREFIX = "FLD-"
HISTORY = "History – package withdrawn"
_NUMBER = re.compile(rf"^{FLOWDOWN_PREFIX}(\d+)$")


class FlowdownRefused(Exception):
    """A flowdown change refused: no such package or record, a repeated clause, or a
    decision without its rationale."""


@dataclass(frozen=True)
class FlowdownRow:
    """One Flowdowns sheet row (9.2a order). verified is the version/date checked, or
    "Not verified"; state is blank, or HISTORY for a WITHDRAWN package."""

    flowdown_id: str
    package_id: str
    recipient_type: str
    clause_number: str
    clause_title: str
    verified: str
    source: str
    trigger: str
    applies: str
    rationale: str
    acceptance_evidence: str
    reviewer: str
    state: str


def _open(bid_id: uuid.UUID, by: str) -> tuple[Bid, User]:
    bid = _bid(bid_id)
    user = _person(bid, by)
    workbook(bid)
    return bid, user


def next_flowdown_id(bid: Bid) -> str:
    ids = Flowdown.objects.filter(bid=bid).values_list("flowdown_id", flat=True)
    numbers = [int(m.group(1)) for i in ids if (m := _NUMBER.match(i))]
    return f"{FLOWDOWN_PREFIX}{max(numbers, default=0) + 1:04d}"


def _get(bid: Bid, flowdown_id: str) -> Flowdown:
    row = Flowdown.objects.filter(bid=bid, flowdown_id=flowdown_id).first()
    if row is None:
        raise FlowdownRefused(f"{flowdown_id} is not a flowdown of this bid")
    return row


def add_flowdown(
    bid_id: uuid.UUID,
    package_id: str,
    clause_number: str,
    *,
    by: str,
    recipient_type: RecipientType | None = None,
    clause_title: str = "",
    source_doc_id: str | None = None,
    source_req_id: str | None = None,
    trigger: str = "",
) -> Flowdown:
    """Add one clause to one package, Not verified until a person decides and checks it."""
    bid, user = _open(bid_id, by)
    clause = clause_number.strip()
    if not clause:
        raise FlowdownRefused("a flowdown needs a clause number")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        if not PoPackage.objects.filter(bid=bid, package_id=package_id).exists():
            raise FlowdownRefused(f"{package_id} is not a package of this bid")
        if source_doc_id and not Document.objects.filter(bid=bid, doc_id=source_doc_id):
            raise FlowdownRefused(f"{source_doc_id} is not a document of this bid")
        if source_req_id and not ComplianceReq.objects.filter(bid=bid, req_id=source_req_id):
            raise FlowdownRefused(f"{source_req_id} is not a requirement (T1) of this bid")
        if Flowdown.objects.filter(bid=bid, package_id=package_id, clause_number=clause):
            raise FlowdownRefused(f"clause {clause} is already on package {package_id}")
        row = Flowdown(
            bid=bid,
            flowdown_id=next_flowdown_id(bid),
            package_id=package_id,
            recipient_type=RecipientType(recipient_type).value if recipient_type else None,
            clause_number=clause,
            clause_title=clause_title,
            source_doc_id=source_doc_id or None,
            source_req_id=source_req_id or None,
            trigger=trigger,
            created_by=user,
        )
        row.save(force_insert=True)
        return row


def set_applies(
    bid_id: uuid.UUID,
    flowdown_id: str,
    applies: FlowdownApplies,
    *,
    by: str,
    rationale: str = "",
    acceptance_evidence: str = "",
) -> Flowdown:
    """The person's decision on one clause (9.2: Yes/No/Not verified with rationale and
    reviewer). The reviewer is the person deciding; Not verified clears the reviewer."""
    bid, user = _open(bid_id, by)
    applies = FlowdownApplies(applies)
    if applies is not FlowdownApplies.NOT_VERIFIED and not rationale.strip():
        raise FlowdownRefused(f"Applies {applies.value} needs a rationale")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=rationale):
        row = _get(bid, flowdown_id)
        row.applies = applies.value
        row.rationale = rationale.strip()
        row.reviewer = "" if applies is FlowdownApplies.NOT_VERIFIED else by
        if acceptance_evidence:
            row.acceptance_evidence_attachment_id = acceptance_evidence
        row.updated_by = user
        row.save()
        return row


def set_check(bid_id: uuid.UUID, flowdown_id: str, check_id: uuid.UUID, *, by: str) -> Flowdown:
    """Record the clause's version/date check: a regulatory_check of the same bid (4D.4 D)."""
    bid, user = _open(bid_id, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        row = _get(bid, flowdown_id)
        check = RegulatoryCheck.objects.filter(bid=bid, check_id=check_id).first()
        if check is None:
            raise FlowdownRefused("the regulatory check is not a check of this bid")
        row.regulatory_check = check
        row.updated_by = user
        row.save()
        return row


def _verified(row: Flowdown) -> str:
    check = row.regulatory_check
    if check is None or check.checked_date is None:
        return "Not verified"
    return f"{check.citation} checked {check.checked_date.isoformat()} by {check.checked_by}"


def flowdowns(bid_id: uuid.UUID, package_id: str | None = None) -> list[FlowdownRow]:
    """The Flowdowns sheet rows by package and clause; a WITHDRAWN package's rows are history."""
    rows = Flowdown.objects.filter(bid_id=bid_id).select_related("regulatory_check")
    if package_id is not None:
        rows = rows.filter(package_id=package_id)
    withdrawn = set(
        PoPackage.objects.filter(bid_id=bid_id, status=PoStatus.WITHDRAWN.value).values_list(
            "package_id", flat=True
        )
    )
    return [
        FlowdownRow(
            flowdown_id=r.flowdown_id,
            package_id=r.package_id,
            recipient_type=r.recipient_type or "",
            clause_number=r.clause_number,
            clause_title=r.clause_title,
            verified=_verified(r),
            source=" / ".join(s for s in (r.source_doc_id, r.source_req_id) if s),
            trigger=r.trigger,
            applies=r.applies,
            rationale=r.rationale,
            acceptance_evidence=r.acceptance_evidence_attachment_id,
            reviewer=r.reviewer,
            state=HISTORY if r.package_id in withdrawn else "",
        )
        for r in rows.order_by("package_id", "clause_number")
    ]
