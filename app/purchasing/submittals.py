"""Submittals sheet: submittals, CDRL and FAI records, review history, item mapping (B44a).

Design 9.2a §11, 9.2b, 9.6. One record per Submittal ID and revision, one Current revision
at a time (revise_submittal archives the predecessor; nothing is deleted). Which Item IDs a
submittal covers lives only in item_submittal, "the single authority": map_item() writes it,
and affected_items() / item_submittals() derive the displayed lists from it. Each review
step is an added submittal_event row (record_event), so history is never overwritten. The
5.3 status changes only by a person's action through the rules engine (set_status).
release_blockers() checks an item's release conditions against current revisions only: an
"Approved as documented" on an earlier revision no longer counts (9.2b change rules).
9.6 deliverable types: a CDRL item (DD 1423) is one record per data item with frequency and
distribution; an FAI record names the customer PO and links the affected parts through the
same mapping; a certificate or test report links to its Item IDs and T1 requirement.

TODO(design): 9.2b fixes no Submittal ID or revision form; the person gives both (first
revision "0" by default). 9.2b does not say whether a new revision inherits the item
mapping; built: the Item IDs and item exclusions are copied to the new revision, partial
approvals and conditions start blank (they belong to a review). Planned dates are stored
as entered (Unknown otherwise); their calculation from documented durations (9.2a §11) and
the item's latest order date are left to the schedule block. 9.6 "priced in the estimate as
a deliverable" (CDRL) and "effort priced in the service quote" (FAI) are not done here.
"""

import uuid
from datetime import date
from typing import Any

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.purchasing.contracts import SubmittalEventKind, SubmittalNormalized
from app.purchasing.initialbuild import _bid, _person
from app.purchasing.models import (
    DeliverableType,
    ItemSubmittal,
    PurchasingItem,
    Submittal,
    SubmittalEvent,
)
from app.purchasing.vendors import workbook
from app.rules.approvals import ApprovalRecord
from app.rules.status import (
    EvidenceFile,
    EvidenceKind,
    Machine,
    SubmittalStatus,
    TransitionEvidence,
    require_transition,
)
from app.rules.tracked import Marker, Tracked, TrackedDate

SOURCE = "Submittals"
NOT_ENTERED = "Not entered"
USER_ENTERED = "user-entered approval, no evidence attached"
_DATES = ("planned_preparation", "planned_submission", "approval_needed", "material_needed")
_REVIEW = {"status", "normalized_status", "original_code", "comments", "resubmission_required",
           "approval_date", "approval_authority", "approval_evidence"}  # fmt: skip
_KEY = {"bid", "bid_id", "submittal_id", "revision", "is_current", "pk"}


class SubmittalRefused(Exception):
    """A 9.2a / 9.2b submittal rule refused the change."""


def _current(bid: Bid, submittal_id: str) -> Submittal:
    sub = Submittal.objects.filter(bid=bid, submittal_id=submittal_id, is_current=True).first()
    if sub is None:
        raise SubmittalRefused(f"no current revision of submittal {submittal_id} on this bid")
    return sub


def _open(bid_id: uuid.UUID, by: str) -> tuple[Bid, User]:
    bid = _bid(bid_id)
    user = _person(bid, by)
    workbook(bid)
    return bid, user


def _unknown_dates(sub: Submittal) -> None:
    for name in _DATES + ("approval_date",):
        setattr(sub, name, TrackedDate.unknown(NOT_ENTERED))
    setattr(sub, "review_period", Tracked.unknown(NOT_ENTERED))  # noqa: B010 (TrackedField)


def _link(bid: Bid, sub: Submittal, item_id: str, user: User, **fields: str) -> ItemSubmittal:
    if not PurchasingItem.objects.filter(bid=bid, item_id=item_id).exists():
        raise SubmittalRefused(f"{item_id} is not a Purchasing item of this bid")
    row, made = ItemSubmittal.objects.get_or_create(
        bid=bid, item_id=item_id, submittal_id=sub.submittal_id, revision=sub.revision,
        defaults={"created_by": user, **fields},
    )  # fmt: skip
    if not made:
        for name, value in fields.items():
            setattr(row, name, value)
        row.updated_by = user
        row.save()
    return row


def add_submittal(
    bid_id: uuid.UUID, submittal_id: str, title: str, *, by: str, revision: str = "0",
    deliverable_type: DeliverableType = DeliverableType.SUBMITTAL, items: tuple[str, ...] = (),
    **fields: Any,
) -> Submittal:  # fmt: skip
    """A new Submittals record (first revision) and the Item IDs it covers."""
    bid, user = _open(bid_id, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        if Submittal.objects.filter(bid=bid, submittal_id=submittal_id).exists():
            raise SubmittalRefused(f"submittal {submittal_id} exists: revise it instead")
        sub = Submittal(bid=bid, submittal_id=submittal_id, revision=revision, is_current=True,
                        title=title, deliverable_type=DeliverableType(deliverable_type).value,
                        created_by=user)  # fmt: skip
        _unknown_dates(sub)
        for name, value in fields.items():
            setattr(sub, name, value)
        sub.save(force_insert=True)
        for item_id in items:
            _link(bid, sub, item_id, user)
        return sub


def revise_submittal(
    bid_id: uuid.UUID, submittal_id: str, revision: str, *, by: str, **fields: Any
) -> Submittal:
    """A new revision becomes Current; the predecessor and its item rows stay as history.
    Identity fields carry over; the review status starts again (Not started, HOLD)."""
    bid, user = _open(bid_id, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        old = _current(bid, submittal_id)
        if Submittal.objects.filter(bid=bid, submittal_id=submittal_id, revision=revision):
            raise SubmittalRefused(f"{submittal_id} revision {revision} exists")
        kept = {f.attname: getattr(old, f.attname) for f in Submittal._meta.concrete_fields
                if f.name not in _KEY | _REVIEW and not f.name.startswith("approval_date")
                and f.attname not in ("created_at", "updated_at", "created_by_id",
                                      "updated_by_id")}  # fmt: skip
        old.is_current = False
        old.updated_by = user
        old.save()
        new = Submittal(bid=bid, submittal_id=submittal_id, revision=revision, is_current=True,
                        created_by=user, **kept)  # fmt: skip
        setattr(new, "approval_date", TrackedDate.unknown(NOT_ENTERED))  # noqa: B010
        for name, value in fields.items():
            setattr(new, name, value)
        new.save(force_insert=True)
        for row in ItemSubmittal.objects.filter(
            bid=bid, submittal_id=submittal_id, revision=old.revision
        ):
            _link(bid, new, row.item_id, user, item_exclusions=row.item_exclusions)
        return new


def map_item(
    bid_id: uuid.UUID, submittal_id: str, item_id: str, *, by: str, item_exclusions: str = "",
    partial_approval: str = "", conditions: str = "",
) -> ItemSubmittal:  # fmt: skip
    """Map an Item ID to the submittal's current revision, or change that mapping's
    item-specific exclusions, partial approval and conditions. Earlier revisions' rows are
    history and are never changed."""
    bid, user = _open(bid_id, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        sub = _current(bid, submittal_id)
        return _link(bid, sub, item_id, user, item_exclusions=item_exclusions,
                     partial_approval=partial_approval, conditions=conditions)  # fmt: skip


def affected_items(bid_id: uuid.UUID, submittal_id: str, revision: str | None = None) -> list[str]:
    """The submittal's "affected Item IDs (derived)" (9.2a): current revision by default."""
    bid = _bid(bid_id)
    rev = revision if revision is not None else _current(bid, submittal_id).revision
    rows = ItemSubmittal.objects.filter(bid=bid, submittal_id=submittal_id, revision=rev)
    return sorted(rows.values_list("item_id", flat=True))


def item_submittals(bid_id: uuid.UUID, item_id: str) -> list[tuple[str, str]]:
    """The item's "Submittal IDs" (9.2a Schedule and submittals), derived from the mapping:
    (Submittal ID, revision) of every current revision that covers the item."""
    current = {(s.submittal_id, s.revision) for s in Submittal.objects.filter(
        bid_id=bid_id, is_current=True)}  # fmt: skip
    rows = ItemSubmittal.objects.filter(bid_id=bid_id, item_id=item_id)
    return sorted({(r.submittal_id, r.revision) for r in rows} & current)


def record_event(
    bid_id: uuid.UUID, submittal_id: str, event: SubmittalEventKind, *, by: str,
    event_date: date, actor: str = "", action_code: str = "", transmittal_no: str = "",
    attachment_id: str = "", normalized: SubmittalNormalized | None = None,
) -> SubmittalEvent:  # fmt: skip
    """Add one review-cycle step to the current revision. An Action keeps the reviewer's
    exact code (original_code) and the normalized status the person reads it as. An
    approval with no attachment is stored user-entered and Not verified (9.2a §11)."""
    bid, user = _open(bid_id, by)
    kind = SubmittalEventKind(event)
    if kind is SubmittalEventKind.ACTION and (not action_code or normalized is None):
        raise SubmittalRefused("an Action needs the reviewer's code and its normalized status")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        sub = Submittal.objects.select_for_update().get(
            pk=(bid.pk, submittal_id, _current(bid, submittal_id).revision)
        )
        last = SubmittalEvent.objects.filter(
            bid=bid, submittal_id=submittal_id, revision=sub.revision
        ).aggregate(n=Max("event_no"))["n"]
        row = SubmittalEvent(bid=bid, submittal_id=submittal_id, revision=sub.revision,
                             event_no=(last or 0) + 1, event=kind.value, event_date=event_date,
                             actor=actor, action_code=action_code, transmittal_no=transmittal_no,
                             attachment_id=attachment_id, created_by=user)  # fmt: skip
        row.save(force_insert=True)
        if normalized is not None:
            sub.normalized_status = SubmittalNormalized(normalized).value
            sub.original_code = action_code or sub.original_code
            if normalized is SubmittalNormalized.APPROVED:
                source = attachment_id or USER_ENTERED
                marker = Marker.NONE if attachment_id else Marker.NOT_VERIFIED
                setattr(sub, "approval_date", TrackedDate(event_date, marker, source))  # noqa: B010
                sub.approval_authority = actor
                sub.approval_evidence = attachment_id
            sub.updated_by = user
            sub.save()
        return row


def set_status(
    bid_id: uuid.UUID, submittal_id: str, target: SubmittalStatus, *, by: str,
    receipt_file: str = "", withdrawal_approval: ApprovalRecord | None = None,
) -> Submittal:  # fmt: skip
    """Move the current revision along the 5.3 submittal machine (a person's action).
    SUBMITTED needs the receipt evidence file, which is also kept as a Submitted event."""
    bid, user = _open(bid_id, by)
    target = SubmittalStatus(target)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        sub = _current(bid, submittal_id)
        files = (EvidenceFile(EvidenceKind.RECEIPT, receipt_file),) if receipt_file else ()
        evidence = TransitionEvidence(files=files, withdrawal_approval=withdrawal_approval)
        require_transition(Machine.SUBMITTAL, SubmittalStatus(sub.status), target, evidence,
                           DbRoleTable())  # fmt: skip
        sub.status = target.value
        sub.updated_by = user
        sub.save()
    if target is SubmittalStatus.SUBMITTED:
        record_event(bid_id, submittal_id, SubmittalEventKind.SUBMITTED, by=by,
                     event_date=timezone.localdate(), attachment_id=receipt_file)  # fmt: skip
    return sub


def release_blockers(bid_id: uuid.UUID, item_id: str) -> list[str]:
    """Why the item's submittal conditions do not yet allow release, from the mapping and
    current revisions only (9.2a §11, 9.2b). Empty when every current submittal covering
    the item is Approved as documented with evidence and no item-specific condition."""
    reasons: list[str] = []
    for submittal_id, revision in item_submittals(bid_id, item_id):
        sub = Submittal.objects.get(pk=(bid_id, submittal_id, revision))
        row = ItemSubmittal.objects.get(pk=(bid_id, item_id, submittal_id, revision))
        name = f"{submittal_id} rev {revision}"
        if sub.normalized_status != SubmittalNormalized.APPROVED.value:
            reasons.append(f"{name}: {sub.normalized_status}")
        elif getattr(sub, "approval_date").marker is not Marker.NONE:  # noqa: B009
            reasons.append(f"{name}: approval Not verified ({USER_ENTERED})")
        for label in ("item_exclusions", "partial_approval", "conditions"):
            if text := getattr(row, label):
                reasons.append(f"{name}: {label.replace('_', ' ')}: {text}")
    history = ItemSubmittal.objects.filter(bid_id=bid_id, item_id=item_id)
    covered = {s for s, _ in item_submittals(bid_id, item_id)}
    for dropped in sorted({r.submittal_id for r in history} - covered):
        reasons.append(f"{dropped}: the current revision does not cover this item")
    return reasons
