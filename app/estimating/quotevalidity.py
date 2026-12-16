"""Quote validity (block B81a; design 7.8a, 7.4b T7 Expiration, 4D.4 E, 11.6 intervals).

7.8a: "each quote's Expiration (T7) is compared with the bid's due date and with the end of
the bid validity period (4D.4 E). A quote that has expired, or expires before either date,
is flagged on the Quotes page and among the estimate's open items, and the estimator is
notified at the 11.6 intervals before it expires. The flag is a warning and adds no release
check. A quote with no Expiration shows Unknown." Runs in code, needs no AI.

validity(row) is the flag of one T7 row (shown as the Quotes page's Validity column);
entries(bid) puts each flagged quote among the Missing Inputs panel's open items (4D.7);
run(now) makes the in-app (and email) notices, called by send_deadline_notifications.

TODO(design): 7.8a "the end of the bid validity period": the due date (in the bid's zone)
plus bid_validity_days of the latest version's release inputs (4D.4 E); Unknown days give
an Unknown end, shown, never flagged. A quote expiring on either date is valid that day.
TODO(design): T7 Expiration is a date: the quote expires at the end of that day (midnight
after it, in the bid's zone). 11.6 intervals "lead_days, 24 hours and 1 hour before": a
quote has no lead time, so the estimator is notified 24 hours and 1 hour before it expires.
TODO(design): "the estimator" = each bid-team member (and the creator) who may act as
Estimator (steps._may_act). Only flagged quotes of open bids (HOLD/READY/SUBMITTED) notify;
the notices are deadline_notice rows (event "quote:<Level ID>") on the Notifications page.
TODO(design): the open-items line is a Missing Inputs entry marked Not verified, owner
Estimator, step Unknown, "Recorded, not asked" (it blocks nothing).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import deadlines, home, missing, steps
from app.estimating.home import OPEN
from app.estimating.models import Bid, BidTeamMember, DeadlineNotice, QuoteLevel
from app.estimating.releaseterms import terms
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

ESTIMATOR = "Estimator"
UNKNOWN_WORDS = "Unknown: no Expiration"
NOT_USABLE = (Marker.UNKNOWN, Marker.NOT_APPLICABLE)


@dataclass(frozen=True)
class Validity:
    """The 7.8a check of one quote: flagged (a warning) with its reasons, or not."""

    level_id: str
    expires: date | None
    flagged: bool
    reasons: tuple[str, ...] = ()
    notes: tuple[str, ...] = field(default=())

    @property
    def words(self) -> str:
        if self.expires is None:
            return UNKNOWN_WORDS
        if self.flagged:
            return "Flagged: " + "; ".join(self.reasons + self.notes)
        return "; ".join((f"Valid through {self.expires.isoformat()}", *self.notes))


def due_date(bid: Bid) -> date:
    """The bid's due date in its own time zone."""
    return timezone.localtime(bid.due_utc, ZoneInfo(bid.due_tz)).date()


def validity_end(bid: Bid) -> tuple[date | None, str]:
    """The end of the bid validity period (4D.4 E), or None (Unknown), with a note."""
    row = terms(bid)
    days: Tracked | None = None if row is None else getattr(row, "bid_validity_days")  # noqa: B009
    if days is None or days.value is None or days.marker in NOT_USABLE:
        return None, "the end of the bid validity period is Unknown (no bid validity days)"
    note = " (bid validity days Not verified)" if days.marker is Marker.NOT_VERIFIED else ""
    return due_date(bid) + timedelta(days=int(days.value)), note


def validity(row: QuoteLevel, today: date | None = None) -> Validity:
    """Flag one T7 quote: expired, or expiring before the due date or the validity end."""
    if row.expires is None:
        return Validity(row.level_id, None, False)
    bid = row.bid
    today = today or timezone.localtime(timezone.now(), ZoneInfo(bid.due_tz)).date()
    expires, due = row.expires, due_date(bid)
    end, note = validity_end(bid)
    reasons: list[str] = []
    if expires < today:
        reasons.append(f"expired on {expires.isoformat()}")
    if expires < due:
        reasons.append(f"expires {expires.isoformat()}, before the bid's due date {due}")
    if end is not None and expires < end:
        reasons.append(
            f"expires {expires.isoformat()}, before the end of the bid validity period "
            f"{end.isoformat()}{note}"
        )
    notes = (note,) if end is None else ()
    return Validity(row.level_id, expires, bool(reasons), tuple(reasons), notes)


def validities(bid: Bid, today: date | None = None) -> list[Validity]:
    """Every T7 quote of the bid, by Level ID."""
    rows = QuoteLevel.objects.filter(bid=bid).select_related("bid").order_by("level_id")
    return [validity(row, today) for row in rows]


def entries(bid: Bid) -> list[missing.MissingEntry]:
    """Each flagged quote as one open item of the estimate (Missing Inputs panel)."""
    found = []
    for row in QuoteLevel.objects.filter(bid=bid).select_related("bid").order_by("level_id"):
        check = validity(row)
        if not check.flagged:
            continue
        who = f" ({row.bidder})" if row.bidder else ""
        found.append(
            missing.MissingEntry(
                label=f"Quote {row.level_id}{who} validity", field_key=f"quote:{row.level_id}",
                marker=Marker.NOT_VERIFIED.value, owner=ESTIMATOR, step=None, step_name="",
                blocks=False, blocks_now=False, due=row.expires, materiality=missing.UNKNOWN,
                why="; ".join(check.reasons), cite="7.8a Quote validity", default="",
            )
        )  # fmt: skip
    return found


def expiry_time(row: QuoteLevel) -> datetime | None:
    """The moment the quote expires: the end of its Expiration day in the bid's zone."""
    if row.expires is None:
        return None
    zone = ZoneInfo(row.bid.due_tz)
    return datetime.combine(row.expires + timedelta(days=1), time(0), zone)


def _estimators(bid: Bid) -> list[User]:
    ids = {
        bid.created_by_id,
        *BidTeamMember.objects.filter(bid=bid).values_list("user_id", flat=True),
    }
    people = User.objects.filter(pk__in=ids).order_by("pk")
    return [user for user in people if steps._may_act(bid, str(user.pk), ESTIMATOR)]


def _text(row: QuoteLevel, point: str, check: Validity, due: datetime) -> str:
    who = f" from {row.bidder}" if row.bidder else ""
    return (
        f"{deadlines.POINT_WORDS[point]}: quote {row.level_id}{who} on bid {row.bid.bid_no} "
        f"{row.bid.name} expires {deadlines._local(due, row.bid.due_tz)}. "
        + "; ".join(check.reasons)
        + "."
    )


def _make(
    row: QuoteLevel, point: str, to: User, due: datetime, check: Validity
) -> DeadlineNotice | None:
    if not home.reaches(row.bid, to):  # B82b2 (11.2a)
        return None
    keys = {"bid": row.bid, "event_id": f"quote:{row.level_id}", "point": point, "recipient": to}
    if DeadlineNotice.objects.filter(**keys, due_at=due).exists():
        return None
    notice = DeadlineNotice(**keys, due_at=due, due_tz=row.bid.due_tz, not_verified=False,
                            text=_text(row, point, check, due))  # fmt: skip
    try:
        with transaction.atomic():
            notice.save()
    except IntegrityError:  # another run made it first
        return None
    notice.email = deadlines._email(notice)
    notice.save(update_fields=["email"])
    return notice


def run(now: datetime | None = None) -> list[DeadlineNotice]:
    """Notify the estimators of each flagged quote at the latest passed point (24 hours,
    1 hour) before it expires; nothing twice. Returns the new notices."""
    now = now or timezone.now()
    made: list[DeadlineNotice | None] = []
    rows = QuoteLevel.objects.filter(bid__status__in=OPEN, expires__isnull=False)
    with audit_context(person="", source="system", reason="quote validity notification (7.8a)"):
        for row in rows.select_related("bid").order_by("bid__bid_no", "level_id"):
            due = expiry_time(row)
            if due is None or now >= due:
                continue
            check = validity(row, timezone.localtime(now, ZoneInfo(row.bid.due_tz)).date())
            points = ((deadlines.DAY, due - timedelta(hours=24)),
                      (deadlines.HOUR, due - timedelta(hours=1)))  # fmt: skip
            passed = [point for point, at in points if at <= now]
            if not check.flagged or not passed:
                continue
            for person in _estimators(row.bid):
                made.append(_make(row, passed[-1], person, due, check))
    return [notice for notice in made if notice is not None]


def load() -> None:
    """Called from apps.py: flagged quotes among the estimate's open items."""
    missing.register_entries("quote-validity", entries)
