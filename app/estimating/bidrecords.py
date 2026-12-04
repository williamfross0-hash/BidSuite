"""Bid records: submission snapshot, independent review and price-cut requests (block
B60a; design 7.4e, 7.4 price_cut_request, C-7; AT-R1, AT-R2, AT-V1).

- freeze_snapshot(): 7.4e "frozen submission snapshot (retain the exact submitted package
  and receipt)". One per version (each prime has its own version chain, C-7). The row is
  immutable: the model refuses a second save and database triggers refuse UPDATE and
  DELETE (migration 0028), so nothing can modify or purge it (AT-R1).
- record_review(): 7.4e review_record. The reviewer records their own review; the
  database refuses a reviewer who prepared an item the review covers (AT-R2).
- record_price_cut() / decide_price_cut(): 7.4 price_cut_request. Any decision but
  Pending needs the bid's Pricing Approver, who creates the bid_approval record in the same
  transaction (AT-V1).

Build choices (B60a plan, standing approval 2026-12-03), each TODO(design):
- 7.4e names no designation for freezing a snapshot: the bid's Authorized Official (who
  submits, B25a). manifest_sha256 is the package file's stored sha256 (B13a); no manifest
  format is given. The version's submitted_snapshot_attachment_id is set to the file ID.
- 7.4e names no designation for a review record: a bid-team member, recording themselves.
- 7.4 / C-7 give no owner for logging a price-cut request (bid team) and no rule that a
  decision needs a basis (optional) or an evidence file (5.4: the record's evidence file).
- 11.6 purge: not built; the purge exemption is the delete trigger.
"""

from __future__ import annotations

from datetime import date, datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating.models import (
    PRICE_CUT_DECISIONS,
    REVIEW_RESULTS,
    Bid,
    BidAction,
    BidApproval,
    BidPrime,
    BidTeamMember,
    BidVersion,
    EstimateLine,
    PriceCutRequest,
    ReviewRecord,
    SubmissionSnapshot,
)
from app.estimating.transitions import file_of, is_authorized_official


class RecordRefused(Exception):
    """A bid record refused; the message says why."""


def _on_team(bid: Bid, user: User) -> bool:
    return BidTeamMember.objects.filter(bid=bid, user=user).exists()


def is_pricing_approver(bid: Bid, user: User) -> bool:
    """The person is the bid's Pricing Approver and the role table says they hold it."""
    approver = Designation.PRICING_APPROVER
    on_bid = BidTeamMember.objects.filter(bid=bid, user=user, designation=approver).exists()
    return on_bid and DbRoleTable().holds(str(user.pk), approver)


def latest(bid: Bid, prime: BidPrime | None = None) -> BidVersion:
    """The bid's latest version, or the latest of one prime's version chain."""
    found = bid.versions.all()
    if prime is not None:
        found = found.filter(bid_prime=prime)
    version = found.order_by("-seq").first()
    if version is None:
        raise RecordRefused("no version for this bid or prime")
    return version


def freeze_snapshot(
    bid: Bid,
    package_file_id: str,
    *,
    by: User,
    receipt_file_id: str = "",
    submitted_at: datetime | None = None,
    prime: BidPrime | None = None,
) -> SubmissionSnapshot:
    """Freeze the submitted package of the latest version (of the prime's chain)."""
    if not is_authorized_official(bid, by):
        raise RecordRefused("only the bid's Authorized Official freezes the submission")
    if prime is not None and prime.bid_id != bid.bid_id:
        raise RecordRefused("that prime is not on this bid")
    package = file_of(bid, package_file_id)
    if package is None:
        raise RecordRefused("the snapshot needs the package file, a current file of this bid")
    receipt = file_of(bid, receipt_file_id) if receipt_file_id else None
    if receipt_file_id and receipt is None:
        raise RecordRefused("the receipt must be a current file of this bid")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        version = latest(bid, prime)
        if SubmissionSnapshot.objects.filter(version=version).exists():
            raise RecordRefused("this version already has its submission snapshot")
        snapshot = SubmissionSnapshot.objects.create(
            bid=bid,
            version=version,
            bid_prime=prime,
            package_zip_attachment_id=str(package.file_id),
            manifest_sha256=package.sha256,
            receipt_attachment_id="" if receipt is None else str(receipt.file_id),
            submitted_at=submitted_at,
            created_by=by,
        )
        version.submitted_snapshot_attachment_id = str(package.file_id)
        version.updated_by = by
        version.save(update_fields=["submitted_snapshot_attachment_id", "updated_by"])
        return snapshot


def record_review(
    bid: Bid,
    *,
    by: User,
    scope_checked: str,
    result: str,
    findings: str = "",
    on: date | None = None,
) -> ReviewRecord:
    """7.4e review record by `by` on the latest version. The database refuses a preparer."""
    if not _on_team(bid, by):
        raise RecordRefused("only a bid-team member records a review")
    if not scope_checked.strip():
        raise RecordRefused("say what the review checked")
    if result not in REVIEW_RESULTS:
        raise RecordRefused(f"result must be one of {', '.join(REVIEW_RESULTS)}")
    prepared = EstimateLine.objects.filter(bid=bid).filter(Q(created_by=by) | Q(updated_by=by))
    if prepared.exists():  # also refused by the database trigger (migration 0028)
        raise RecordRefused("the reviewer prepared an item the review covers (7.4e)")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return ReviewRecord.objects.create(
            bid=bid,
            version=latest(bid),
            reviewer=str(by.pk),
            scope_checked=scope_checked.strip(),
            findings=findings.strip(),
            result=result,
            review_date=on or timezone.localdate(),
            created_by=by,
        )


def record_price_cut(
    prime: BidPrime, request: str, *, by: User, received_at: datetime | None = None
) -> PriceCutRequest:
    """Log a prime's price-cut request, Pending, against that prime's latest version."""
    bid = prime.bid
    if not _on_team(bid, by):
        raise RecordRefused("only the bid team logs a price-cut request")
    if not request.strip():
        raise RecordRefused("describe the request")
    version = bid.versions.filter(bid_prime=prime).order_by("-seq").first()
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return PriceCutRequest.objects.create(
            bid_prime=prime,
            version=version,
            received_at=received_at,
            request=request.strip(),
            created_by=by,
        )


def decide_price_cut(
    row: PriceCutRequest,
    decision: str,
    evidence_file_id: str,
    *,
    by: User,
    basis: str = "",
    scope_change_file_id: str = "",
) -> PriceCutRequest:
    """The bid's Pricing Approver decides; the decision and its approval record are saved
    together (7.4 CHECK: no decision without decision_approval_id)."""
    bid = row.bid_prime.bid
    if decision not in PRICE_CUT_DECISIONS or decision == "Pending":
        raise RecordRefused("choose Accepted, Rejected or Countered")
    if row.decision != "Pending":
        raise RecordRefused("this request is already decided")
    if not is_pricing_approver(bid, by):
        raise RecordRefused("only the bid's Pricing Approver decides a price-cut request")
    evidence = file_of(bid, evidence_file_id)
    if evidence is None:
        raise RecordRefused("the decision needs an evidence file of this bid (5.4)")
    scope_file = file_of(bid, scope_change_file_id) if scope_change_file_id else None
    if scope_change_file_id and scope_file is None:
        raise RecordRefused("the scope change must be a current file of this bid")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        record = BidApproval.objects.create(
            bid=bid,
            version=row.version or latest(bid),
            action=BidAction.PRICE_CUT_DECISION,
            person=by,
            official_name=by.get_full_name() or by.username,
            designation=Designation.PRICING_APPROVER.value,
            on=timezone.localdate(),
            evidence=evidence,
            created_by=by,
        )
        row.decision = decision
        row.basis = basis.strip()
        row.decision_approval = record
        if scope_file is not None:
            row.scope_change_attachment_id = str(scope_file.file_id)
        row.updated_by = by
        row.save()
        return row
