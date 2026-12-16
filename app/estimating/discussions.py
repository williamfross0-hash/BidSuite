"""7.14 discussion log (block B72b; design 7.14 "Discussion log", 11.6 "Deadline
notifications", 7.4e bid versions; AT-NP2).

7.14: "on a NegotiatedRevision version, each evaluation notice, clarification request or
discussion item is logged with received date, due date (notified at the 11.6 intervals),
response and the T1, T5 or T10 rows it touches. A final proposal revision is a new bid
version (7.4e)."

log_item() records one item on the bid's latest version, which must be a NegotiatedRevision
version; respond() records its response once; final_revision() makes the next bid version
through versions.new_version() (G-11 copy-forward, price approval cleared). run(now) is
called with deadlines.run() by the send_deadline_notifications command: an open item's
owner gets the 11.6 notice at 24 hours and 1 hour before its due time, in-app and by email
when SMTP is set, as deadline_notice rows keyed by the item ID (never sent twice).

TODO(design): 7.14 names no lead time for a discussion item, so the 11.6 "lead_days before"
point is not made (24 hours and 1 hour only); no owner designation (any bid-team member);
no ID form (DL-<NNN> per bid). An item with no due time (Unknown), no owner or a response
gets no notice; bids not HOLD/READY/SUBMITTED get none (as T3, B62b).
TODO(design): 7.14/7.4e do not name the final revision's version reason: built as BAFO
(the 7.4 reason list's only other negotiation reason), NegotiatedRevision allowed too; open
items do not block it. Items stay on the version they arrived on (not copied, G-11).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import deadlines, home, versions
from app.estimating.grids import GridInputError, team_people
from app.estimating.home import OPEN
from app.estimating.models import (
    DISCUSSION_KINDS,
    Bid,
    BidformLine,
    BidVersion,
    ComplianceReq,
    DeadlineNotice,
    DiscussionItem,
    EstimateLine,
    VersionReason,
)
from app.estimating.release import latest_version

SOURCE = "7.14 discussion log"
FINAL_REASONS = (VersionReason.BAFO.value, VersionReason.NEGOTIATED_REVISION.value)
POINTS = ((deadlines.DAY, timedelta(hours=24)), (deadlines.HOUR, timedelta(hours=1)))


def _team(bid: Bid, by: User, errors: dict[str, str]) -> None:
    if by.pk not in {u.pk for u in team_people(bid)}:
        errors[""] = "only the bid team keeps the discussion log"


def _known(
    ids: Iterable[str], found: Iterable[str], field: str, errors: dict[str, str]
) -> list[str]:
    kept = sorted({i.strip() for i in ids if i.strip()})
    unknown = [i for i in kept if i not in set(found)]
    if unknown:
        errors[field] = "not on this bid version: " + ", ".join(unknown)
    return kept


def _next_id(bid: Bid) -> str:
    return f"DL-{DiscussionItem.objects.filter(bid=bid).count() + 1:03d}"


def log_item(
    bid: Bid,
    *,
    by: User,
    kind: str,
    subject: str,
    received: date,
    due_at: datetime | None,
    owner: User | None,
    req_ids: Iterable[str] = (),
    item_ids: Iterable[str] = (),
    bid_lines: Iterable[str] = (),
) -> DiscussionItem:
    """Log one item on the latest version (a NegotiatedRevision version). due_at is an
    aware datetime (None = Unknown); it is shown in the bid's time zone."""
    errors: dict[str, str] = {}
    _team(bid, by, errors)
    version = latest_version(bid)
    if version is None or version.reason != VersionReason.NEGOTIATED_REVISION:
        errors["version"] = "items are logged on a NegotiatedRevision bid version (7.14)"
    if kind not in DISCUSSION_KINDS:
        errors["kind"] = f"one of: {', '.join(DISCUSSION_KINDS)}"
    if not subject.strip():
        errors["subject"] = "required"
    if received > timezone.localdate():
        errors["received"] = "cannot be in the future"
    if due_at is not None and timezone.is_naive(due_at):
        errors["due_at"] = "give the due time with its time zone"
    if owner is not None and owner.pk not in {u.pk for u in team_people(bid)}:
        errors["owner"] = "the owner must be on the bid team"
    reqs = ComplianceReq.objects.filter(bid=bid).values_list("req_id", flat=True)
    lines = EstimateLine.objects.filter(bid=bid).values_list("item_id", flat=True)
    t10 = BidformLine.objects.filter(bid=bid, version=version).values_list("bid_line", flat=True)
    t1 = _known(req_ids, reqs, "req_ids", errors)
    t5 = _known(item_ids, lines, "item_ids", errors)
    t10_kept = _known(bid_lines, t10, "bid_lines", errors)
    if errors or version is None:
        raise GridInputError(errors)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=SOURCE):
        return DiscussionItem.objects.create(
            bid=bid, version=version, item_id=_next_id(bid), kind=kind, subject=subject.strip(),
            received_date=received, due_at=due_at, due_tz=bid.due_tz, owner=owner,
            req_ids=t1, item_ids=t5, bid_lines=t10_kept, created_by=by,
        )  # fmt: skip


def respond(bid: Bid, item_id: str, response: str, *, by: User) -> DiscussionItem:
    """Record the response (once; the record is never edited). Notices then stop."""
    errors: dict[str, str] = {}
    _team(bid, by, errors)
    row = DiscussionItem.objects.filter(bid=bid, item_id=item_id).first()
    if row is None:
        errors["item_id"] = "not an item of this bid's discussion log"
    elif row.responded_at is not None:
        errors["item_id"] = "the response is already recorded"
    if not response.strip():
        errors["response"] = "required"
    if errors or row is None:
        raise GridInputError(errors)
    row.response, row.responded_at = response.strip(), timezone.now()
    row.responded_by, row.updated_by = by, by
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=SOURCE):
        row.save()
    return row


def items(bid: Bid, version: BidVersion | None = None) -> list[DiscussionItem]:
    rows = DiscussionItem.objects.filter(bid=bid)
    return list((rows if version is None else rows.filter(version=version)).order_by("item_id"))


def final_revision(
    bid: Bid, *, by: User, detail: str, reason: str = VersionReason.BAFO.value
) -> versions.NewVersion:
    """7.14 "A final proposal revision is a new bid version (7.4e)": the next version after
    a NegotiatedRevision version, through G-11 (values copied, price approval cleared)."""
    latest = latest_version(bid)
    if latest is None or latest.reason != VersionReason.NEGOTIATED_REVISION:
        raise versions.VersionRefused("a final proposal revision follows a NegotiatedRevision")
    if reason not in FINAL_REASONS:
        raise versions.VersionRefused(f"choose one of: {', '.join(FINAL_REASONS)}")
    return versions.new_version(bid, reason, by=by, detail=f"Final proposal revision: {detail}")


def _text(row: DiscussionItem, point: str) -> str:
    due = row.due_at.astimezone(ZoneInfo(row.due_tz)) if row.due_at else None
    when = f"{due:%Y-%m-%d %H:%M} {row.due_tz}" if due else "Unknown"
    return (
        f"{deadlines.POINT_WORDS[point]}: {row.kind} {row.item_id} ({row.subject}) on bid "
        f"{row.bid.bid_no} {row.bid.name}: response due {when}."
    )


def _make(row: DiscussionItem, point: str) -> DeadlineNotice | None:
    keys = {"bid": row.bid, "event_id": row.item_id, "point": point, "recipient": row.owner}
    if row.owner is None or not home.reaches(row.bid, row.owner):  # B82b2 (11.2a)
        return None
    if row.due_at is None or DeadlineNotice.objects.filter(**keys, due_at=row.due_at).exists():
        return None
    notice = DeadlineNotice(
        **keys, due_at=row.due_at, due_tz=row.due_tz, not_verified=False, text=_text(row, point)
    )
    try:
        with transaction.atomic():
            notice.save()
    except IntegrityError:  # another run made it first
        return None
    notice.email = deadlines._email(notice)
    notice.save(update_fields=["email"])
    return notice


def run(now: datetime | None = None) -> list[DeadlineNotice]:
    """Make the due 11.6 notices for open discussion items (the latest point passed)."""
    now = now or timezone.now()
    made: list[DeadlineNotice | None] = []
    open_items = DiscussionItem.objects.filter(
        bid__status__in=OPEN, responded_at=None, due_at__isnull=False, owner__isnull=False
    ).select_related("bid", "owner")
    with audit_context(person="", source="system", reason="discussion due date (7.14, 11.6)"):
        for row in open_items.order_by("bid__bid_no", "item_id"):
            due = row.due_at
            if due is None or now >= due:
                continue
            passed = [point for point, before in POINTS if due - before <= now]
            if passed:
                made.append(_make(row, passed[-1]))
    return [n for n in made if n is not None]
