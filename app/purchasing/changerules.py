"""9.2b change rules for a WITHDRAWN package and a new submittal revision (B44b).

9.2b: "When a referenced row is withdrawn, superseded or reopened, the referring rows are
never deleted or silently changed. They are flagged, and the decision stays with a person."

- withdraw_package(): the package moves to WITHDRAWN on the 5.3 PO machine (an Authorized
  Official approval record, AT-X2). "Items keep the package link, and an Exception asks the
  owner to move them. Flowdowns for the package stay as history." The Exception is linked to
  the package and to each of its items; no item or flowdown row is changed
  (flowdowns.flowdowns() shows the package's rows as history).
- submittal_history(): "item_submittal rows for the old revision are kept as history.
  Release conditions are checked against the current revision only" (B44a release_blockers).
  Each old-revision row is listed with its history flag; nothing is changed.

TODO(design): po_package has no owner (9.2b): the Exception's owner is blank, to be
assigned by a person (recommended: a package owner or buyer column with the release block).
TODO(design): 9.2b does not say whether that Exception holds the items: HOLD No (the
package is already withdrawn, so nothing can be released from it).
TODO(design): 9.2b gives no Exception for a new submittal revision; Exceptions linked to a
Submittal ID keep pointing at it (its current revision, 9.2b) and are not flagged.
"""

import uuid
from dataclasses import dataclass

from django.db import transaction

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.purchasing.contracts import LinkedRecord
from app.purchasing.exceptions import link
from app.purchasing.flowdowns import _open
from app.purchasing.models import (
    ItemSubmittal,
    PoPackage,
    PurchasingException,
    PurchasingItem,
    Submittal,
)
from app.purchasing.vendors import log_exception
from app.rules.approvals import ApprovalRecord
from app.rules.status import Machine, PoStatus, TransitionEvidence, require_transition

SOURCE = "Change rules"  # change_log source (6.1)


class PackageRefused(Exception):
    """No such package on this bid."""


@dataclass(frozen=True)
class WithdrawResult:
    """What withdraw_package() did: the package, its items (links kept) and the Exception
    asking the owner to move them (None when the package held no items)."""

    package: PoPackage
    items: tuple[str, ...]
    exception: PurchasingException | None


@dataclass(frozen=True)
class HistoryRow:
    """One item_submittal row of an earlier revision, kept as history (9.2b)."""

    item_id: str
    submittal_id: str
    revision: str
    current_revision: str
    flag: str


def withdraw_package(
    bid_id: uuid.UUID,
    package_id: str,
    *,
    by: str,
    approval: ApprovalRecord | None,
    reason: str = "",
) -> WithdrawResult:
    """Move the package to WITHDRAWN and flag its items with one Exception (9.2b)."""
    bid, user = _open(bid_id, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason):
        package = PoPackage.objects.filter(bid=bid, package_id=package_id).first()
        if package is None:
            raise PackageRefused(f"{package_id} is not a package of this bid")
        evidence = TransitionEvidence(withdrawal_approval=approval)
        require_transition(
            Machine.PO, PoStatus(package.status), PoStatus.WITHDRAWN, evidence, DbRoleTable()
        )
        package.status = PoStatus.WITHDRAWN.value
        package.updated_by = user
        package.save()
        items = tuple(
            PurchasingItem.objects.filter(bid=bid, package_id=package_id)
            .order_by("item_id")
            .values_list("item_id", flat=True)
        )
        if not items:
            return WithdrawResult(package, items, None)
        text = (
            f"Package {package_id} was withdrawn; its items keep the package link. "
            "Move them to another package or record why they stay."
        )
        exc = log_exception(
            bid, user, text, evidence=reason, action_needed="Move the items to another package"
        )
        link(exc, LinkedRecord.PACKAGE, package_id, user)
        for item_id in items:
            link(exc, LinkedRecord.ITEM, item_id, user)
        return WithdrawResult(package, items, exc)


def submittal_history(bid_id: uuid.UUID, submittal_id: str) -> list[HistoryRow]:
    """The item rows of the submittal's earlier revisions, each flagged as history."""
    current = Submittal.objects.filter(
        bid_id=bid_id, submittal_id=submittal_id, is_current=True
    ).first()
    if current is None:
        return []
    rows = ItemSubmittal.objects.filter(bid_id=bid_id, submittal_id=submittal_id).exclude(
        revision=current.revision
    )
    return [
        HistoryRow(
            item_id=r.item_id,
            submittal_id=submittal_id,
            revision=r.revision,
            current_revision=current.revision,
            flag=(
                f"History – superseded by revision {current.revision}; "
                "does not satisfy a release condition"
            ),
        )
        for r in rows.order_by("revision", "item_id")
    ]
