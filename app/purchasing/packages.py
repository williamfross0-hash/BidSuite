"""PO and subcontract packages: made at Initial Build from the awarded scope, or by a person
(design 9.1, 9.2b po_package, 7.4f F-12, AT-SC7; B92a).

carry_scope(bid, user, rows) runs inside Initial Build for the rows it has just added. It
copies the awarded version's scope assignments (7.4f) into purchasing_item.responsibility
and package_id (9.1: "Initial Build copies the awarded version's scope assignments into
purchasing responsibility and package"; AT-SC7 "sets responsibility Subcontract and the
package for sub-assigned items"). A package named by an assignment that is not yet a
po_package is made in HOLD, titled from the awarded trade package.

  performer Subcontract     -> Subcontractor, package kind Subcontract
  performer Supplier        -> Contractor, package kind PO
  performer Self-perform    -> Contractor, no package
  performer Owner-furnished -> Government/owner-furnished, no package
  any other performer       -> left blank for a person (Unknown)

add_package() and put_in_package() are a person's actions on the Packages page.

TODO(design): 7.4f F-12 "flags any later change for review": a row Initial Build already
mapped is never changed (9.5); a later change of the awarded scope is not compared here.
TODO(design): the mapping of Self-perform, Supplier and Service quote to the 9.2b
responsibility values is not stated; Supplier is bought on a PO, Self-perform buys its
materials item by item (no package), and Service quote, Allowance, Alternate, Excluded and
Unknown are left for a person.
TODO(design): a package whose items carry both Subcontract and Supplier performers takes its
kind from the first item mapped (Subcontract if any sub item is in the same run).
TODO(design): 9.2b gives no package ID format; a person's package ID is typed, and a carried
package keeps the trade package's ID.
"""

import uuid

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import AwardSetup, Bid, ScopeAssignment, TradePackage
from app.purchasing import qualrequirements
from app.purchasing.contracts import PackageKind, Responsibility
from app.purchasing.flowdowns import _open
from app.purchasing.models import PoPackage, PurchasingItem
from app.rules.status import PoStatus

SOURCE = "Packages"
CARRY = {
    "Subcontract": (Responsibility.SUBCONTRACTOR, PackageKind.SUBCONTRACT),
    "Supplier": (Responsibility.CONTRACTOR, PackageKind.PO),
    "Self-perform": (Responsibility.CONTRACTOR, None),
    "Owner-furnished": (Responsibility.OWNER_FURNISHED, None),
}


class PackageRefused(ValueError):
    """The package or the item move was refused; the message says why."""


def _package(bid: Bid, package_id: str, kind: PackageKind, user: User) -> PoPackage:
    found = PoPackage.objects.filter(bid=bid, package_id=package_id).first()
    if found is not None:
        return found
    trade = TradePackage.objects.filter(bid=bid, package_id=package_id).order_by("-version")
    title = trade.values_list("title", flat=True).first() or ""
    made = PoPackage.objects.create(
        bid=bid, package_id=package_id, kind=kind.value, title=title, created_by=user
    )
    qualrequirements.needs_for(made, user)  # B104: 9.7 company setting
    return made


def carry_scope(bid: Bid, user: User, rows: list[PurchasingItem]) -> int:
    """Copy the awarded version's scope assignments onto rows about to be mapped (not yet
    saved); returns how many got a responsibility. With no award setup (an at-risk package,
    9.1) nothing is carried."""
    setup = AwardSetup.objects.filter(bid=bid).first()
    if setup is None or not rows:
        return 0
    assigned = {
        a.item_id: a
        for a in ScopeAssignment.objects.filter(
            bid=bid, version=setup.version, item_id__in=[r.item_id for r in rows]
        )
    }

    def sub_first(row: PurchasingItem) -> bool:
        return getattr(assigned.get(row.item_id), "performer", "") != "Subcontract"

    ordered = sorted(rows, key=sub_first)
    carried = 0
    for row in ordered:
        found = assigned.get(row.item_id)
        if found is None or found.performer not in CARRY:
            continue
        responsibility, kind = CARRY[found.performer]
        if kind is not None:
            if not found.package_id:
                if responsibility is Responsibility.SUBCONTRACTOR:
                    continue  # 9.2b: a Subcontractor item needs its package; left for a person
            else:
                row.package_id = _package(bid, found.package_id, kind, user).package_id
        row.responsibility = responsibility.value
        carried += 1
    return carried


def add_package(
    bid_id: uuid.UUID, package_id: str, kind: str, *, by: str, title: str = "", recipient: str = ""
) -> PoPackage:
    """A person adds a PO or subcontract package (HOLD) to a started Purchasing workbook."""
    bid, user = _open(bid_id, by)
    package_id = package_id.strip()
    if not package_id or "/" in package_id:
        raise PackageRefused("give the package an ID (no slashes)")
    if kind not in {k.value for k in PackageKind}:
        raise PackageRefused("a package is a PO or a Subcontract")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        if PoPackage.objects.filter(bid=bid, package_id=package_id).exists():
            raise PackageRefused(f"{package_id} is already a package of this bid")
        made = PoPackage.objects.create(
            bid=bid, package_id=package_id, kind=kind, title=title.strip(),
            recipient=recipient.strip(), created_by=user,
        )  # fmt: skip
        qualrequirements.needs_for(made, user)  # B104: 9.7 company setting
        return made


def put_in_package(bid_id: uuid.UUID, item_id: str, package_id: str, *, by: str) -> PurchasingItem:
    """A person puts a Purchasing item in a package that is still on hold (5.3: a released
    package's contents are its record)."""
    bid, user = _open(bid_id, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        package = PoPackage.objects.filter(bid=bid, package_id=package_id).first()
        if package is None:
            raise PackageRefused(f"{package_id} is not a package of this bid")
        if package.status != PoStatus.HOLD.value:
            raise PackageRefused("items are added to a package only while it is on hold")
        row = PurchasingItem.objects.select_for_update().filter(bid=bid, item_id=item_id).first()
        if row is None or not row.active:
            raise PackageRefused(f"{item_id} is not an active Purchasing item of this bid")
        if row.package_id and row.package_id != package_id:
            current = PoPackage.objects.get(bid=bid, package_id=row.package_id)
            if current.status != PoStatus.HOLD.value:
                raise PackageRefused(f"{item_id} is in {row.package_id}, which is not on hold")
        row.package_id = package_id
        if package.kind == PackageKind.SUBCONTRACT.value and not row.responsibility:
            row.responsibility = Responsibility.SUBCONTRACTOR.value
        row.updated_by = user
        row.save()
        return row
