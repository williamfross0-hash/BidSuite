"""What changed since the person last opened the bid (block B83a; design 11.2a "What
changed", 6.3 recent_view, 11.2 "Overview and status (with what changed)").

- recent_view keeps when each person last opened each bid; the bid page lists the bid's
  change-log rows newer than that (6.3), one line per changed record, each with a link.
- The six kinds 11.2a names (new addenda, accepted AI rows, approvals, comments, status
  changes and sent messages) get plain names and their own page; any other change of the
  bid is listed too, as "Other change", linked to the bid page.

TODO(design): 6.3 "change-log rows of the bid newer than last opened" lists every row; the
person's own changes are listed as well (6.3 excludes none). On the first opening there is
no last opening, so nothing is listed and the page says so. AI review rows carry no bid_id in
the change log (app/ai), so they are found through the bid's ai_review_row IDs. No comment
table exists: 7.14 discussion items are listed as comments. No cap on the number of lines
(none designed).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from django.apps import apps
from django.urls import reverse
from django.utils import timezone

from app.core.models import ChangeLog, User
from app.estimating.models import Bid, RecentView

# record type (model label) -> (plain words, link builder taking the bid ID)
_KINDS: dict[str, tuple[str, str]] = {
    "estimating.ChangeEvent": ("New addendum or change", "#late-decisions"),
    "ai.AiReviewRow": ("AI row decided", "bid_ai"),
    "estimating.StepApproval": ("Approval", "#steps"),
    "estimating.BidApproval": ("Approval", "#steps"),
    "estimating.RomPlugApproval": ("Approval", "bid_rom"),
    "estimating.DiscussionItem": ("Comment or discussion item", ""),
    "estimating.BidMessage": ("Sent message", "bid_sent_messages"),
    "estimating.Bid": ("Bid record changed", "#status"),
    "estimating.BidVersion": ("Bid version changed", "#status"),
}
OTHER = ("Other change", "")


@dataclass(frozen=True)
class Change:
    kind: str  # plain words
    record: str
    fields: tuple[str, ...]
    status_change: bool  # a status field changed (11.2a "status changes")
    by: str
    at: datetime
    link: str


@dataclass(frozen=True)
class WhatChanged:
    since: datetime | None  # None: the person opens the bid for the first time
    changes: tuple[Change, ...]


def _link(bid: Bid, target: str) -> str:
    page = reverse("bid_page", args=[bid.bid_id])
    if not target or target.startswith("#"):
        return page + target
    return reverse(target, args=[bid.bid_id])


def _rows(bid: Bid, since: datetime) -> list[ChangeLog]:
    mine = ChangeLog.objects.filter(bid_id=str(bid.bid_id), timestamp__gt=since)
    review = apps.get_model("ai", "AiReviewRow")  # app.ai depends on estimating, not back
    ai_ids = [str(pk) for pk in review.objects.filter(bid=bid).values_list("pk", flat=True)]
    ai = ChangeLog.objects.filter(
        record_type="ai.AiReviewRow", record_id__in=ai_ids, timestamp__gt=since
    )
    return list((mine | ai).order_by("-timestamp", "-change_id"))


def changes_since(bid: Bid, since: datetime) -> tuple[Change, ...]:
    """One line per changed record, newest first, from the change log (6.3)."""
    grouped: dict[tuple[str, str], list[ChangeLog]] = {}
    for row in _rows(bid, since):
        grouped.setdefault((row.record_type, row.record_id), []).append(row)
    names = dict(User.objects.values_list("pk", "username"))
    lines = []
    for (record_type, _), rows in grouped.items():
        kind, target = _KINDS.get(record_type, OTHER)
        fields = tuple(dict.fromkeys(r.field for r in reversed(rows)))
        newest = rows[0]
        person = names.get(int(newest.person), newest.person) if newest.person.isdigit() else ""
        lines.append(
            Change(
                kind,
                newest.record,
                fields,
                any(f == "status" or f.endswith("_status") for f in fields),
                str(person or newest.source),
                newest.timestamp,
                _link(bid, target),
            )
        )
    return tuple(lines)


def opened(user: User, bid: Bid, now: datetime | None = None) -> WhatChanged:
    """The person opens the bid page: what changed since their last opening; this opening
    becomes the new last opening (a logged write)."""
    now = now or timezone.now()
    seen = RecentView.objects.filter(user=user, bid=bid).first()
    if seen is None:
        RecentView.objects.create(user=user, bid=bid, last_opened=now)
        return WhatChanged(None, ())
    since = seen.last_opened
    found = changes_since(bid, since)
    seen.last_opened = now
    seen.save(update_fields=["last_opened"])
    return WhatChanged(since, found)
