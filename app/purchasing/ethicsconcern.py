"""5.6 Ethics concern route for Purchasing (block B75a; AT-P25).

5.6: "Any User may raise a purchasing Exception of category Ethics concern (possible kickback
or gratuity, conflict of interest, or improperly received information) on a vendor, quote or
package. The record is visible only to the person who raised it, the Ethics Reviewer and the
audit log; a package it names cannot reach READY FOR AUTHORIZED RELEASE while it is open. The
Ethics Reviewer records the decision with a reason. Whether anything must be reported outside
the company is decided under company policy and the contract's clauses, never by the program."

- raise_concern(): any active User account; the target must exist on the bid.
- visible(): the raiser's own concerns, or all of the bid's for the Ethics Reviewer; nobody
  else sees any (the audit log reads change_log, which is separate).
- decide(): the Ethics Reviewer closes a concern with a reason; the row stays.
- blocking(): the open concerns that name a package (the package itself; a quote's item's
  package; every package where a vendor holds a Current quote). Gate G-15 lists them.
Nothing here reports outside the company.

TODO(design): 5.6 says "a purchasing Exception of category Ethics concern", but the Exceptions
sheet (9.2b) is visible to every buyer and the frozen contracts' SourcingCategory has no such
value: concerns are their own table (ECN-<NNNN>), kept apart so the visibility rule holds.
TODO(design): 5.6 does not say how a vendor concern names its packages: every package where the
vendor holds a Current quote is blocked.
"""

import re
import uuid

from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating.models import Bid
from app.purchasing.models import (
    ConcernKind,
    ConcernStatus,
    ConcernTarget,
    EthicsConcern,
    PoPackage,
    PurchasingItem,
    Quote,
    Vendor,
)

SOURCE = "Ethics concern"  # change_log source (6.1)
PREFIX = "ECN-"
_NUMBER = re.compile(rf"^{PREFIX}(\d+)$")


class ConcernRefused(ValueError):
    """Raising or deciding a concern was refused; the message says why."""


def _user(by: str) -> User:
    user = User.objects.filter(pk=int(by), is_active=True).first() if by.isdecimal() else None
    if user is None:
        raise ConcernRefused("only a signed-in User may raise or decide a concern")
    return user


def is_reviewer(user: User) -> bool:
    return DbRoleTable().holds(str(user.pk), Designation.ETHICS_REVIEWER)


def _bid(bid_id: uuid.UUID) -> Bid:
    bid = Bid.objects.filter(pk=bid_id).first()
    if bid is None:
        raise ConcernRefused(f"no bid {bid_id}")
    return bid


def _exists(bid: Bid, target: ConcernTarget, target_id: str) -> bool:
    if target is ConcernTarget.VENDOR:
        return Vendor.objects.filter(bid=bid, vendor_id=target_id).exists()
    if target is ConcernTarget.QUOTE:
        return Quote.objects.filter(bid=bid, quote_id=target_id).exists()
    return PoPackage.objects.filter(bid=bid, package_id=target_id).exists()


def raise_concern(
    bid_id: uuid.UUID,
    *,
    by: str,
    kind: ConcernKind,
    target: ConcernTarget,
    target_id: str,
    description: str,
) -> EthicsConcern:
    """Any User raises an Ethics concern on a vendor, quote or package of the bid."""
    user = _user(by)
    bid = _bid(bid_id)
    kind, target = ConcernKind(kind), ConcernTarget(target)
    if not description.strip():
        raise ConcernRefused("describe the concern")
    if not _exists(bid, target, target_id):
        raise ConcernRefused(f"{target_id} is not a {target.value.lower()} of this bid")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        ids = EthicsConcern.objects.filter(bid=bid).values_list("concern_id", flat=True)
        numbers = [int(m.group(1)) for i in ids if (m := _NUMBER.match(i))]
        return EthicsConcern.objects.create(
            bid=bid, concern_id=f"{PREFIX}{max(numbers, default=0) + 1:04d}", kind=kind.value,
            target_kind=target.value, target_id=target_id, description=description.strip(),
            created_by=user,
        )  # fmt: skip


def visible(bid_id: uuid.UUID, by: str) -> list[EthicsConcern]:
    """The concerns this person may see: their own, or all of them for the Ethics Reviewer."""
    user = _user(by)
    rows = EthicsConcern.objects.filter(bid_id=bid_id).order_by("concern_id")
    return list(rows if is_reviewer(user) else rows.filter(created_by=user))


def decide(bid_id: uuid.UUID, concern_id: str, *, by: str, decision: str) -> EthicsConcern:
    """The Ethics Reviewer records the decision, with a reason, and so closes the concern."""
    user = _user(by)
    if not is_reviewer(user):
        raise ConcernRefused("only the Ethics Reviewer records the decision")
    if not decision.strip():
        raise ConcernRefused("the decision needs a reason")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=decision.strip()):
        row = EthicsConcern.objects.select_for_update().filter(
            bid_id=bid_id, concern_id=concern_id
        ).first()  # fmt: skip
        if row is None:
            raise ConcernRefused(f"{concern_id} is not a concern of this bid")
        if row.status != ConcernStatus.OPEN.value:
            raise ConcernRefused(f"{concern_id} is already decided")
        row.status, row.decision = ConcernStatus.DECIDED.value, decision.strip()
        row.decided_by, row.decided_at, row.updated_by = user, timezone.now(), user
        row.save()
        return row


def packages_named(row: EthicsConcern) -> set[str]:
    """The packages an Ethics concern names (see the module note)."""
    if row.target_kind == ConcernTarget.PACKAGE.value:
        return {row.target_id}
    if row.target_kind == ConcernTarget.QUOTE.value:
        quotes = Quote.objects.filter(bid_id=row.bid_id, quote_id=row.target_id)
    else:
        quotes = Quote.objects.filter(bid_id=row.bid_id, vendor_id=row.target_id, is_current=True)
    items = quotes.values_list("item_id", flat=True)
    found = PurchasingItem.objects.filter(bid_id=row.bid_id, item_id__in=list(items))
    return {p for p in found.values_list("package_id", flat=True) if p}


def blocking(bid_id: uuid.UUID, package_id: str) -> list[str]:
    """Gate G-15 lines for the Open concerns naming the package. The line carries no ID, kind or
    raiser: the record is visible only to the raiser and the Ethics Reviewer (5.6)."""
    out = []
    open_rows = EthicsConcern.objects.filter(bid_id=bid_id, status=ConcernStatus.OPEN.value)
    for row in open_rows.order_by("concern_id"):
        if package_id in packages_named(row):
            out.append("an Ethics concern naming the package is open; the Ethics Reviewer decides")
    return out
