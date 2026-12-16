"""Deadline notifications (block B62b; design 11.6 "Deadline notifications", 11.2a
Notifications, 7.4c T3).

Every T3 calendar event notifies its owner at lead_days before, 24 hours before and
1 hour before its due time, in the event's time zone (T3 due_tz), in-app and by email
when SMTP is set (4B, B15d2 email_settings), always at once: no person's notification
setting delays a deadline notice (11.2a). A lead time whose marker is Not verified is
shown as Not verified and notifies the bid's Contracts Lead.

run(now) is called by the worker's command send_deadline_notifications. Each (bid,
event, point, person, due time) is made once, so reruns send nothing twice.

TODO(design): 11.6 step 10 deadlines (protest, mistake claim, withdrawal, bid validity):
no step 10 deadline records exist yet; only T3 events notify.
TODO(design): a blank due date or due time makes the due time Unknown: no notice. A blank
owner: no owner notice. Events with a Completed Date and bids not HOLD/READY/SUBMITTED
(B62a "open") are not notified.
TODO(design): 11.6 "notifies the Contracts Lead": read as one notice at once per event and
due time, to each person designated Contracts Lead on the bid team.
TODO(design): a late run sends only the latest point passed, not every earlier one.
TODO(design): 7.3a.5 "No notice yet" deadline reminder: no deadline or interval is named.
TODO(design): how the worker runs the command on a schedule (deploy/) is not built.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from django.conf import settings as django_settings
from django.core.mail import EmailMessage
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.backends.smtp import EmailBackend as SmtpBackend
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.installsettings import email_settings
from app.core.models import User
from app.estimating import steps
from app.estimating.home import OPEN, reaches
from app.estimating.models import BidTeamMember, CalendarEvent, DeadlineNotice
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

log = logging.getLogger("bidsuite.notifications")

LEAD, DAY, HOUR, NOT_VERIFIED = "lead_days", "24 hours", "1 hour", "not verified"
POINT_WORDS = {
    LEAD: "Lead time reached",
    DAY: "24 hours left",
    HOUR: "1 hour left",
    NOT_VERIFIED: "Lead time Not verified – please check it",
}


@dataclass(frozen=True)
class Point:
    """One notification point before an event's due time (both aware datetimes)."""

    point: str
    at: datetime
    due: datetime


def _lead(event: CalendarEvent) -> Tracked:
    lead: Tracked = getattr(event, "lead_days")  # noqa: B009 (TrackedField property)
    return lead


def due_time(event: CalendarEvent) -> datetime | None:
    """The event's due time in its own zone, or None (Unknown) without a date and time."""
    if event.due_date is None or event.due_time is None:
        return None
    return datetime.combine(event.due_date, event.due_time, ZoneInfo(event.due_tz))


def points(event: CalendarEvent) -> list[Point]:
    """The 11.6 points for one event. lead_days counts calendar days back in the event's
    zone (same clock time); 24 hours and 1 hour are elapsed time. A lead time that is
    Unknown or Not applicable gives no lead_days point."""
    due = due_time(event)
    if due is None:
        return []
    found = []
    lead = _lead(event)
    if lead.value is not None and lead.marker in (Marker.NONE, Marker.NOT_VERIFIED):
        back = date.fromordinal(due.date().toordinal() - int(lead.value))
        found.append(Point(LEAD, datetime.combine(back, due.timetz()), due))
    found.append(Point(DAY, due - timedelta(hours=24), due))
    found.append(Point(HOUR, due - timedelta(hours=1), due))
    return found


def _local(at: datetime, tz: str) -> str:
    return at.astimezone(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M") + f" {tz}"


def _text(event: CalendarEvent, point: str, due: datetime) -> str:
    lead = _lead(event)
    days = "Unknown" if lead.value is None else f"{int(lead.value)} day(s)"
    if lead.marker is Marker.NOT_VERIFIED:
        days += " (Not verified)"
    return (
        f"{POINT_WORDS[point]}: {event.event} ({event.event_id}) on bid {event.bid.bid_no} "
        f"{event.bid.name} is due {_local(due, event.due_tz)}. Lead time: {days}."
    )


def _backend(server: str, port: int | None) -> BaseEmailBackend:
    """The configured mail backend; SMTP gets the install's server and port (4B). Created
    with an alias, as Django 6.1 mailers do (no host/port for test or console backends).
    TODO(design): 4B/7.9c state no SMTP TLS mode or authentication (B15d2)."""
    backend = import_string(django_settings.EMAIL_BACKEND)
    if issubclass(backend, SmtpBackend):
        return SmtpBackend(host=server, port=port, alias="deadline-notifications")
    made: BaseEmailBackend = backend(alias="deadline-notifications")
    return made


def _email(notice: DeadlineNotice) -> str:
    """Send the notice by email when SMTP is set (4B); returns what happened."""
    smtp = email_settings()
    if not smtp.enabled:
        return "No email"
    if not notice.recipient.email:
        return "no address"
    message = EmailMessage(
        f"BidSuite deadline: {POINT_WORDS[notice.point]}",
        notice.text,
        smtp.outbound_address,
        [notice.recipient.email],
    )
    try:
        _backend(smtp.server, smtp.port).send_messages([message])
    except OSError as error:  # smtplib errors are OSErrors; the in-app notice stays
        log.warning("deadline notice %s email failed: %s", notice.notice_id, error)
        return f"failed: {type(error).__name__}"
    return "sent"


def _make(event: CalendarEvent, point: str, to: User, due: datetime) -> DeadlineNotice | None:
    """Make one notice unless it was made before (the unique key), then email it."""
    if not reaches(event.bid, to):  # B82b2: a practice bid notifies its starter only
        return None
    keys = {"bid": event.bid, "event_id": event.event_id, "point": point, "recipient": to}
    if DeadlineNotice.objects.filter(**keys, due_at=due).exists():
        return None
    notice = DeadlineNotice(
        **keys,
        due_at=due,
        due_tz=event.due_tz,
        not_verified=_lead(event).marker is Marker.NOT_VERIFIED,
        text=_text(event, point, due),
    )
    try:
        with transaction.atomic():
            notice.save()
    except IntegrityError:  # another run made it first
        return None
    notice.email = _email(notice)
    notice.save(update_fields=["email"])
    return notice


def _contracts_leads(event: CalendarEvent) -> list[User]:
    """People on the bid team who may act as its Contracts Lead (steps._may_act, 11.6)."""
    bid = event.bid
    ids = {
        bid.created_by_id,
        *BidTeamMember.objects.filter(bid=bid).values_list("user_id", flat=True),
    }
    lead = Designation.CONTRACTS_LEAD.value
    return [
        user
        for user in User.objects.filter(pk__in=ids).order_by("pk")
        if steps._may_act(bid, str(user.pk), lead)
    ]


def run(now: datetime | None = None) -> list[DeadlineNotice]:
    """Make every notice due at `now` (in-app, then email); returns the new ones."""
    now = now or timezone.now()
    made: list[DeadlineNotice | None] = []
    events = CalendarEvent.objects.filter(
        bid__status__in=OPEN, completed_date__isnull=True
    ).select_related("bid", "owner")
    with audit_context(person="", source="system", reason="deadline notification (11.6)"):
        for event in events.order_by("bid__bid_no", "event_id"):
            found = points(event)
            if not found or now >= found[0].due:
                continue
            due = found[0].due
            if _lead(event).marker is Marker.NOT_VERIFIED:
                for lead in _contracts_leads(event):
                    made.append(_make(event, NOT_VERIFIED, lead, due))
            passed = [p for p in found if p.at <= now]
            if passed and event.owner is not None:
                latest = max(passed, key=lambda p: p.at)
                made.append(_make(event, latest.point, event.owner, due))
    return [notice for notice in made if notice is not None]


def notices(user: User) -> list[DeadlineNotice]:
    """The person's notices, unread first, newest first."""
    rows = DeadlineNotice.objects.filter(recipient=user).select_related("bid")
    return sorted(rows, key=lambda n: (n.read_at is not None, -n.created_at.timestamp()))


def unread_count(user: User) -> int:
    return DeadlineNotice.objects.filter(recipient=user, read_at__isnull=True).count()


def mark_read(user: User, notice_id: str) -> bool:
    """Mark one of the person's own notices as read; False if it is not theirs."""
    try:
        key = UUID(notice_id)
    except ValueError:
        return False
    notice = DeadlineNotice.objects.filter(recipient=user, notice_id=key).first()
    if notice is None:
        return False
    if notice.read_at is None:
        with audit_context(person=str(user.pk), source="user"):
            notice.read_at = timezone.now()
            notice.save(update_fields=["read_at"])
    return True


def local_due(notice: DeadlineNotice) -> str:
    return _local(notice.due_at, notice.due_tz)
