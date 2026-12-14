"""Prime contract closeout and the retention-clock hooks (block B74a; design 7.12a, 11.6
Retention and purge, AT-A3).

7.12a: when the last deliverable is accepted the Contracts Lead opens a closeout checklist
seeded from the contract's T1 rows that concern completion; each row passes or is marked
Not applicable with a reason; the Contracts Lead records the final payment date with
evidence, which starts the retention clock (11.6), and approves the closeout. AT-A3:
closeout cannot be approved with an open package.

Build choices (B74a, standing approval 2026-12-14), each TODO(design):
- "T1 rows that concern completion": T1 has no such column. The Contracts Lead picks them
  from the bid's Performance rows that are not Inapplicable (candidates()); the 9.9 row
  "Every PO and subcontract package closed" is always added and is checked live against
  Purchasing (CLOSED or WITHDRAWN) at Pass and at approval.
- "When the last deliverable is accepted": no deliverable-acceptance record exists; the
  checklist opens on an AWARDED bid whose award setup (7.12) is accepted.
- A row's decision can be changed until the closeout is approved; nothing changes after.
- The contract's retention period (11.6 DR-05) is the DayCount regulatory_check
  RETENTION_CHECK seeded at opening, Not verified until regulatory.verify(); applies No
  means only the company period counts. FAR 4.703's period itself is Not verified here.
- Retained files (11.6): the versions' submitted snapshot, receipt and outcome attachments
  and the final-payment evidence. Other retained kinds (estimate, basis, approvals, change
  log) are database rows that are never deleted.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from django.apps import apps
from django.db import transaction
from django.utils import timezone

from app.core import retention
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import BidFile, ClockBasis, RetentionRefused, User
from app.estimating import award, regulatory
from app.estimating.models import (
    Bid,
    BidVersion,
    ComplianceReq,
    PrimeCloseout,
    PrimeCloseoutRow,
    RegulatoryCheck,
)
from app.estimating.steps import _may_act
from app.rules.contracts import Marker
from app.rules.status import BidStatus, PoStatus
from app.rules.tracked import Tracked

SOURCE = "Prime closeout (7.12a)"
CONTRACTS = Designation.CONTRACTS_LEAD.value
PACKAGES_ROW = "Every PO and subcontract package closed (9.9)"
RETENTION_CHECK = "FAR 4.703 record retention after final payment (days)"
CLOSED = (PoStatus.CLOSED.value, PoStatus.WITHDRAWN.value)


class CloseoutRefused(Exception):
    """A closeout action the 7.12a rules do not allow."""


def closeout_of(bid: Bid) -> PrimeCloseout | None:
    return PrimeCloseout.objects.filter(bid=bid).first()


def rows(bid: Bid) -> list[PrimeCloseoutRow]:
    return list(PrimeCloseoutRow.objects.filter(bid=bid).order_by("row_no"))


def candidates(bid: Bid) -> list[ComplianceReq]:
    """T1 Performance rows that are not Inapplicable: the rows the checklist may hold."""
    return list(
        ComplianceReq.objects.filter(bid=bid, due_phase="Performance")
        .exclude(applicability="Inapplicable")
        .order_by("req_id")
    )


def open_packages(bid: Bid) -> list[str]:
    """Purchasing packages of the bid not CLOSED or WITHDRAWN (9.9)."""
    package = apps.get_model("purchasing", "PoPackage")
    found = package.objects.filter(bid=bid).exclude(status__in=CLOSED).order_by("package_id")
    return [str(p.package_id) for p in found]


def _lead(bid: Bid, by: User, action: str) -> None:
    if not _may_act(bid, str(by.pk), CONTRACTS):
        raise CloseoutRefused(f"{action} by the bid's Contracts Lead (7.12a)")


def _unapproved(bid: Bid, by: User, action: str) -> PrimeCloseout:
    _lead(bid, by, action)
    closeout = closeout_of(bid)
    if closeout is None:
        raise CloseoutRefused("open the closeout checklist first (7.12a)")
    if closeout.approved_at is not None:
        raise CloseoutRefused("the closeout is approved; nothing changes after approval")
    return closeout


def open_checklist(bid: Bid, *, by: User, req_ids: list[str]) -> PrimeCloseout:
    """Open the checklist with the chosen T1 rows plus the every-package-closed row."""
    _lead(bid, by, "the closeout checklist is opened")
    if bid.status != BidStatus.AWARDED.value or not award.state(bid).accepted:
        raise CloseoutRefused("closeout needs an AWARDED bid with an accepted award setup")
    if closeout_of(bid) is not None:
        raise CloseoutRefused("the closeout checklist is already open")
    allowed = {r.req_id: r for r in candidates(bid)}
    unknown = [r for r in req_ids if r not in allowed]
    if unknown:
        raise CloseoutRefused(f"not a Performance T1 row of this bid: {', '.join(unknown)}")
    picked = [(allowed[r].obligation, r) for r in dict.fromkeys(req_ids)]
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        closeout = PrimeCloseout.objects.create(bid=bid, created_by=by)
        for no, (item, req_id) in enumerate([*picked, (PACKAGES_ROW, "")], start=1):
            PrimeCloseoutRow.objects.create(
                bid=bid, row_no=no, item=item, req_id=req_id, created_by=by
            )
        if not RegulatoryCheck.objects.filter(bid=bid, citation=RETENTION_CHECK).exists():
            regulatory.add_check(bid, "DayCount", RETENTION_CHECK, by=by)
    return closeout


def decide(bid: Bid, row_no: int, *, by: User, result: str, reason: str = "") -> PrimeCloseoutRow:
    """A row passes, or is Not applicable with a reason (7.12a)."""
    _unapproved(bid, by, "closeout rows are decided")
    row = PrimeCloseoutRow.objects.filter(bid=bid, row_no=row_no).first()
    if row is None:
        raise CloseoutRefused(f"no closeout row {row_no}")
    if result not in ("Pass", "Not applicable"):
        raise CloseoutRefused("a row passes or is Not applicable")
    if result == "Not applicable" and not reason.strip():
        raise CloseoutRefused("Not applicable needs a reason")
    if result == "Pass" and row.item == PACKAGES_ROW and open_packages(bid):
        raise CloseoutRefused(f"packages still open: {', '.join(open_packages(bid))}")
    row.result, row.reason = result, reason.strip()
    row.decided_by, row.decided_at, row.updated_by = by, timezone.now(), by
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        row.save()
    return row


def record_final_payment(bid: Bid, *, by: User, paid_on: date, evidence: BidFile) -> PrimeCloseout:
    """Record the final payment date with evidence; this starts the retention clock."""
    closeout = _unapproved(bid, by, "the final payment date is recorded")
    if closeout.final_payment_date is not None:
        raise CloseoutRefused("the final payment date is already recorded")
    closeout.final_payment_date, closeout.final_payment_evidence = paid_on, evidence
    closeout.final_payment_by, closeout.updated_by = by, by
    try:
        with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
            closeout.save()
            retention.start_clock(
                str(bid.bid_id), ClockBasis.FINAL_PAYMENT, paid_on, by=by, evidence=evidence
            )
    except RetentionRefused as refused:
        closeout.refresh_from_db()
        raise CloseoutRefused(str(refused)) from None
    return closeout


def problems(bid: Bid) -> list[str]:
    """What keeps the closeout from approval (empty = none)."""
    closeout = closeout_of(bid)
    if closeout is None:
        return ["the closeout checklist is not open"]
    found = [f"row {r.row_no} open: {r.item}" for r in rows(bid) if r.result == "Open"]
    packages = open_packages(bid)
    if packages:
        found.append(f"packages still open: {', '.join(packages)}")
    if closeout.final_payment_date is None:
        found.append("the final payment date is not recorded")
    return found


def approve(bid: Bid, *, by: User) -> PrimeCloseout:
    """The Contracts Lead approves the closeout; refused while anything is open (AT-A3)."""
    closeout = _unapproved(bid, by, "the closeout is approved")
    found = problems(bid)
    if found:
        raise CloseoutRefused("; ".join(found))
    closeout.approved_by, closeout.approved_at, closeout.updated_by = by, timezone.now(), by
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        closeout.save()
    return closeout


def _bid(bid_ref: str) -> Bid | None:
    try:
        return Bid.objects.filter(bid_id=uuid.UUID(bid_ref)).first()
    except ValueError:
        return None


def contract_period(bid_ref: str) -> Tracked:
    """The contract's retention period in days from RETENTION_CHECK (11.6 DR-05)."""
    bid = _bid(bid_ref)
    check = (
        RegulatoryCheck.objects.filter(bid=bid, citation=RETENTION_CHECK)
        .order_by("-created_at")
        .first()
    )
    if check is None:
        return Tracked.unknown(f"no {RETENTION_CHECK} regulatory check")
    marker, why = regulatory.state(check)
    if marker is not Marker.NONE:
        return Tracked.unknown(f"{RETENTION_CHECK}: {why}")
    if check.applies == "No":
        return Tracked.not_applicable(f"{RETENTION_CHECK} applies No")
    value = check.verified_value.strip()
    if not value.isdecimal() or int(value) < 1:
        return Tracked.unknown(f"{RETENTION_CHECK}: {value!r} is not a whole number of days")
    return Tracked(Decimal(value), Marker.NONE, source_ref=f"regulatory_check {check.check_id}")


def retained_files(bid_ref: str) -> set[int]:
    """File IDs of the bid's retained records (11.6) held as attachments."""
    bid = _bid(bid_ref)
    found: set[str] = set()
    for version in BidVersion.objects.filter(bid=bid):
        found |= {
            version.submitted_snapshot_attachment_id,
            version.receipt_attachment_id,
            version.outcome_attachment_id,
        }
    closeout = closeout_of(bid) if bid is not None else None
    if closeout is not None and closeout.final_payment_evidence_id is not None:
        found.add(str(closeout.final_payment_evidence_id))
    return {int(f) for f in found if f.isdecimal()}


def load() -> None:
    """Register the hooks with app.core.retention (once)."""
    if retained_files not in retention.RETAINED:
        retention.RETAINED.append(retained_files)
    if contract_period not in retention.CONTRACT_PERIOD:
        retention.CONTRACT_PERIOD.append(contract_period)
