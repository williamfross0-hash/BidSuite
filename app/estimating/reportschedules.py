"""Report schedules and scheduled email (block B62d; design 7.9b "Scheduling and email").

A Bid Manager schedules a report they can run: report, filters, format (Excel, PDF or both),
frequency (daily, weekly or monthly), time, time zone and recipients. Recipients must be
Users of this install who may see the report (management reports: the Bid Manager
designation, 4A); outside addresses are refused. Without the install SMTP server (4B) a
schedule cannot be turned on. run(now) (the worker's send_scheduled_reports command) makes
each recipient's copy with that recipient's permissions (reports.run_table as the
recipient), logs each copy as a report_run with its schedule and email result, and attaches
the files only when no bid in that copy is FCI, CUI or Export-controlled; otherwise the
email carries the report name, the run time and a link that needs sign-in. A schedule whose
owner loses the Bid Manager designation is paused at its next run.

TODO(design): 7.9b names no day for weekly or monthly: weekly runs on the weekday the
schedule was saved, monthly on the same day of the month (the last day in shorter months).
TODO(design): filters are stored as entered (A1's From/To stay fixed); no rolling period.
TODO(design): the sign-in link opens the Reports page with the same report and filters
(rebuilt for whoever signs in), at https://<first DJANGO_ALLOWED_HOSTS entry>; the site
address itself is a host answer in /etc/bidsuite, not in the database.
TODO(design): SMTP removed after a schedule was turned on: that time's run is skipped and
logged once, the schedule stays on. A late run sends once (the latest passed time), as B62b does.
"""

import calendar
import logging
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings as django_settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from app.core.audit import audit_context, record_download
from app.core.installsettings import email_settings
from app.core.models import User
from app.estimating import reports
from app.estimating.deadlines import _backend
from app.estimating.models import (
    SCHEDULE_FORMATS,
    SCHEDULE_FREQUENCIES,
    Bid,
    BidCategory,
    ReportRun,
    ReportSchedule,
)
from app.rules.categories import InformationCategory

log = logging.getLogger(__name__)
NO_ATTACH = frozenset(
    {InformationCategory.FCI, InformationCategory.CUI, InformationCategory.EXPORT_CONTROLLED}
)
FORMAT_WORDS = {"xlsx": "Excel", "pdf": "PDF", "both": "Excel and PDF"}
FREQUENCY_WORDS = {"daily": "Every day", "weekly": "Every week", "monthly": "Every month"}


class ScheduleRefused(Exception):
    """The schedule cannot be saved or turned on; the message says the fix."""


def _require_manager(user: User) -> None:
    if not reports.is_bid_manager(user):
        raise ScheduleRefused("Report schedules are for Users holding the Bid Manager designation.")


def _no_smtp() -> bool:
    return not email_settings().enabled


def _recipients(names: Iterable[str]) -> list[User]:
    found: list[User] = []
    for name in (n.strip() for n in names):
        if not name:
            continue
        user = User.objects.filter(username=name, is_active=True).first()
        if user is None:
            raise ScheduleRefused(
                f"{name} is not a User of this install. Recipients must be Users of this "
                "install; outside addresses are refused."
            )
        if not reports.is_bid_manager(user):
            raise ScheduleRefused(
                f"{name} may not see management reports: choose Users holding the Bid "
                "Manager designation."
            )
        if user not in found:
            found.append(user)
    if not found:
        raise ScheduleRefused("Add at least one recipient (a User of this install).")
    return found


def create(
    owner: User,
    *,
    report: str,
    filters: Mapping[str, str],
    fmt: str,
    frequency: str,
    at: str,
    time_zone: str,
    recipients: Iterable[str],
    active: bool,
) -> ReportSchedule:
    """Save a schedule (7.9b); refused with the fix in plain words."""
    _require_manager(owner)
    if fmt not in SCHEDULE_FORMATS:
        raise ScheduleRefused("Choose Excel, PDF or both.")
    if frequency not in SCHEDULE_FREQUENCIES:
        raise ScheduleRefused("Choose every day, every week or every month.")
    try:
        clock = time.fromisoformat(at)
    except ValueError:
        raise ScheduleRefused("Enter the time as hours and minutes, for example 07:00.") from None
    try:
        ZoneInfo(time_zone)
    except ZoneInfoNotFoundError, ValueError:
        raise ScheduleRefused("Enter a time zone name, for example America/Denver.") from None
    if report not in reports.REPORTS:
        raise ScheduleRefused("Choose a report from the list.")
    try:  # "any report they can run": the filters must work for the owner
        reports.build(owner, report, filters, timezone.now())
    except reports.ReportRefused as refused:
        raise ScheduleRefused(str(refused)) from None
    people = _recipients(recipients)
    if active and _no_smtp():
        raise ScheduleRefused(
            "Email is not set up (install SMTP server, 4B), so a schedule cannot be turned "
            "on. Save it turned off, or ask an Administrator to set the SMTP server."
        )
    used = {k: filters.get(k, "") for k in reports.REPORTS[report].filters}
    with transaction.atomic(), audit_context(person=str(owner.pk), source="user"):
        schedule = ReportSchedule.objects.create(
            owner=owner,
            report=report,
            filters=used,
            format=fmt,
            frequency=frequency,
            time=clock,
            time_zone=time_zone,
            active=active,
        )
        schedule.recipients.set(people)
    return schedule


def schedules_for(user: User) -> list[ReportSchedule]:
    return list(ReportSchedule.objects.filter(owner=user).order_by("created_at"))


def get(user: User, schedule_id: str) -> ReportSchedule | None:
    """The person's own schedule, or None."""
    return ReportSchedule.objects.filter(owner=user, schedule_id=schedule_id).first()


def set_active(user: User, schedule: ReportSchedule, on: bool) -> ReportSchedule:
    """Turn a schedule on or off; on needs the Bid Manager designation and SMTP."""
    _require_manager(user)
    if schedule.owner_id != user.pk:
        raise ScheduleRefused("Only the schedule's owner can turn it on or off.")
    if on and _no_smtp():
        raise ScheduleRefused(
            "Email is not set up (install SMTP server, 4B), so a schedule cannot be turned on."
        )
    with audit_context(person=str(user.pk), source="user"):
        schedule.active = on
        schedule.save(update_fields=["active"])
    return schedule


def _day_in(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def last_slot(schedule: ReportSchedule, now: datetime) -> datetime:
    """The latest scheduled time at or before now, in the schedule's time zone."""
    tz = ZoneInfo(schedule.time_zone)
    local = now.astimezone(tz)
    anchor = schedule.created_at.astimezone(tz).date()
    day = local.date()
    if schedule.frequency == "weekly":
        day -= timedelta(days=(day.weekday() - anchor.weekday()) % 7)
    elif schedule.frequency == "monthly":
        day = _day_in(day.year, day.month, anchor.day)

    def at(d: date) -> datetime:
        return datetime.combine(d, schedule.time, tzinfo=tz)

    if at(day) <= local:
        return at(day)
    if schedule.frequency == "daily":
        return at(day - timedelta(days=1))
    if schedule.frequency == "weekly":
        return at(day - timedelta(days=7))
    prev = day.replace(day=1) - timedelta(days=1)
    return at(_day_in(prev.year, prev.month, anchor.day))


def _no_attachment(bids: Iterable[Bid]) -> bool:
    ids = [b.bid_id for b in bids]
    cats = BidCategory.objects.filter(bid_id__in=ids).values_list("category", flat=True)
    return any(c in {n.value for n in NO_ATTACH} for c in cats)


def link(schedule: ReportSchedule, fmt: str) -> str:
    host = (django_settings.ALLOWED_HOSTS or ["localhost"])[0]
    query = urlencode({"report": schedule.report, "format": fmt, **schedule.filters})
    return f"https://{host}{reverse('reports')}?{query}"


def _send(schedule: ReportSchedule, to: User, now: datetime) -> list[ReportRun]:
    """One recipient's copy (their permissions), logged, then emailed."""
    fmts = ("xlsx", "pdf") if schedule.format == "both" else (schedule.format,)
    made: list[ReportRun] = []
    files: list[tuple[str, bytes, str]] = []
    bids: list[Bid] = []
    for fmt in fmts:
        row, data, name, table = reports.run_table(
            to, schedule.report, fmt, schedule.filters, now, schedule
        )
        made.append(row)
        files.append((name, data, reports.CONTENT_TYPES[fmt]))
        bids.extend(table.bids)
    name = reports.REPORTS[schedule.report].name
    when = now.astimezone(ZoneInfo(schedule.time_zone)).strftime("%d %b %Y %H:%M %Z")
    body = f"Report: {name} ({schedule.report})\nRun at: {when}\n"
    attach = not _no_attachment(bids)
    if attach:
        body += "The report is attached."
    else:
        body += (
            "This copy holds a bid marked FCI, CUI or Export-controlled, so the file is not "
            "attached. Sign in to open the report:\n" + "\n".join(link(schedule, f) for f in fmts)
        )
    smtp = email_settings()
    if not to.email:
        result = "no address"
    else:
        message = EmailMessage(f"BidSuite report: {name}", body, smtp.outbound_address, [to.email])
        for f in files if attach else []:
            message.attach(*f)
        try:
            _backend(smtp.server, smtp.port).send_messages([message])
            result = "sent" if attach else "sent (sign-in link)"
        except OSError as error:  # smtplib errors are OSErrors; the run stays logged
            log.warning("report schedule %s email failed: %s", schedule.schedule_id, error)
            result = f"failed: {type(error).__name__}"
    for row in made:
        row.email = result
        row.save(update_fields=["email"])
    return made


def _skip(schedule: ReportSchedule, person: object, why: str) -> None:
    record_download(
        person,
        f"report-schedule:{schedule.schedule_id}",
        allowed=False,
        detail={"report": schedule.report, "reason": why},
    )


def run(now: datetime | None = None) -> list[ReportRun]:
    """Send every active schedule whose time has come (7.9b); returns the logged copies."""
    now = now or timezone.now()
    made: list[ReportRun] = []
    with audit_context(person="", source="system", reason="scheduled report (7.9b)"):
        for schedule in ReportSchedule.objects.filter(active=True).order_by("created_at"):
            if last_slot(schedule, now) <= (schedule.last_run or schedule.created_at):
                continue
            if not reports.is_bid_manager(schedule.owner):
                schedule.active = False  # 7.9b: the owner lost Bid Manager: paused
                schedule.save(update_fields=["active"])
                _skip(schedule, schedule.owner_id, "paused: owner lost the Bid Manager designation")
                continue
            if _no_smtp():
                _skip(schedule, schedule.owner_id, "skipped: email is not set up (4B)")
            else:
                for to in schedule.recipients.order_by("username"):
                    if not reports.is_bid_manager(to) or not to.is_active:
                        _skip(schedule, to.pk, "recipient may not see management reports")
                        continue
                    made.extend(_send(schedule, to, now))
            schedule.last_run = now
            schedule.save(update_fields=["last_run"])
    return made
