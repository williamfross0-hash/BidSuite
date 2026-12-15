"""9.10 supplier quality: quarantine, nonconformance reports and their dispositions (B76a;
AT-SQA1). 4A: "The Quality Reviewer designation approves NCR dispositions".

- quarantine(): a receiving line (a Receiving record row, B53b1) marked Quarantined, with a
  reason. A suspect counterfeit part opens two regulatory_check rows (the contract's
  counterfeit-part clauses, the company's AS9100 system), Not verified until a person
  verifies them (4D.4 D).
- held(): a quarantined line stays held until an NCR on that receipt has a disposition.
- move_material(): material issued or returned to the supplier; refused while held, and a
  suspect counterfeit part is never returned while either of its checks is Not verified.
- open_ncr(): NCR-<NNNN>: package, line, Item ID, supplier, description, quantity (Tracked),
  where found, evidence file.
- set_customer_need(): whether the contract requires the customer's or Government's approval
  of Use as is / Repair: its T1 row (Required) or a basis (Not required).
- dispose(): the material review's disposition with the Quality Reviewer's approval (one per
  NCR, never edited). Use as is and Repair are refused while the customer need is not settled,
  and need the customer's approval file when it is Required.

TODO(design): 9.10 names no issue/return record (material_move here), and does not say whether
a disposition limits the move (it does not: dispositioned material may be issued or returned).
TODO(design): 9.10 "where the contract requires it (a T1 row)" has no field: a person settles
it per NCR; unsettled blocks Use as is and Repair (Unknown is never "not required").
TODO(design): 9.10 "never returned to the supplier until decided" for a suspect counterfeit
part: decided = a disposition and both regulatory_check rows no longer Not verified.
TODO(design): 9.10 gives no ID forms (NCR-, MOV-<NNNN>) and no evidence rule for the material
review (a current bid file, as every approval record). Who records an NCR or quarantine is not
named: any bid-team member. Supplier corrective actions and ratings are B76b.
"""

import uuid

from django.db import transaction

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import BidFile
from app.estimating import regulatory
from app.estimating.models import Bid, ComplianceReq, RegulatoryCheck
from app.estimating.transitions import file_of
from app.purchasing.closeout import _next_id
from app.purchasing.flowdowns import _open
from app.purchasing.models import (
    Disposition,
    FoundAt,
    LineReceipt,
    MaterialMove,
    MoveKind,
    Ncr,
    NcrDisposition,
    PoPackage,
    PurchasingItem,
    Quarantine,
    ReceiptKind,
    Vendor,
)
from app.rules.tracked import Tracked

SOURCE = "Supplier quality"  # change_log source (6.1)
REQUIRED, NOT_REQUIRED = "Required", "Not required"
NEEDS_CUSTOMER = frozenset({Disposition.USE_AS_IS, Disposition.REPAIR})
CLAUSE_CITATION = "Contract counterfeit-part clauses (Not verified, 9.10)"
AS9100_CITATION = "Company AS9100 counterfeit-parts procedure (Not verified, 9.10)"


class QualityRefused(ValueError):
    """A quarantine, move, NCR or disposition was refused; the message says why."""


def _file(bid: Bid, file_id: str | None) -> BidFile:
    found = file_of(bid, file_id) if file_id else None
    if found is None:
        raise QualityRefused("the evidence must be a current file of this bid")
    return found


def _receipt(bid: Bid, receipt_id: str) -> LineReceipt:
    row = LineReceipt.objects.filter(bid=bid, receipt_id=receipt_id).first()
    if row is None:
        raise QualityRefused(f"{receipt_id} is not a receiving line of this bid")
    return row


def _ncr(bid: Bid, ncr_id: str) -> Ncr:
    row = Ncr.objects.filter(bid=bid, ncr_id=ncr_id).first()
    if row is None:
        raise QualityRefused(f"{ncr_id} is not an NCR of this bid")
    return row


def quarantine(
    bid_id: uuid.UUID, receipt_id: str, *, by: str, reason: str,
    suspect_counterfeit: bool = False, clause_req_id: str = "",
) -> Quarantine:  # fmt: skip
    """Mark a receiving line Quarantined; a suspect counterfeit part opens its two checks."""
    bid, user = _open(bid_id, by)
    receipt = _receipt(bid, receipt_id)
    if receipt.kind != ReceiptKind.RECEIVING.value:
        raise QualityRefused(f"{receipt_id} is not a receiving line ({receipt.kind})")
    if Quarantine.objects.filter(bid=bid, receipt_id=receipt_id).exists():
        raise QualityRefused(f"{receipt_id} is already quarantined")
    if not reason.strip():
        raise QualityRefused("give the reason for the quarantine")
    req = ComplianceReq.objects.filter(bid=bid, req_id=clause_req_id).first()
    if clause_req_id and req is None:
        raise QualityRefused(f"{clause_req_id} is not a T1 row of this bid")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason.strip()):
        row = Quarantine(
            bid=bid, receipt_id=receipt_id, package_id=receipt.package_id,
            item_id=receipt.item_id, reason=reason.strip(),
            suspect_counterfeit=suspect_counterfeit, created_by=user,
        )  # fmt: skip
        if suspect_counterfeit:
            clause = (req.section_page_clause.strip() if req else "") or CLAUSE_CITATION
            for field, citation, ref in (
                ("clause_check", clause, clause_req_id),
                ("as9100_check", AS9100_CITATION, ""),
            ):
                check = regulatory.add_check(
                    bid, "Clause", citation, by=user, req_id=ref,
                    package_item_id=receipt.item_id, material="Y",
                )  # fmt: skip
                setattr(row, field, check)
        row.save()
        return row


def _dispositioned(bid: Bid, receipt_id: str) -> bool:
    ncrs = Ncr.objects.filter(bid=bid, receipt_id=receipt_id).values_list("ncr_id", flat=True)
    return NcrDisposition.objects.filter(bid=bid, ncr_id__in=list(ncrs)).exists()


def held(bid_id: uuid.UUID, receipt_id: str) -> bool:
    """True while the line is quarantined and no NCR on it has a disposition."""
    bid = Bid.objects.get(pk=bid_id)
    quarantined = Quarantine.objects.filter(bid=bid, receipt_id=receipt_id).exists()
    return quarantined and not _dispositioned(bid, receipt_id)


def _undecided(check: RegulatoryCheck | None) -> bool:
    return check is None or check.applies == "Not verified"


def move_material(
    bid_id: uuid.UUID, receipt_id: str, kind: MoveKind, *, by: str, note: str = ""
) -> MaterialMove:
    """Issue material, or return it to the supplier; never while it is held (9.10)."""
    bid, user = _open(bid_id, by)
    _receipt(bid, receipt_id)
    move = MoveKind(kind)
    if held(bid.bid_id, receipt_id):
        raise QualityRefused(
            f"{receipt_id} is quarantined: it cannot be issued or returned until it is "
            "dispositioned (9.10)"
        )
    hold = Quarantine.objects.filter(bid=bid, receipt_id=receipt_id).first()
    if move is MoveKind.RETURN and hold is not None and hold.suspect_counterfeit:
        checks = RegulatoryCheck.objects.filter(pk__in=[hold.clause_check_id, hold.as9100_check_id])
        if len(checks) < 2 or any(_undecided(c) for c in checks):
            raise QualityRefused(
                "a suspect counterfeit part is never returned to the supplier until its "
                "counterfeit-part checks are decided (9.10)"
            )
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return MaterialMove.objects.create(
            bid=bid, move_id=_next_id(MaterialMove, "move_id", bid, "MOV-"),
            receipt_id=receipt_id, kind=move.value, note=note.strip(), created_by=user,
        )  # fmt: skip


def open_ncr(
    bid_id: uuid.UUID, package_id: str, item_id: str, *, by: str, vendor_id: str,
    description: str, quantity: Tracked, found_at: FoundAt, evidence_file_id: str,
    receipt_id: str = "",
) -> Ncr:  # fmt: skip
    """A nonconformance report on one line of a package (9.10)."""
    bid, user = _open(bid_id, by)
    if not PoPackage.objects.filter(bid=bid, package_id=package_id).exists():
        raise QualityRefused(f"{package_id} is not a package of this bid")
    if not PurchasingItem.objects.filter(bid=bid, item_id=item_id, package_id=package_id).exists():
        raise QualityRefused(f"{item_id} is not a line of {package_id}")
    if not Vendor.objects.filter(bid=bid, vendor_id=vendor_id).exists():
        raise QualityRefused(f"{vendor_id} is not a supplier of this bid")
    if receipt_id and _receipt(bid, receipt_id).item_id != item_id:
        raise QualityRefused(f"{receipt_id} is not a receiving line of {item_id}")
    if not description.strip():
        raise QualityRefused("describe the nonconformance")
    evidence = _file(bid, evidence_file_id)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        row = Ncr(
            bid=bid, ncr_id=_next_id(Ncr, "ncr_id", bid, "NCR-"), package_id=package_id,
            item_id=item_id, receipt_id=receipt_id or None, vendor_id=vendor_id,
            description=description.strip(), found_at=FoundAt(found_at).value,
            evidence=evidence, created_by=user,
        )  # fmt: skip
        setattr(row, "quantity", quantity)  # noqa: B010 (TrackedField: no model-init stub)
        row.save()
        return row


def set_customer_need(
    bid_id: uuid.UUID, ncr_id: str, *, by: str, req_id: str = "", basis: str = ""
) -> Ncr:
    """The contract requires customer/Government approval (its T1 row), or not (a basis)."""
    bid, user = _open(bid_id, by)
    row = _ncr(bid, ncr_id)
    if NcrDisposition.objects.filter(bid=bid, ncr_id=ncr_id).exists():
        raise QualityRefused(f"{ncr_id} is dispositioned")
    if req_id and not ComplianceReq.objects.filter(bid=bid, req_id=req_id).exists():
        raise QualityRefused(f"{req_id} is not a T1 row of this bid")
    if not req_id and not basis.strip():
        raise QualityRefused("name the T1 row that requires the approval, or the basis why not")
    row.customer_approval = REQUIRED if req_id else NOT_REQUIRED
    row.customer_req_id, row.customer_basis = req_id or None, basis.strip()
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        row.updated_by = user
        row.save()
        return row


def dispose(
    bid_id: uuid.UUID, ncr_id: str, disposition: Disposition, *, by: str, reason: str,
    evidence_file_id: str, customer_evidence_file_id: str | None = None,
) -> NcrDisposition:  # fmt: skip
    """The material review's disposition, approved by a Quality Reviewer (9.10, 4A)."""
    bid, user = _open(bid_id, by)
    if not DbRoleTable().holds(str(user.pk), Designation.QUALITY_REVIEWER.value):
        raise QualityRefused("only a Quality Reviewer approves an NCR disposition (4A)")
    row = _ncr(bid, ncr_id)
    if NcrDisposition.objects.filter(bid=bid, ncr_id=ncr_id).exists():
        raise QualityRefused(f"{ncr_id} is already dispositioned")
    decided = Disposition(disposition)
    if not reason.strip():
        raise QualityRefused("give the material review's reason")
    customer = None
    if decided in NEEDS_CUSTOMER:
        if not row.customer_approval:
            raise QualityRefused(
                f"{decided.value}: whether the contract requires the customer's or "
                "Government's approval is not settled"
            )
        if row.customer_approval == REQUIRED:
            if not customer_evidence_file_id:
                raise QualityRefused(
                    f"{decided.value} needs the customer's or Government's approval "
                    f"({row.customer_req_id}) recorded"
                )
            customer = _file(bid, customer_evidence_file_id)
    evidence = _file(bid, evidence_file_id)
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason.strip()):
        return NcrDisposition.objects.create(
            bid=bid, ncr_id=ncr_id, disposition=decided.value, reason=reason.strip(),
            designation=Designation.QUALITY_REVIEWER.value, evidence=evidence,
            customer_evidence=customer, created_by=user,
        )  # fmt: skip
