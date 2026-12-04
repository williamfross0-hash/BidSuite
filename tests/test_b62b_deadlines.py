"""B62b: deadline notifications (design 11.6 "Deadline notifications", 11.2a Notifications,
7.4c T3). SAMPLE bids, people and calendar events only."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from io import StringIO
from zoneinfo import ZoneInfo

import pytest
from django.core import mail
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team

from app.core import installsettings
from app.core.contracts import Role
from app.core.models import ChangeLog, User
from app.estimating import deadlines
from app.estimating.models import Bid, BidDeleteRefused, CalendarEvent, DeadlineNotice
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db

TZ = "America/Denver"
DUE = datetime(2027, 3, 10, 14, 0)  # SAMPLE: 14:00 in Denver = 21:00 UTC (MST)


def _event(bid: Bid, owner: User | None, lead: Tracked, event_id: str = "E-01") -> CalendarEvent:
    row = CalendarEvent(bid=bid, event_id=event_id, event="Questions Due", due_tz=TZ,
                        due_date=DUE.date(), due_time=DUE.time(), owner=owner,
                        created_by=owner or bid.created_by)  # fmt: skip
    row.lead_days = lead  # type: ignore[assignment]
    row.save()
    return row


def _smtp_on() -> None:
    admin, _ = _account("b62b-admin", role=Role.ADMINISTRATOR)
    installsettings.save_email(admin, "smtp.example.test", "25", "bids@example.test", "SAMPLE")


def _utc(local: datetime) -> datetime:
    return local.replace(tzinfo=ZoneInfo(TZ)).astimezone(UTC)


def test_at_e20_deadline_notifications(team: Team) -> None:
    """AT-E20: a T3 event notifies its owner at lead_days before, 24 hours before and
    1 hour before, in the bid's time zone, in-app, and by email when SMTP is set."""
    bid = _bid(team, "SAMPLE-B62B-1")
    owner = team.estimator
    owner.email = "estimator@example.test"
    owner.save()
    event = _event(bid, owner, Tracked(Decimal(3), Marker.NONE))
    due = _utc(DUE)

    # Points in the event's zone: 3 calendar days back at 14:00 Denver, then 24 h, 1 h.
    found = {p.point: p.at for p in deadlines.points(event)}
    assert found == {
        "lead_days": _utc(datetime(2027, 3, 7, 14, 0)),
        "24 hours": due - timedelta(hours=24),
        "1 hour": due - timedelta(hours=1),
    }

    # Before the lead point: nothing. No SMTP yet: in-app only, marked "No email".
    assert deadlines.run(due - timedelta(days=4)) == []
    first = deadlines.run(_utc(datetime(2027, 3, 7, 14, 0)))
    assert [(n.point, n.recipient_id, n.email) for n in first] == [
        ("lead_days", owner.pk, "No email")
    ]
    assert mail.outbox == []
    assert "2027-03-10 14:00 America/Denver" in first[0].text  # the bid's time zone
    assert deadlines.run(_utc(datetime(2027, 3, 7, 15, 0))) == []  # rerun: nothing twice

    _smtp_on()
    day = deadlines.run(due - timedelta(hours=23))
    assert [(n.point, n.email) for n in day] == [("24 hours", "sent")]
    hour = deadlines.run(due - timedelta(minutes=30))
    assert [(n.point, n.email) for n in hour] == [("1 hour", "sent")]
    assert [m.to for m in mail.outbox] == [["estimator@example.test"]] * 2
    assert mail.outbox[0].from_email == "bids@example.test"
    assert "1 hour left" in mail.outbox[1].subject
    assert deadlines.run(due + timedelta(minutes=1)) == []  # past due: nothing more

    # In-app: the Notifications page under Home and the count on My Bids.
    client = _client(owner, team.estimator_secret)
    home = client.get(reverse("home")).content.decode()
    assert 'id="notification-count"' in home and "Notifications (3 unread)" in home
    page = client.get(reverse("notifications")).content.decode()
    assert page.count('<li id="notice-') == 3 and "14:00 America/Denver" in page
    assert 'section id="help"' in page
    r = client.post(reverse("notifications"), {"notice": str(hour[0].notice_id)})
    assert r.status_code == 302 and deadlines.unread_count(owner) == 2

    # Always at once: the notice is made the moment its point passes, whatever setting.
    assert DeadlineNotice.objects.filter(recipient=owner).count() == 3
    assert ChangeLog.objects.filter(record_type="estimating.DeadlineNotice").exists()


def test_b62b_not_verified_lead_time_notifies_the_contracts_lead(team: Team) -> None:
    """11.6: a day count that is Not verified is shown so and notifies the Contracts Lead."""
    bid = _bid(team, "SAMPLE-B62B-2")
    nv = Tracked(Decimal(2), Marker.NOT_VERIFIED, source_ref="SAMPLE", as_of=date(2027, 1, 4))
    _event(bid, team.estimator, nv)
    made = deadlines.run(_utc(DUE) - timedelta(days=10))
    assert [(n.point, n.recipient_id, n.not_verified) for n in made] == [
        ("not verified", team.lead.pk, True)
    ]
    assert "(Not verified)" in made[0].text
    assert deadlines.run(_utc(DUE) - timedelta(days=9)) == []  # once
    lead_point = deadlines.run(_utc(datetime(2027, 3, 8, 14, 0)))
    assert [(n.point, n.not_verified) for n in lead_point] == [("lead_days", True)]
    page = _client(team.lead, team.lead_secret).get(reverse("notifications")).content.decode()
    assert "Not verified" in page and "please check it" in page


def test_b62b_unknowns_and_closed_bids_make_no_notice(team: Team) -> None:
    """Unknown lead time: 24 h and 1 h only. Blank time, completed events, closed bids: none."""
    bid = _bid(team, "SAMPLE-B62B-3")
    unknown = _event(bid, team.estimator, Tracked.unknown("SAMPLE"))
    assert [p.point for p in deadlines.points(unknown)] == ["24 hours", "1 hour"]
    no_time = _event(bid, team.estimator, Tracked(Decimal(1), Marker.NONE), "E-02")
    no_time.due_time = None
    no_time.save()
    assert deadlines.points(no_time) == []
    done = _event(bid, team.estimator, Tracked(Decimal(1), Marker.NONE), "E-03")
    done.completed_date = date(2027, 3, 1)
    done.save()
    made = deadlines.run(_utc(DUE) - timedelta(hours=2))
    assert [(n.event_id, n.point) for n in made] == [("E-01", "24 hours")]
    bid.status = BidStatus.NOT_AWARDED.value
    bid.save()
    assert deadlines.run(_utc(DUE) - timedelta(minutes=30)) == []


def test_b62b_moved_deadline_notifies_again_and_notices_are_kept(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B62B-4")
    event = _event(bid, team.estimator, Tracked.unknown("SAMPLE"))
    assert len(deadlines.run(_utc(DUE) - timedelta(hours=2))) == 1
    event.due_time = time(16, 0)
    event.save()
    again = deadlines.run(_utc(DUE) - timedelta(minutes=30))
    assert [n.point for n in again] == ["24 hours"]  # the new due time's latest point
    with pytest.raises(BidDeleteRefused):
        again[0].delete()


def test_b62b_command_and_page_access(team: Team) -> None:
    """The worker's command; a person sees and marks only their own notices."""
    bid = _bid(team, "SAMPLE-B62B-5")
    _event(bid, team.estimator, Tracked.unknown("SAMPLE"), "E-09")
    out = StringIO()
    call_command("send_deadline_notifications", stdout=out)
    assert "deadline notification(s) made" in out.getvalue()  # real clock: due in 2027
    notice = deadlines.run(_utc(DUE) - timedelta(minutes=5))[0]
    other = _client(team.lead, team.lead_secret)
    assert "notice-" not in other.get(reverse("notifications")).content.decode()
    assert (
        other.post(reverse("notifications"), {"notice": str(notice.notice_id)}).status_code == 404
    )
    assert other.post(reverse("notifications"), {"notice": "not-a-uuid"}).status_code == 404
    assert DeadlineNotice.objects.get(pk=notice.pk).read_at is None
    assert Client().get(reverse("notifications")).status_code == 302  # signed out
