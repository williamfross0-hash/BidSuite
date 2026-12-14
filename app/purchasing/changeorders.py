"""9.9 PO and subcontract change orders and retainage (B53b2).

9.9: BidSuite records "PO and subcontract change orders, as Changes with a new package
revision, re-released through the 9.8 checklist" and "retainage held and released per
subcontract, as Tracked values".

- add_change_order(): a new revision of a RELEASED package (CO-<NNNN>, revision 1, 2, …)
  with its change-order file, reason and value change (Tracked; Unknown stays Unknown).
  The 5.3 PO machine has no RELEASED → HOLD arrow, so the package stays RELEASED; the
  revision waits to be re-released and, until then, keeps the package from closing
  (closeout.problems).
  7.13: it names the contract_change it comes from (contract_change_no) or states it is
  company-initiated; a revision caused by a change is re-released only once the change is
  Executed or the Authorized Official approved it at risk (changeimpact, B74b).
- rerelease(): the revision is re-released only while the 9.8 checklist passes again
  (gate G-15, releasechecks.failed, worked out at this moment) and with an issuance
  evidence file of the bid. The re-releaser is kept in change_order_release, so the 9.8
  separation (closeout.record_receipt) refuses them as it refuses the releaser.
- add_retainage() / retainage(): Held or Released amounts per Subcontract package (a PO
  package is refused). Balance = total() of held less total() of released; an Unknown
  amount makes the balance Unknown, never zero. A release is refused when it would exceed
  what is held while both totals are known.

Every row is written under audit_context, so the change log (6.1) carries it and the
Changes sheet (changes.changes) shows it. Rows are never edited or deleted.

TODO(design): 9.9 / 9.8 do not say whether a new revision resets the person's marks on the
9.8 checklist (checks 1, 8-10, 12-15): they stay (as B52b); the computed checks are worked
out again at re-release. Check 11 (approver within authority) reads the package value from
the selected quote; whether a change order's value change counts toward the tier is not
said (not added).
TODO(design): 9.9 gives no change-order ID form, status list or approval for a change order
(CO-<NNNN>; any bid-team member records and re-releases, as release() in B53a); no form
for retainage IDs (RET-<NNNN>) or whether retainage may be recorded after closeout (allowed
on a RELEASED or CLOSED subcontract, since retainage is commonly released at the end).
"""

import uuid
from dataclasses import dataclass
from datetime import date

from django.db import transaction

from app.core.audit import audit_context
from app.estimating.models import Bid, ContractChange
from app.purchasing import changeimpact
from app.purchasing.closeout import _file, _next_id, _package
from app.purchasing.contracts import PackageKind
from app.purchasing.flowdowns import _open
from app.purchasing.models import (
    ChangeOrder,
    ChangeOrderRelease,
    ChangeOrderSource,
    PoPackage,
    Retainage,
    RetainageKind,
)
from app.purchasing.releasechecks import failed
from app.rules.status import PoStatus
from app.rules.tracked import Total, Tracked, total

SOURCE = "Change order"  # change_log source (6.1)
RETAINAGE_SOURCE = "Retainage"


class ChangeOrderRefused(ValueError):
    """A change order, re-release or retainage entry was refused; checks lists failed
    9.8 checks (G-15) when that was the reason."""

    def __init__(self, message: str, checks: list[str] | None = None) -> None:
        super().__init__(message)
        self.checks = checks or []


@dataclass(frozen=True)
class RetainageState:
    """Retainage of one subcontract package (9.9)."""

    held: Total
    released: Total
    balance: Tracked


def _tracked(row: ChangeOrder | Retainage, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def add_change_order(
    bid_id: uuid.UUID,
    package_id: str,
    *,
    by: str,
    document_file_id: str,
    reason: str,
    value_change: Tracked,
    contract_change_no: str = "",
    company_initiated: bool = False,
) -> ChangeOrder:
    """A new revision of a RELEASED package; it waits to be re-released (9.9). It names the
    contract change it comes from, or states it is company-initiated (7.13), not both."""
    bid, user = _open(bid_id, by)
    if bool(contract_change_no) == company_initiated:
        raise ChangeOrderRefused(
            "a change order names the contract change it comes from, or states that it is "
            "company-initiated (7.13)"
        )
    change = None
    if contract_change_no:
        change = ContractChange.objects.filter(bid=bid, change_no=contract_change_no).first()
        if change is None:
            raise ChangeOrderRefused(f"{contract_change_no} is not a contract change of this bid")
    if not reason.strip():
        raise ChangeOrderRefused("a change order needs its reason")
    try:
        _package(bid, package_id)
        document = _file(bid, document_file_id)
    except ValueError as refused:
        raise ChangeOrderRefused(str(refused)) from refused
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        PoPackage.objects.select_for_update().filter(bid=bid, package_id=package_id).get()
        last = ChangeOrder.objects.filter(bid=bid, package_id=package_id).order_by("-revision")
        revision = (last[0].revision if last else 0) + 1
        row = ChangeOrder(
            bid=bid,
            change_order_id=_next_id(ChangeOrder, "change_order_id", bid, "CO-"),
            package_id=package_id,
            revision=revision,
            reason=reason.strip(),
            document=document,
            created_by=user,
        )
        setattr(row, "value_change", value_change)  # noqa: B010
        row.save()
        ChangeOrderSource.objects.create(
            bid=bid,
            change_order_id=row.change_order_id,
            contract_change=change,
            company_initiated=company_initiated,
            created_by=user,
        )
        return row


def rerelease(
    bid_id: uuid.UUID,
    change_order_id: str,
    *,
    by: str,
    evidence_file_id: str,
    today: date | None = None,
) -> ChangeOrderRelease:
    """Re-release a change order's revision: G-15 must pass again, with issuance evidence."""
    bid, user = _open(bid_id, by)
    order = ChangeOrder.objects.filter(bid=bid, change_order_id=change_order_id).first()
    if order is None:
        raise ChangeOrderRefused(f"{change_order_id} is not a change order of this bid")
    if ChangeOrderRelease.objects.filter(bid=bid, change_order_id=change_order_id).exists():
        raise ChangeOrderRefused(f"{change_order_id} is already re-released")
    try:
        _package(bid, order.package_id)
        evidence = _file(bid, evidence_file_id)
    except ValueError as refused:
        raise ChangeOrderRefused(str(refused)) from refused
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        package = PoPackage.objects.select_for_update().get(bid=bid, package_id=order.package_id)
        if package.status != PoStatus.RELEASED.value:  # moved since the check above
            raise ChangeOrderRefused(f"{package.package_id} is {package.status}")
        caused = changeimpact.blockers(order)  # 7.13: the change is Executed or at risk
        if caused:
            raise ChangeOrderRefused(caused[0], caused)
        checks = failed(bid.bid_id, order.package_id, today)
        if checks:
            raise ChangeOrderRefused(
                "the release checklist (9.8) does not pass for this revision (gate G-15)", checks
            )
        return ChangeOrderRelease.objects.create(
            bid=bid, change_order_id=change_order_id, evidence=evidence, created_by=user
        )


def open_change_orders(bid_id: uuid.UUID, package_id: str) -> list[ChangeOrder]:
    """Change orders of the package not yet re-released, oldest revision first."""
    done = ChangeOrderRelease.objects.filter(bid_id=bid_id).values_list(
        "change_order_id", flat=True
    )
    rows = ChangeOrder.objects.filter(bid_id=bid_id, package_id=package_id)
    return list(rows.exclude(change_order_id__in=list(done)).order_by("revision"))


def _subcontract(bid: Bid, package_id: str) -> PoPackage:
    package = PoPackage.objects.filter(bid=bid, package_id=package_id).first()
    if package is None:
        raise ChangeOrderRefused(f"{package_id} is not a package of this bid")
    if package.kind != PackageKind.SUBCONTRACT.value:
        raise ChangeOrderRefused("retainage is kept per subcontract; this package is a PO")
    if package.status not in (PoStatus.RELEASED.value, PoStatus.CLOSED.value):
        raise ChangeOrderRefused(f"{package_id} is {package.status}; it is not released")
    return package


def retainage(bid_id: uuid.UUID, package_id: str) -> RetainageState:
    """Held, released and balance of one package; Unknown never becomes zero."""
    rows = list(Retainage.objects.filter(bid_id=bid_id, package_id=package_id))
    held = total(_tracked(r, "amount") for r in rows if r.kind == RetainageKind.HELD.value)
    released = total(_tracked(r, "amount") for r in rows if r.kind == RetainageKind.RELEASED.value)
    return RetainageState(held, released, held.as_tracked() - released.as_tracked())


def add_retainage(
    bid_id: uuid.UUID,
    package_id: str,
    kind: RetainageKind,
    amount: Tracked,
    *,
    by: str,
    note: str = "",
) -> Retainage:
    """Record retainage held or released on a subcontract (9.9)."""
    bid, user = _open(bid_id, by)
    package = _subcontract(bid, package_id)
    if amount.value is not None and amount.value < 0:
        raise ChangeOrderRefused("a retainage amount cannot be negative")
    with transaction.atomic(), audit_context(person=by, source=RETAINAGE_SOURCE):
        PoPackage.objects.select_for_update().get(bid=bid, package_id=package.package_id)
        if RetainageKind(kind) is RetainageKind.RELEASED:
            now = retainage(bid.bid_id, package_id)
            after = total([now.released.as_tracked(), amount])
            known = now.held.complete and after.complete
            if known and after.known_subtotal > now.held.known_subtotal:
                raise ChangeOrderRefused(
                    f"released retainage ({after.known_subtotal}) would exceed held "
                    f"({now.held.known_subtotal})"
                )
        row = Retainage(
            bid=bid,
            retainage_id=_next_id(Retainage, "retainage_id", bid, "RET-"),
            package_id=package_id,
            kind=RetainageKind(kind).value,
            note=note.strip(),
            created_by=user,
        )
        setattr(row, "amount", amount)  # noqa: B010
        row.save()
        return row
