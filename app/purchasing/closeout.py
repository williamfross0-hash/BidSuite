"""9.9 after-release records and package closeout (B53b1).

9.9: BidSuite records, after a package is released, "receiving and inspection evidence per
line, extending the 9.6 acceptance-evidence rule to all work; on prevailing-wage work,
receipt of each subcontractor's weekly certified payroll (record, file, owner, status); lien
waivers and releases, where the contract or state law calls for them". "A package closes
only when every line is closed, the final waiver or release is on file where required, and
the final certified payroll has been received where required." 9.8: "the person who
releases a package cannot record receipt for it."

- record_receipt(): a Receiving, Inspection or Acceptance evidence row (RCV-<NNNN>) for one
  line of a RELEASED package, with a current bid file. The releaser (po_release.created_by,
  B53a) is refused. Acceptance evidence closes the line (9.6 "attached before a line is
  marked CLOSED").
- set_need(): whether the package needs a final lien waiver or release, and a final
  certified payroll, Yes or No with its basis (clause, statute or reason).
- add_payroll() / receive_payroll(): a weekly certified payroll (CPR-<NNNN>), Expected or
  Received (with its file), its owner and whether it is the final one.
- add_waiver(): a lien waiver or release on file (LWR-<NNNN>), final or not.
- lines(), problems(), close_package(): RELEASED → CLOSED through the 5.3 machine only when
  problems() is empty. B53b2: problems() also lists each change order not yet re-released,
  and releasers() also holds each change order's re-releaser (9.8 separation). B76b: closing
  calculates each supplier's rating (supplierquality.rate_package, 9.10). B76c: a required
  final certified payroll must also be reviewed (payrollreview.reviewed, AT-E27).

TODO(design): 9.9 "where required" has no field: a person settles each need per package
with a basis; an unsettled need blocks closeout (Unknown is never "not required").
B59b wage decisions are not read to decide prevailing-wage work (a decision on the bid does
not say which packages carry covered labour).
TODO(design): 9.8 separation is applied to line receipts only (payrolls and waivers are
received from the supplier, not "receipt" of the work). po_package has no buyer: any
bid-team member records and closes. Who closes a package is not named.
TODO(design): 9.9 / 9.6 give no line status column for CLOSED: purchasing_item.purchase_status
is left as it is (its HOLD → CLOSED is not a 5.3 move); a line is closed by its Acceptance
evidence row. A package with no lines has every line closed (literal reading).
TODO(design): 9.9 gives no ID forms (RCV-, CPR-, LWR-<NNNN>) and no payroll status list
(Expected, Received; the AT-E27 review is payrollreview.py, B76c).
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date

from django.db import models, transaction

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.models import BidFile, User
from app.estimating.models import Bid
from app.estimating.transitions import file_of
from app.purchasing.contracts import PurchasingStartRefused
from app.purchasing.flowdowns import _open
from app.purchasing.initialbuild import _person
from app.purchasing.models import (
    CertifiedPayroll,
    ChangeOrder,
    ChangeOrderRelease,
    CloseoutNeed,
    LienWaiver,
    LineReceipt,
    NeedKind,
    PayrollStatus,
    PoPackage,
    PoRelease,
    PurchasingItem,
    ReceiptKind,
    WaiverKind,
)
from app.rules.status import (
    Machine,
    PoStatus,
    TransitionEvidence,
    TransitionRefused,
    require_transition,
)

SOURCE = "Package closeout"  # change_log source (6.1)


class CloseoutRefused(ValueError):
    """A record or the closeout refused; reasons lists what still blocks closeout."""

    def __init__(self, message: str, reasons: list[str] | None = None) -> None:
        super().__init__(message)
        self.reasons = reasons or []


@dataclass(frozen=True)
class LineState:
    """One line of the package: its receipts (in order) and whether it is closed."""

    item_id: str
    receipts: tuple[str, ...]
    closed: bool


def _next_id(model: type[models.Model], field: str, bid: Bid, prefix: str) -> str:
    pattern = re.compile(rf"{prefix}(\d+)\Z")
    ids = model.objects.filter(bid=bid).values_list(field, flat=True)  # type: ignore[attr-defined]
    numbers = [int(m.group(1)) for i in ids if (m := pattern.match(i))]
    return f"{prefix}{max(numbers, default=0) + 1:04d}"


def _package(bid: Bid, package_id: str, *, released: bool = True) -> PoPackage:
    package = PoPackage.objects.filter(bid=bid, package_id=package_id).first()
    if package is None:
        raise CloseoutRefused(f"{package_id} is not a package of this bid")
    if released and package.status != PoStatus.RELEASED.value:
        raise CloseoutRefused(f"{package_id} is {package.status}; records are kept while RELEASED")
    return package


def _file(bid: Bid, file_id: str | None) -> BidFile:
    found = file_of(bid, file_id) if file_id else None
    if found is None:
        raise CloseoutRefused("the evidence must be a current file of this bid")
    return found


def releasers(bid: Bid, package_id: str) -> set[int]:
    """The people who released the package (B53a po_release) or re-released one of its
    change orders (B53b2 change_order_release)."""
    rows = PoRelease.objects.filter(bid=bid, package_id=package_id)
    orders = ChangeOrder.objects.filter(bid=bid, package_id=package_id)
    again = ChangeOrderRelease.objects.filter(
        bid=bid, change_order_id__in=list(orders.values_list("change_order_id", flat=True))
    )
    return {r.created_by_id for r in rows} | {r.created_by_id for r in again}


def record_receipt(
    bid_id: uuid.UUID,
    package_id: str,
    item_id: str,
    kind: ReceiptKind,
    *,
    by: str,
    evidence_file_id: str,
    note: str = "",
) -> LineReceipt:
    """Receiving, inspection or acceptance evidence for one line; never by the releaser."""
    bid, user = _open(bid_id, by)
    _package(bid, package_id)
    if user.pk in releasers(bid, package_id):
        raise CloseoutRefused(
            "the person who released a package cannot record receipt for it (9.8)"
        )
    if not PurchasingItem.objects.filter(bid=bid, item_id=item_id, package_id=package_id).exists():
        raise CloseoutRefused(f"{item_id} is not a line of {package_id}")
    evidence = _file(bid, evidence_file_id)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return LineReceipt.objects.create(
            bid=bid,
            receipt_id=_next_id(LineReceipt, "receipt_id", bid, "RCV-"),
            package_id=package_id,
            item_id=item_id,
            kind=ReceiptKind(kind).value,
            evidence=evidence,
            note=note.strip(),
            created_by=user,
        )


def set_need(
    bid_id: uuid.UUID, package_id: str, need: NeedKind, *, by: str, required: bool, basis: str
) -> CloseoutNeed:
    """Settle whether closeout needs a final waiver/release or a final payroll, with basis."""
    bid, user = _open(bid_id, by)
    package = _package(bid, package_id, released=False)
    if package.status in (PoStatus.CLOSED.value, PoStatus.WITHDRAWN.value):
        raise CloseoutRefused(f"{package_id} is {package.status}")
    if not basis.strip():
        raise CloseoutRefused("a closeout need is settled with its basis (clause, law or reason)")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        row = CloseoutNeed.objects.filter(bid=bid, package_id=package_id, need=need.value).first()
        if row is None:
            row = CloseoutNeed(bid=bid, package_id=package_id, need=need.value, created_by=user)
        row.required, row.basis, row.updated_by = required, basis.strip(), user
        row.save()
        return row


def add_payroll(
    bid_id: uuid.UUID,
    package_id: str,
    week_ending: date,
    *,
    by: str,
    owner: str,
    final: bool = False,
    file_id: str | None = None,
) -> CertifiedPayroll:
    """A weekly certified payroll record: Received with its file, else Expected."""
    bid, user = _open(bid_id, by)
    _package(bid, package_id)
    keeper = _owner(bid, owner)
    if CertifiedPayroll.objects.filter(
        bid=bid, package_id=package_id, week_ending=week_ending
    ).exists():
        raise CloseoutRefused(f"{package_id} already has a payroll for week ending {week_ending}")
    payroll_file = _file(bid, file_id) if file_id else None
    status = PayrollStatus.RECEIVED if payroll_file else PayrollStatus.EXPECTED
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return CertifiedPayroll.objects.create(
            bid=bid,
            payroll_id=_next_id(CertifiedPayroll, "payroll_id", bid, "CPR-"),
            package_id=package_id,
            week_ending=week_ending,
            final=final,
            owner=keeper,
            status=status.value,
            file=payroll_file,
            created_by=user,
        )


def receive_payroll(
    bid_id: uuid.UUID, payroll_id: str, *, by: str, file_id: str
) -> CertifiedPayroll:
    """An Expected payroll becomes Received with its file (change-logged)."""
    bid, user = _open(bid_id, by)
    row = CertifiedPayroll.objects.filter(bid=bid, payroll_id=payroll_id).first()
    if row is None:
        raise CloseoutRefused(f"{payroll_id} is not a payroll of this bid")
    _package(bid, row.package_id)
    if row.status == PayrollStatus.RECEIVED.value:
        raise CloseoutRefused(f"{payroll_id} is already received")
    row.file = _file(bid, file_id)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        row.status, row.updated_by = PayrollStatus.RECEIVED.value, user
        row.save()
        return row


def add_waiver(
    bid_id: uuid.UUID,
    package_id: str,
    kind: WaiverKind,
    *,
    by: str,
    evidence_file_id: str,
    final: bool = False,
) -> LienWaiver:
    """A lien waiver or release on file for the package."""
    bid, user = _open(bid_id, by)
    _package(bid, package_id)
    evidence = _file(bid, evidence_file_id)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return LienWaiver.objects.create(
            bid=bid,
            waiver_id=_next_id(LienWaiver, "waiver_id", bid, "LWR-"),
            package_id=package_id,
            kind=WaiverKind(kind).value,
            final=final,
            evidence=evidence,
            created_by=user,
        )


def _owner(bid: Bid, owner: str) -> User:
    try:
        return _person(bid, owner)
    except PurchasingStartRefused as refused:
        raise CloseoutRefused("the payroll owner must be on the bid team") from refused


def lines(bid_id: uuid.UUID, package_id: str) -> list[LineState]:
    """Each line of the package with its receipts; closed once it has acceptance evidence."""
    items = PurchasingItem.objects.filter(bid_id=bid_id, package_id=package_id).order_by("item_id")
    rows = LineReceipt.objects.filter(bid_id=bid_id, package_id=package_id).order_by("receipt_id")
    out = []
    for item in items:
        mine = [r for r in rows if r.item_id == item.item_id]
        closed = any(r.kind == ReceiptKind.ACCEPTANCE.value for r in mine)
        out.append(LineState(item.item_id, tuple(r.receipt_id for r in mine), closed))
    return out


def problems(bid_id: uuid.UUID, package_id: str) -> list[str]:
    """What still keeps the package from closing (9.9); [] when it may close."""
    reasons = [f"line {line.item_id} is not closed (no acceptance evidence)"
               for line in lines(bid_id, package_id) if not line.closed]  # fmt: skip
    needs = {n.need: n for n in CloseoutNeed.objects.filter(bid_id=bid_id, package_id=package_id)}
    waivers = LienWaiver.objects.filter(bid_id=bid_id, package_id=package_id, final=True)
    payrolls = CertifiedPayroll.objects.filter(
        bid_id=bid_id, package_id=package_id, final=True, status=PayrollStatus.RECEIVED.value
    )
    met = {NeedKind.WAIVER: waivers.exists(), NeedKind.PAYROLL: payrolls.exists()}
    from app.purchasing.payrollreview import reviewed  # B76c; imports closeout

    for kind in NeedKind:
        row = needs.get(kind.value)
        if row is None:
            reasons.append(f"{kind.value}: whether it is required is not settled")
        elif row.required and not met[kind]:
            reasons.append(f"{kind.value}: required ({row.basis}) and not on file")
        elif row.required and kind is NeedKind.PAYROLL:  # 9.9 / AT-E27: received and reviewed
            final = list(payrolls.order_by("payroll_id").values_list("payroll_id", flat=True))
            if not any(reviewed(bid_id, p) for p in final):
                reasons.append(f"{kind.value}: {', '.join(final)} received but not reviewed")
    done = ChangeOrderRelease.objects.filter(bid_id=bid_id).values_list("change_order_id")
    orders = ChangeOrder.objects.filter(bid_id=bid_id, package_id=package_id)
    reasons += [f"change order {o.change_order_id} (revision {o.revision}) is not re-released"
                for o in orders.exclude(change_order_id__in=done).order_by("revision")]  # fmt: skip
    return reasons


def close_package(bid_id: uuid.UUID, package_id: str, *, by: str) -> PoPackage:
    """RELEASED → CLOSED through the 5.3 machine, only when problems() is empty."""
    bid, user = _open(bid_id, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        package = (
            PoPackage.objects.select_for_update().filter(bid=bid, package_id=package_id).first()
        )
        if package is None:
            raise CloseoutRefused(f"{package_id} is not a package of this bid")
        reasons = problems(bid.bid_id, package_id)
        if reasons:
            raise CloseoutRefused(f"{package_id} cannot close yet (9.9)", reasons)
        try:
            require_transition(
                Machine.PO,
                PoStatus(package.status),
                PoStatus.CLOSED,
                TransitionEvidence(),
                DbRoleTable(),
            )
        except TransitionRefused as refused:
            raise CloseoutRefused(str(refused)) from refused
        package.status, package.updated_by = PoStatus.CLOSED.value, user
        package.save()
        from app.purchasing.supplierquality import rate_package  # B76b; imports closeout

        rate_package(bid, package_id, user)  # 9.10: the supplier rating at close
        return package
