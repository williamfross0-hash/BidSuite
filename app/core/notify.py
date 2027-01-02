"""Notifications and the daily digest (block B83d1; design 11.2a "Notifications", 6.3
user_preference, 11.6 "Deadline notifications"; AT-UI9).

Each person chooses how notifications arrive (user_preference.notify_mode): At once, or a
Daily digest at their digest time in their time zone. The default is one daily digest.
Deadline notices (11.6) are deadline_notice rows made by the worker and always arrive at
once (app/estimating/deadlines.py); a notification for an item waiting on the person
(kind "Waiting on you") also arrives at once, whatever the mode. Only an Ordinary
notification waits for the digest.

notify() makes a notification; run(now) (called by the worker's command
send_deadline_notifications) delivers every Ordinary notification that is due: at once for
a person who chose At once, otherwise all that were made before the person's latest digest
time, together, as one digest (one email when SMTP is set). "Arrives" = delivered_at is set:
only then is it listed on the Notifications page (and emailed).

TODO(design): 11.2a names no event that makes an Ordinary notification; notify() is the
service for the blocks that add them. 6.3 names no table for them (core.Notification).
TODO(design): no default digest time or time zone is stated: 07:00 UTC (models).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo, available_timezones

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.core.mail import EmailMessage
from django.core.mail.backends.base import BaseEmailBackend
from django.db import IntegrityError, transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.installsettings import email_settings, mail_backend
from app.core.models import Notification, User, UserPreference

log = logging.getLogger("bidsuite.notifications")

AT_ONCE, DIGEST = "At once", "Daily digest"
MODES = (AT_ONCE, DIGEST)  # 6.3 notification mode; 11.2a: the default is the daily digest
SPACINGS = ("Compact", "Comfortable")  # 6.3 grid spacing
ORDINARY, WAITING = "Ordinary", "Waiting on you"

# 11.2a "Errors that say the fix": what is wrong and what to enter, per field.
FIXES = {
    "grid_spacing": "Grid spacing must be Compact or Comfortable: choose one.",
    "notify_mode": "Choose how notifications arrive: At once or Daily digest.",
    "digest_time": "Digest time must be a time of day in 24-hour form, for example 07:00.",
    "digest_tz": "Time zone must be a name from the list, for example America/New_York.",
}


class SettingsRefused(Exception):
    """One or more choices on Your settings were refused; errors = {field: the fix}."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(errors.values()))
        self.errors = errors


def time_zones() -> list[str]:
    return sorted(available_timezones())


def preference(user: AbstractBaseUser | AnonymousUser) -> UserPreference:
    """The person's user_preference row, or an unsaved one holding the defaults."""
    if user.is_authenticated:
        found = UserPreference.objects.filter(user_id=user.pk).first()
        if found is not None:
            return found
        return UserPreference(user_id=user.pk)
    return UserPreference()


def _time(text: str) -> time | None:
    try:
        return time.fromisoformat(text.strip())
    except ValueError:
        return None


def save_settings(user: AbstractBaseUser | AnonymousUser, values: dict[str, str]) -> None:
    """Keep the person's grid spacing and notification choices (a logged write). Only the
    fields given are changed; each refused field gets its fix (SettingsRefused)."""
    if not user.is_authenticated:
        raise SettingsRefused({"notify_mode": "Sign in first."})
    errors: dict[str, str] = {}
    clean: dict[str, object] = {}
    for field, raw in values.items():
        if field == "grid_spacing" and raw in SPACINGS:
            clean[field] = raw
        elif field == "notify_mode" and raw in MODES:
            clean[field] = raw
        elif field == "digest_time" and (when := _time(raw)) is not None:
            clean[field] = when.replace(second=0, microsecond=0, tzinfo=None)
        elif field == "digest_tz" and raw in available_timezones():
            clean[field] = raw
        else:
            errors[field] = FIXES[field]
    if errors:
        raise SettingsRefused(errors)
    with transaction.atomic():
        pref, _ = UserPreference.objects.select_for_update().get_or_create(user_id=user.pk)
        changed = [f for f, v in clean.items() if getattr(pref, f) != v]
        for field in changed:
            setattr(pref, field, clean[field])
        if changed:
            pref.save()


def spacing_of(user: AbstractBaseUser | AnonymousUser) -> str:
    return preference(user).grid_spacing


def notify(
    recipient: User,
    text: str,
    *,
    kind: str = ORDINARY,
    link: str = "",
    bid_id: UUID | None = None,
    key: str = "",
    now: datetime | None = None,
) -> Notification | None:
    """Make one notification. "Waiting on you", and anything for a person who chose At
    once, arrives now; an Ordinary one waits for the person's daily digest. With a key the
    notification is made once per person (None when it was made before)."""
    if kind not in (ORDINARY, WAITING):
        raise ValueError(f"unknown notification kind {kind!r}")
    if link and (not link.startswith("/") or link.startswith("//")):
        raise ValueError("a notification links only to a page of BidSuite (a path)")
    now = now or timezone.now()
    if key and Notification.objects.filter(recipient=recipient, key=key).exists():
        return None
    row = Notification(
        recipient=recipient,
        kind=kind,
        key=key,
        text=text,
        link=link,
        bid_id=bid_id,
        created_at=now,
    )
    at_once = kind == WAITING or preference(recipient).notify_mode == AT_ONCE
    with audit_context(person="", source="system", reason="notification (11.2a)"):
        try:
            with transaction.atomic():
                row.save()
        except IntegrityError:  # another run made it first
            return None
        if at_once:
            _deliver([row], now, digest=None)
    return row


def latest_digest(pref: UserPreference, now: datetime) -> datetime:
    """The person's latest digest time at or before `now`, in their time zone."""
    zone = ZoneInfo(pref.digest_tz)
    local = now.astimezone(zone)
    moment = datetime.combine(local.date(), pref.digest_time, zone)
    if moment > local:
        moment = datetime.combine(local.date() - timedelta(days=1), pref.digest_time, zone)
    return moment


def run(now: datetime | None = None) -> list[Notification]:
    """Deliver every Ordinary notification that is due at `now`; returns them."""
    now = now or timezone.now()
    waiting: dict[int, list[Notification]] = defaultdict(list)
    rows = Notification.objects.filter(delivered_at__isnull=True).select_related("recipient")
    for row in rows.order_by("created_at"):
        waiting[row.recipient_id].append(row)
    delivered: list[Notification] = []
    with audit_context(person="", source="system", reason="notification digest (11.2a)"):
        for pending in waiting.values():
            pref = preference(pending[0].recipient)
            if pref.notify_mode == AT_ONCE:  # a person who switched to At once
                delivered += _deliver(pending, now, digest=None)
                continue
            moment = latest_digest(pref, now)
            due = [row for row in pending if row.created_at <= moment]
            if due:
                delivered += _deliver(due, now, digest=moment)
    return delivered


def _deliver(
    rows: list[Notification], now: datetime, *, digest: datetime | None
) -> list[Notification]:
    """Mark the rows arrived (one digest when `digest` is its local time) and email them:
    one email per row at once, one email for the whole digest."""
    result = _email(rows, digest)
    for row in rows:
        row.delivered_at = now
        row.digest = None if digest is None else digest.date()
        row.email = result
        row.save(update_fields=["delivered_at", "digest", "email"])
    return rows


def _backend(server: str, port: int | None) -> BaseEmailBackend:
    """The configured mail backend with the install's SMTP settings (4B; B89: security, user
    name and password too). server and port are those of email_settings(), already read."""
    del server, port
    return mail_backend("notifications")


def _email(rows: list[Notification], digest: datetime | None) -> str:
    """Email the notification(s) when SMTP is set (4B); returns what happened."""
    smtp = email_settings()
    if not smtp.enabled:
        return "No email"
    to = rows[0].recipient
    if not to.email:
        return "no address"
    if digest is None:
        subject, body = "BidSuite notification", rows[0].text
    else:
        subject = f"BidSuite daily digest: {len(rows)} notification(s)"
        body = "\n".join(f"- {row.text}" for row in rows)
    message = EmailMessage(subject, body, smtp.outbound_address, [to.email])
    try:
        _backend(smtp.server, smtp.port).send_messages([message])
    except OSError as error:  # smtplib errors are OSErrors; the in-app notification stays
        log.warning("notification email to %s failed: %s", to.pk, error)
        return f"failed: {type(error).__name__}"
    return "sent"


def notifications(user: User) -> list[Notification]:
    """The person's notifications that have arrived, unread first, newest first."""
    rows = Notification.objects.filter(recipient=user, delivered_at__isnull=False)
    return sorted(rows, key=lambda n: (n.read_at is not None, -n.created_at.timestamp()))


def settle(user: User, waiting: set[str], now: datetime | None = None) -> int:
    """BS-120: a "Waiting on you" notice stops counting as new once its item no longer waits on
    the person (waiting = the keys that still do), whoever dealt with it. It stays listed.

    TODO(design): 11.2a does not say what a dealt-with notice shows; it is marked read."""
    rows = Notification.objects.filter(recipient=user, kind=WAITING, read_at__isnull=True)
    done = [row for row in rows.exclude(key__in=waiting)]
    with audit_context(person="", source="system", reason="no longer waiting (11.2a)"):
        for row in done:
            row.read_at = now or timezone.now()
            row.save(update_fields=["read_at"])
    return len(done)


def unread_count(user: User) -> int:
    return Notification.objects.filter(
        recipient=user, delivered_at__isnull=False, read_at__isnull=True
    ).count()


def pending_count(user: User) -> int:
    """Ordinary notifications that wait for the person's next digest."""
    return Notification.objects.filter(recipient=user, delivered_at__isnull=True).count()


def next_digest(user: User) -> str:
    pref = preference(user)
    return f"{pref.digest_time:%H:%M} {pref.digest_tz}"


def mark_read(user: User, notification_id: str) -> bool:
    """Mark one of the person's own arrived notifications as read; False otherwise."""
    try:
        key = UUID(notification_id)
    except ValueError:
        return False
    row = Notification.objects.filter(
        recipient=user, notification_id=key, delivered_at__isnull=False
    ).first()
    if row is None:
        return False
    if row.read_at is None:
        with audit_context(person=str(user.pk), source="user"):
            row.read_at = timezone.now()
            row.save(update_fields=["read_at"])
    return True
