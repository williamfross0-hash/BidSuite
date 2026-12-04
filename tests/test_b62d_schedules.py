"""Block B62d: report schedules and scheduled email (design 7.9b "Scheduling and email").
SAMPLE data only."""

from datetime import UTC, datetime, timedelta
from io import StringIO

import pytest
from django.core import mail
from django.core.management import call_command
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b62b_deadlines import _smtp_on
from test_b62c_reports import PERIOD, _cui, _manager

from app.core.access import revoke_designation
from app.core.contracts import Designation
from app.core.models import DesignationGrant, DownloadLog, User
from app.estimating import reports, reportschedules
from app.estimating.models import BidCategory, BidDeleteRefused, ReportSchedule
from app.exports.xlsx import read_workbook
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db

SAVED = datetime(2027, 2, 14, 15, 0, tzinfo=UTC)  # SAMPLE time the schedule was saved
SLOT = datetime(2027, 2, 15, 14, 0, tzinfo=UTC)  # 07:00 America/Denver (MST) the next day


def _schedule(owner: User, *names: str, active: bool = True, **kw: str) -> ReportSchedule:
    args = {"fmt": "both", "frequency": "daily", "at": "07:00", "time_zone": "America/Denver"}
    args.update(kw)
    made = reportschedules.create(
        owner, report="A1", filters=PERIOD, recipients=names, active=active, **args
    )
    made.created_at = SAVED
    made.save(update_fields=["created_at"])
    return made


def _mailed(team: Team) -> tuple[User, User, User]:
    """SAMPLE owner and two recipients: team.manager is on every _bid team (CUI included),
    the outsider Bid Manager is on none."""
    owner, _ = _manager(team, "b62d-owner")
    outsider, _ = _manager(team, "b62d-outsider")
    for person, address in ((team.manager, "manager"), (outsider, "outsider")):
        person.email = f"{address}@example.test"
        person.save()
    return owner, team.manager, outsider


def test_at_rp4_scheduled_email(team: Team) -> None:
    """AT-RP4: a schedule sends on time to Users of the install only, each copy holding only
    the bids that recipient may see; the file is attached only when no bid is FCI, CUI or
    export-controlled, otherwise a sign-in link is sent; without SMTP a schedule cannot be
    turned on."""
    plain = _bid(team, "SAMPLE-B62D-PLAIN")
    cui = _cui(team, "SAMPLE-B62D-CUI")
    owner, member, outsider = _mailed(team)

    # Users of the install only: an outside address, an unknown name and a User without
    # Bid Manager are refused.
    for bad in ("someone@outside.example", "no-such-user", team.estimator.username):
        with pytest.raises(reportschedules.ScheduleRefused, match="Users? of this install|Bid"):
            _schedule(owner, bad, active=False)
    # Without SMTP a schedule cannot be turned on (saved off is fine).
    with pytest.raises(reportschedules.ScheduleRefused, match="cannot be turned on"):
        _schedule(owner, member.username)
    schedule = _schedule(owner, member.username, outsider.username, active=False)
    with pytest.raises(reportschedules.ScheduleRefused, match="cannot be turned on"):
        reportschedules.set_active(owner, schedule, True)
    assert not ReportSchedule.objects.get().active
    _smtp_on()
    reportschedules.set_active(owner, schedule, True)

    # On time: nothing before 07:00 Denver, everything at it, never twice.
    assert reportschedules.run(SLOT - timedelta(minutes=1)) == []
    made = reportschedules.run(SLOT)
    assert len(made) == 4 and len(mail.outbox) == 2  # two recipients × Excel and PDF
    assert {(r.user_id, r.format) for r in made} == {
        (p.pk, f) for p in (member, outsider) for f in ("xlsx", "pdf")
    }
    assert all(r.schedule_id == schedule.schedule_id and r.at == SLOT for r in made)
    assert all(DownloadLog.objects.filter(file_ref=f"report:A1:{r.run_id}").exists() for r in made)
    sent = {m.to[0]: m for m in mail.outbox}
    assert all(m.from_email == "bids@example.test" for m in mail.outbox)

    # The outsider's copy: no CUI bid, one restricted bid, the files attached.
    out = sent["outsider@example.test"]
    assert [a[0].rsplit(".", 1)[1] for a in out.attachments] == ["xlsx", "pdf"]
    book = read_workbook(out.attachments[0][1])
    rows = book.sheets[0].rows
    assert [r[0] for r in rows] == [plain.bid_no] and cui.bid_no not in repr(book)
    assert ("Restricted bids", "1") in book.sheets[1].rows
    assert {r.email for r in made if r.user_id == outsider.pk} == {"sent"}

    # The team member's copy holds the CUI bid: no file, a sign-in link instead.
    inside = sent["manager@example.test"]
    assert inside.attachments == []
    assert "Bid log (A1)" in inside.body and "Run at: 15 Feb 2027 07:00 MST" in inside.body
    assert "https://testserver/reports/?report=A1&format=xlsx&from=2027-03-01" in inside.body
    assert {r.email for r in made if r.user_id == member.pk} == {"sent (sign-in link)"}
    assert cui.bid_no in repr(reports.build(member, "A1", PERIOD, SLOT).rows)

    assert reportschedules.run(SLOT + timedelta(minutes=30)) == []
    assert ReportSchedule.objects.get().last_run == SLOT

    # An FCI bid in the outsider's copy: next day, a link instead of the files.
    BidCategory.objects.create(bid=plain, category=InformationCategory.FCI, created_by=owner)
    mail.outbox.clear()
    out_call = StringIO()
    call_command("send_scheduled_reports", stdout=out_call)  # real clock: not due → 0
    assert out_call.getvalue().startswith("0 ")
    later = reportschedules.run(SLOT + timedelta(days=1, minutes=5))
    assert len(later) == 4
    assert all(m.attachments == [] and "Sign in" in m.body for m in mail.outbox)

    # A recipient who lost Bid Manager gets nothing (logged); the owner losing it pauses.
    grant = DesignationGrant.objects.get(user=outsider, designation=Designation.BID_MANAGER)
    revoke_designation(team.admin, grant)
    mail.outbox.clear()
    third = reportschedules.run(SLOT + timedelta(days=2))
    assert {r.user_id for r in third} == {member.pk} and len(mail.outbox) == 1
    assert DownloadLog.objects.filter(
        file_ref=f"report-schedule:{schedule.schedule_id}", person=str(outsider.pk)
    ).exists()
    grant = DesignationGrant.objects.get(user=owner, designation=Designation.BID_MANAGER)
    revoke_designation(team.admin, grant)
    assert reportschedules.run(SLOT + timedelta(days=3)) == []
    assert not ReportSchedule.objects.get().active
    with pytest.raises(BidDeleteRefused):
        schedule.delete()


def test_at_rp1_report_schedule_access(team: Team) -> None:
    """AT-RP1: a User without the Bid Manager designation cannot open a report schedule; a
    Bid Manager can (their own schedules)."""
    owner, secret = _manager(team, "b62d-owner")
    other, other_secret = _manager(team, "b62d-other")
    _smtp_on()
    client = _client(owner, secret)
    page = client.get(reverse("report_schedules"))
    assert page.status_code == 200 and "No schedules yet" in page.content.decode()
    assert 'id="schedules-link"' in client.get(reverse("reports")).content.decode()
    form = {"report": "A3", "window": "30", "format": "pdf", "frequency": "weekly",
            "time": "06:30", "time_zone": "America/Denver", "active": "on",
            "recipients": f"{owner.username}, {other.username}"}  # fmt: skip
    refused = client.post(reverse("report_schedules"), {**form, "recipients": "x@outside.test"})
    assert (
        refused.status_code == 400 and "outside addresses are refused" in refused.content.decode()
    )
    r = client.post(reverse("report_schedules"), form)
    schedule = ReportSchedule.objects.get()
    assert r.status_code == 302 and r["Location"] == reverse(
        "report_schedule", args=[schedule.schedule_id]
    )
    assert schedule.active and schedule.filters == {"window": "30"}
    assert {u.pk for u in schedule.recipients.all()} == {owner.pk, other.pk}
    opened = client.get(reverse("report_schedule", args=[schedule.schedule_id]))
    assert opened.status_code == 200 and "Turn off" in opened.content.decode()
    client.post(reverse("report_schedule", args=[schedule.schedule_id]), {})
    assert not ReportSchedule.objects.get().active

    for user, sec in ((team.estimator, team.estimator_secret), (team.lead, team.lead_secret)):
        c = _client(user, sec)
        assert c.get(reverse("report_schedules")).status_code == 403
        assert c.post(reverse("report_schedules"), form).status_code == 403
        url = reverse("report_schedule", args=[schedule.schedule_id])
        assert c.get(url).status_code == 403
        assert c.post(url, {"active": "on"}).status_code == 403
    # Another Bid Manager cannot open someone else's schedule.
    url = reverse("report_schedule", args=[schedule.schedule_id])
    assert _client(other, other_secret).get(url).status_code == 404
    assert ReportSchedule.objects.count() == 1 and not ReportSchedule.objects.get().active


def test_b62d_slots() -> None:
    """Weekly runs on the saved weekday, monthly on the saved day (last day if shorter)."""
    s = ReportSchedule(frequency="weekly", time=datetime(2027, 1, 1, 7).time(),
                       time_zone="UTC", created_at=datetime(2027, 1, 6, 9, tzinfo=UTC))  # fmt: skip
    assert reportschedules.last_slot(s, datetime(2027, 1, 12, 9, tzinfo=UTC)).day == 6
    assert reportschedules.last_slot(s, datetime(2027, 1, 13, 8, tzinfo=UTC)).day == 13
    s.frequency, s.created_at = "monthly", datetime(2027, 1, 31, 6, tzinfo=UTC)
    assert reportschedules.last_slot(s, datetime(2027, 3, 1, 9, tzinfo=UTC)).date().isoformat() == (
        "2027-02-28"
    )
    assert reportschedules.last_slot(s, datetime(2027, 3, 31, 6, tzinfo=UTC)).month == 2
