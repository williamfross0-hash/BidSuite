"""Row versions, form drafts and undo (block B83b; design 11.2a "Autosave and undo", 6.3
user_draft, 11.6 Concurrent editing).

Row version: every logged write of a record adds change_log rows, so a record's row version is
the ID of its newest change_log row (row_version / row_versions). A save against an older
version is refused (StaleRow) and the page shows the side-by-side conflict screen; nothing is
overwritten silently. check_version() takes a row lock first.

Drafts: save_draft() keeps a form's field values in user_draft while the person types. A draft
changes no record, gate, status or log (user_draft is not change-logged, audit.UNLOGGED); it is
kept until the person saves the form or discards it (discard()).

Undo: an ordinary save that a page lets the person undo is remembered in the person's session
(remember()); undo pops the newest one and the page saves the remembered values back as a new,
logged change. Nothing is removed from the logs. Approvals, status changes, sent messages and
issued Item IDs are never remembered (NEVER_UNDONE), and undo writes only the remembered
fields, so an approval that a save cleared is never restored.

TODO(design): 11.2a names no depth for "the person's own last ordinary saves": the newest
UNDO_DEPTH (20) saves are kept, a Build choice. A save whose record changed after it (by anyone)
is not undone silently: the page shows the conflict screen with the remembered values as yours.
After an undo, the person's previous save of the same row is next in line only when the undone
save was made straight over it (undone()).
"""

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from django.contrib.sessions.backends.base import SessionBase
from django.db import models
from django.db.models import Max
from django.utils import timezone

from app.core.models import ChangeLog, User, UserDraft

UNDO_KEY = "bidsuite_undo"
UNDO_DEPTH = 20
DRAFT_SAVED = "Draft saved"
# 11.2a: "Approvals, status changes, sent messages and issued Item IDs cannot be undone".
NEVER_UNDONE = frozenset(
    {
        "core.Item",
        "estimating.StepApproval",
        "estimating.BidApproval",
        "estimating.RomPlugApproval",
        "estimating.BidMessage",
        "purchasing.AtRiskApproval",
        "purchasing.TermsApproval",
    }
)


class StaleRow(Exception):
    """The record changed since the version the person started from (11.6)."""

    def __init__(self, current: str) -> None:
        super().__init__("the record has changed since you opened it")
        self.current = current


class NotUndoable(Exception):
    """11.2a: approvals, status changes, sent messages and issued Item IDs."""


def row_version(row: models.Model) -> str:
    """The record's row version: its newest change_log row ID ("" before any logged write)."""
    newest = ChangeLog.objects.filter(record_type=row._meta.label, record_id=str(row.pk)).aggregate(
        newest=Max("change_id")
    )["newest"]
    return "" if newest is None else str(newest)


def row_versions(model: type[models.Model], pks: Iterable[Any]) -> dict[str, str]:
    """Row versions of many records of one model in one query, by str(pk)."""
    ids = [str(pk) for pk in pks]
    found = (
        ChangeLog.objects.filter(record_type=model._meta.label, record_id__in=ids)
        .values("record_id")
        .annotate(newest=Max("change_id"))
    )
    versions = {r["record_id"]: str(r["newest"]) for r in found}
    return {pk: versions.get(pk, "") for pk in ids}


def check_version(row: models.Model, base: str) -> None:
    """Lock the record's row and refuse the save when its version is not base (11.6)."""
    type(row)._default_manager.select_for_update().filter(pk=row.pk).first()
    current = row_version(row)
    if current != base:
        raise StaleRow(current)


# --- Drafts (6.3 user_draft) ----------------------------------------------------------


def _key(user: User, record_type: str, record_key: str, bid_id: str) -> dict[str, Any]:
    return {"user": user, "record_type": record_type, "record_key": record_key, "bid_id": bid_id}


def draft_for(user: User, record_type: str, record_key: str, bid_id: str) -> UserDraft | None:
    return UserDraft.objects.filter(**_key(user, record_type, record_key, bid_id)).first()


def save_draft(
    user: User,
    record_type: str,
    record_key: str,
    bid_id: str,
    base_row_version: str,
    values: Mapping[str, str],
) -> UserDraft:
    """Keep the form's values; the first save of a draft fixes its base row version."""
    draft = draft_for(user, record_type, record_key, bid_id)
    if draft is None:
        draft = UserDraft(
            base_row_version=base_row_version, **_key(user, record_type, record_key, bid_id)
        )
    draft.field_values = {str(k): str(v) for k, v in values.items()}
    draft.last_saved = timezone.now()
    draft.save()
    return draft


def discard(user: User, record_type: str, record_key: str, bid_id: str) -> None:
    draft = draft_for(user, record_type, record_key, bid_id)
    if draft is not None:
        draft.delete()  # user_draft: not logged (6.3)


# --- Undo (11.2a) ------------------------------------------------------------------------


@dataclass(frozen=True)
class UndoEntry:
    """One ordinary save the person may undo: where it was, the fields before it and the row
    version it left."""

    record_type: str
    bid_id: str
    page: str  # the page's key (a grid key)
    row: str  # the record's ID on that page
    label: str  # in plain words, for the Undo button
    before: dict[str, str] = field(default_factory=dict)
    version: str = ""  # the row version the save left
    base: str = ""  # the row version the save started from


def remember(session: SessionBase, entry: UndoEntry) -> None:
    if entry.record_type in NEVER_UNDONE:
        raise NotUndoable(f"{entry.record_type} changes cannot be undone")
    stack = list(session.get(UNDO_KEY, []))[-(UNDO_DEPTH - 1) :]
    session[UNDO_KEY] = [*stack, asdict(entry)]


def last(session: SessionBase) -> UndoEntry | None:
    stack = session.get(UNDO_KEY, [])
    return UndoEntry(**stack[-1]) if stack else None


def pop(session: SessionBase) -> UndoEntry | None:
    stack = list(session.get(UNDO_KEY, []))
    if not stack:
        return None
    entry = UndoEntry(**stack.pop())
    session[UNDO_KEY] = stack
    return entry


def undone(session: SessionBase, entry: UndoEntry, version: str) -> None:
    """After entry was undone (the row is now at version): the person's previous save of the
    same row, when entry was saved straight over it, can be undone next."""
    stack = list(session.get(UNDO_KEY, []))
    for i in range(len(stack) - 1, -1, -1):
        older = UndoEntry(**stack[i])
        if (older.record_type, older.bid_id, older.row) == (
            entry.record_type,
            entry.bid_id,
            entry.row,
        ):
            if older.version == entry.base:
                stack[i] = asdict(older) | {"version": version}
                session[UNDO_KEY] = stack
            return
