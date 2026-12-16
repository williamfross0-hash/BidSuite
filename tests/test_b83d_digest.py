"""B83d1: how notifications arrive (design 11.2a "Notifications", 6.3 user_preference,
11.6 "Deadline notifications"; AT-UI9), the grid spacing choice and the fixes shown next to
refused fields on Your settings. SAMPLE bids, people and notifications only; every time is a
fixed SAMPLE time in 2027 (never today), so a run that crosses midnight UTC is not affected.
"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from io import StringIO
from zoneinfo import ZoneInfo

import pytest
from django.core import mail
from django.core.management import call_command
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _accept, _bid
from test_b18a_steps import team as team
from test_b62b_deadlines import _event, _smtp_on

from app.core import notify
from app.core.models import ChangeLog, Notification, NotificationRefused, UserPreference
from app.estimating import deadlines, home, steps
from app.estimating.models import DeadlineNotice
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db

DENVER = ZoneInfo("America/Denver")


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    """A SAMPLE moment in March 2027, in UTC."""
    return datetime(2027, 3, day, hour, minute, tzinfo=UTC)


def test_at_ui9_notification_digest(team: Team) -> None:
    """AT-UI9: with the default setting, ordinary notifications arrive in one daily digest
    while deadlines and items waiting on the person arrive at once; a person's own setting
    is honoured."""
    _smtp_on()
    bid = _bid(team, "SAMPLE-B83D-1")
    me = team.estimator
    me.email = "estimator@example.test"
    me.save()

    # 1. The default (6.3, 11.2a): one daily digest, 07:00 UTC until the person chooses.
    pref = notify.preference(me)
    assert (pref.notify_mode, pref.digest_time, pref.digest_tz) == ("Daily digest", time(7), "UTC")
    first = notify.notify(me, "SAMPLE: a quote file was added", bid_id=bid.bid_id, now=_at(10, 9))
    second = notify.notify(me, "SAMPLE: a document was superseded", now=_at(10, 15))
    assert first is not None and second is not None
    assert first.delivered_at is None and second.delivered_at is None  # waiting for the digest
    assert mail.outbox == []
    client = _client(me, team.estimator_secret)
    page = client.get(reverse("notifications")).content.decode()
    assert "SAMPLE: a quote file" not in page
    assert 'id="pending"' in page and "2 more notifications will arrive" in page
    assert "07:00 UTC" in page

    # Deadlines arrive at once whatever the mode (11.6): the T3 notice is made and emailed
    # the moment its point passes, the same day, long before the digest.
    event = _event(bid, me, Tracked(Decimal(3), Marker.NONE))
    due = deadlines.due_time(event)
    assert due is not None
    made = deadlines.run(due - timedelta(hours=23))
    assert [(n.point, n.email) for n in made] == [("24 hours", "sent")]
    assert len(mail.outbox) == 1 and "deadline" in mail.outbox[0].subject

    # An item waiting on the person arrives at once whatever the mode.
    waiting = notify.notify(me, "SAMPLE: accept step 4", kind=notify.WAITING, now=_at(10, 16))
    assert waiting is not None and waiting.delivered_at == _at(10, 16)
    assert waiting.digest is None and waiting.email == "sent" and len(mail.outbox) == 2

    # The digest: nothing before 07:00 UTC the next day, then both together, once.
    assert notify.run(_at(11, 6, 59)) == []
    digest = notify.run(_at(11, 7, 5))
    assert sorted(n.text for n in digest) == [
        "SAMPLE: a document was superseded",
        "SAMPLE: a quote file was added",
    ]
    assert {(n.digest, n.delivered_at) for n in digest} == {(date(2027, 3, 11), _at(11, 7, 5))}
    assert len(mail.outbox) == 3
    assert mail.outbox[2].subject == "BidSuite daily digest: 2 notification(s)"
    assert mail.outbox[2].to == ["estimator@example.test"]
    assert notify.run(_at(11, 8)) == []  # one digest: nothing sent twice
    late = notify.notify(me, "SAMPLE: made after the digest", now=_at(11, 9))
    assert late is not None
    assert notify.run(_at(11, 23)) == []  # waits for the next day's digest
    assert [n.text for n in notify.run(_at(12, 7))] == ["SAMPLE: made after the digest"]

    page = client.get(reverse("notifications")).content.decode()
    assert page.count('<li id="notification-') == 4 and 'id="pending"' not in page
    assert "In your daily digest of 11 Mar 2027" in page and "Waiting on you" in page
    assert page.count('<li id="notice-') == 1  # the deadline notice
    assert "Notifications (5 unread)" in client.get(reverse("home")).content.decode()
    r = client.post(reverse("notifications"), {"notice": str(first.notification_id)})
    assert r.status_code == 302 and notify.unread_count(me) == 3

    # 2. A person's own setting is honoured: At once arrives at once ...
    other = _client(team.lead, team.lead_secret)
    choose = {"notify_mode": "At once", "digest_time": "07:00", "digest_tz": "UTC"}
    assert other.post(reverse("preferences"), choose).status_code == 302
    now = notify.notify(team.lead, "SAMPLE: a comment was added", now=_at(10, 9))
    assert now is not None and now.delivered_at == _at(10, 9) and now.digest is None

    # ... and a digest at the person's own time in their own time zone (18:30 Denver).
    choose = {"notify_mode": "Daily digest", "digest_time": "18:30", "digest_tz": "America/Denver"}
    assert client.post(reverse("preferences"), choose).status_code == 302
    pref = UserPreference.objects.get(user=me)
    assert (pref.digest_time, pref.digest_tz) == (time(18, 30), "America/Denver")
    noon = datetime(2027, 3, 15, 12, 0, tzinfo=DENVER).astimezone(UTC)
    notify.notify(me, "SAMPLE: an addendum was logged", now=noon)
    assert notify.run(datetime(2027, 3, 15, 18, 29, tzinfo=DENVER)) == []
    evening = notify.run(datetime(2027, 3, 15, 18, 31, tzinfo=DENVER))
    assert [(n.text, n.digest) for n in evening] == [
        ("SAMPLE: an addendum was logged", date(2027, 3, 15))
    ]

    # Switching to At once delivers what was waiting at the next run.
    notify.notify(me, "SAMPLE: a takeoff line was changed", now=_at(16, 2))
    assert notify.pending_count(me) == 1
    assert client.post(reverse("preferences"), {"notify_mode": "At once"}).status_code == 302
    assert [n.text for n in notify.run(_at(16, 3))] == ["SAMPLE: a takeoff line was changed"]

    # Notifications are logged writes and never deleted; a key makes one once per person.
    assert ChangeLog.objects.filter(record_type="core.Notification").exists()
    with pytest.raises(NotificationRefused):
        first.delete()
    assert notify.notify(me, "SAMPLE: keyed", key="SAMPLE-K", now=_at(16, 4)) is not None
    assert notify.notify(me, "SAMPLE: keyed", key="SAMPLE-K", now=_at(16, 5)) is None
    assert DeadlineNotice.objects.filter(recipient=me).count() == 1


def test_b83d1_waiting_items_arrive_at_once(team: Team) -> None:
    """Each new Approvals inbox item makes one "Waiting on you" notification, at once,
    even for a person on the daily digest; the worker's command makes them and the digests."""
    bid = _bid(team, "SAMPLE-B83D-2")
    for number in (0, 1, 2):
        assert _accept(team, bid, number).ok
    steps.start_step(bid.bid_id, 3, by=str(team.estimator.pk))  # waits on the Contracts Lead
    key = f"{bid.bid_id}:step:3"
    made = home.notify_waiting(_at(10, 9))
    assert [(n.recipient_id, n.key) for n in made] == [(team.lead.pk, f"waiting:{key}")]
    assert notify.preference(team.lead).notify_mode == "Daily digest"  # still at once
    assert all(n.kind == "Waiting on you" and n.delivered_at == _at(10, 9) for n in made)
    assert all(n.link == reverse("approvals") and n.bid_id == bid.bid_id for n in made)
    assert home.notify_waiting(_at(10, 10)) == []  # once per item
    out = StringIO()
    call_command("send_deadline_notifications", stdout=out)
    assert "waiting-on-you notification(s) made" in out.getvalue()
    assert "delivered by mode or digest" in out.getvalue()
    assert Notification.objects.filter(delivered_at__isnull=True).count() == 0


def test_b83d1_settings_spacing_and_fixes(team: Team) -> None:
    """Your settings keeps grid spacing (6.3) and puts each refused choice's fix next to
    its field (11.2a "Errors that say the fix"); nothing is saved while one is refused."""
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("preferences")).content.decode()
    assert 'name="grid_spacing" value="Comfortable" checked' in page
    assert 'name="notify_mode" value="Daily digest" checked' in page
    assert 'data-spacing="comfortable"' in client.get(reverse("home")).content.decode()

    bad = {"grid_spacing": "Compact", "digest_time": "7 o'clock", "digest_tz": "Mars/Base"}
    refused = client.post(reverse("preferences"), bad)
    text = refused.content.decode()
    assert refused.status_code == 400
    assert 'id="error-digest_time"' in text and "for example 07:00" in text
    assert 'id="error-digest_tz"' in text and "for example America/New_York" in text
    assert 'aria-describedby="error-digest_time"' in text
    assert "7 o&#x27;clock" in text  # what was typed stays in the field
    assert not UserPreference.objects.filter(user=team.estimator, grid_spacing="Compact").exists()

    assert client.post(reverse("preferences"), {"grid_spacing": "Compact"}).status_code == 302
    assert 'data-spacing="compact"' in client.get(reverse("home")).content.decode()
    css = client.get(reverse("stylesheet")).content.decode()
    assert '[data-spacing="compact"] th' in css and ".field-error" in css
    with pytest.raises(ValueError):
        notify.notify(team.estimator, "SAMPLE", link="https://example.test/")
