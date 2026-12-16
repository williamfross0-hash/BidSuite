"""B82b2: practice bid refusals and exclusions (design 11.2a "Practice bids", 6.3
bid.is_practice). SAMPLE accounts, bids, suppliers and addresses only; email goes to
Django's locmem outbox.

Done when: test_at_ui5_practice_bids (AT-UI5) passes.

AI on a practice bid follows the data-handling gate (5.5) like any other bid: B82b2 changes
nothing in app/ai, so the gateway's tests (B28 to B30) cover a practice bid as any bid.
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b62c_reports import _manager
from test_b79a_supplier_messages import PACKAGE, _draft, _invite, _smtp_on

from app.estimating import (
    costhistory,
    deadlines,
    evaluation,
    home,
    practice,
    rawdata,
    reportdata,
    reports,
    suppliermail,
    transitions,
)
from app.estimating.models import (
    Bid,
    BidMessage,
    BidTeamMember,
    CalendarEvent,
    DeadlineNotice,
    HistoricalCost,
    HistoricalCostKind,
)
from app.purchasing import release
from app.rules.contracts import Marker
from app.rules.status import BidStatus, TransitionRefused
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def files(settings: Any, tmp_path: Path) -> Path:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    return tmp_path


def _event(bid: Bid, event_id: str, owner: Any, due: datetime) -> CalendarEvent:
    row = CalendarEvent(bid=bid, event_id=event_id, event="Questions Due", due_tz=bid.due_tz,
                        due_date=due.date(), due_time=due.time(), owner=owner,
                        created_by=bid.created_by)  # fmt: skip
    row.lead_days = Tracked(Decimal(3), Marker.NONE, source_ref="SAMPLE")  # type: ignore[assignment]
    row.save()
    return row


def _history(bid: Bid, by: Any) -> HistoricalCost:
    row = HistoricalCost(source_bid=bid, source_kind=HistoricalCostKind.BID_ESTIMATE,
                         cost_code="SAMPLE-23", as_of=date(2026, 4, 1), created_by=by)  # fmt: skip
    setattr(row, "unit_cost", Tracked(Decimal("7.00"), Marker.NONE, source_ref="SAMPLE"))  # noqa: B010
    row.save()
    return row


def test_at_ui5_practice_bids(team: Team) -> None:
    """AT-UI5: a practice bid is marked PRACTICE on every page and file, cannot be submitted,
    released or used to send supplier messages, and does not appear in reports, cost history
    or other people's notifications."""
    bid = practice.start(team.estimator, "SAMPLE-1")
    live = _bid(team, "SAMPLE-B82B2-LIVE")

    # Marked PRACTICE on pages and files (B82b1).
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert 'id="practice-banner"' in page
    assert rawdata.banner(bid).startswith("PRACTICE")

    # Cannot be submitted or released.
    worked = evaluation.evaluate(bid)
    assert worked.status == BidStatus.HOLD.value
    assert any(h.text == "Practice bid" for h in worked.hold_reasons)
    assert not any(h.text == "Practice bid" for h in evaluation.evaluate(live).hold_reasons)
    with pytest.raises(TransitionRefused, match="practice bid is never submitted"):
        transitions.submit(bid, "1", by=team.estimator)
    with pytest.raises(release.ReleaseRefused, match="never submitted or released"):
        release.set_ready(bid.bid_id, "SAMPLE-PKG", by=str(team.estimator.pk))
    with pytest.raises(release.ReleaseRefused, match="never submitted or released"):
        release.release(bid.bid_id, "SAMPLE-PKG", by=str(team.estimator.pk), evidence_file_id="1")

    # Never used to send supplier messages.
    _smtp_on()
    invitation = _invite(bid, team, "INV-001", "SAMPLE Alpha Supply")
    with pytest.raises(suppliermail.MessageRefused, match="never sends supplier messages"):
        suppliermail.send(bid, invitation, "alpha@example.test", _draft(), by=team.estimator)
    later = timezone.now() + timedelta(days=2)
    with pytest.raises(suppliermail.MessageRefused, match="never sends supplier messages"):
        suppliermail.schedule_reminder(
            bid, invitation, "alpha@example.test", _draft(kind="Reminder"), later,
            by=team.estimator,
        )  # fmt: skip
    stored = BidMessage.objects.create(
        bid=bid, package=PACKAGE, vendor="SAMPLE Alpha Supply", invitation_id="INV-001",
        kind="Reminder", recipient="alpha@example.test", subject="SAMPLE reminder",
        body="SAMPLE: a reminder stored before B82b2.", approved_by=team.estimator,
        approved_at=timezone.now(), scheduled_at=timezone.now() - timedelta(minutes=1),
        created_by=team.estimator,
    )  # fmt: skip
    assert [m.message_id for m in suppliermail.send_due()] == [stored.message_id]
    stored.refresh_from_db()
    assert stored.sent_at is None and "never sends supplier messages" in stored.cancel_reason
    assert mail.outbox == []
    assert not suppliermail.may_send(bid, team.estimator)
    messages = client.get(
        reverse("bid_supplier_messages", args=[bid.bid_id]), {"package": PACKAGE}
    ).content.decode()
    assert 'id="practice-no-messages"' in messages

    # Not in reports.
    manager, _ = _manager(team, "b82b2-manager")
    BidTeamMember.objects.create(bid=bid, user=manager, created_by=team.estimator)
    shown, hidden = reports.split_visible(manager, [bid, live])
    assert shown == [live] and hidden == 0
    due = bid.due_utc.astimezone(ZoneInfo(bid.due_tz)).date()
    window = {"from": str(due - timedelta(days=60)), "to": str(date(2027, 4, 30))}
    log = reportdata.bid_log(manager, window, timezone.now())
    assert [r[0] for r in log.rows] == [live.bid_no]  # _bid is due 2027-04-01

    # Not in cost history.
    with pytest.raises(costhistory.ArchiveRefused, match="Practice bids"):
        costhistory.archive_bid(bid, by=team.estimator)
    _history(bid, team.admin)
    kept = _history(live, team.admin)
    history = costhistory.cost_history(manager, {"cost_code": "SAMPLE-23"}, timezone.now())
    assert [r[5] for r in history.rows] == [live.bid_no] and kept.source_bid == live

    # Not in other people's notifications: only the person who started it hears of it.
    soon = (timezone.now() + timedelta(days=10)).astimezone(ZoneInfo(bid.due_tz))
    at = datetime.combine(soon.date(), time(14, 0), tzinfo=ZoneInfo(bid.due_tz))
    _event(bid, "E-OTHER", team.lead, at)
    _event(bid, "E-MINE", team.estimator, at)
    made = deadlines.run(at - timedelta(days=2))
    assert {(n.event_id, n.recipient_id) for n in made if n.bid_id == bid.bid_id} == {
        ("E-MINE", team.estimator.pk)
    }
    assert not DeadlineNotice.objects.filter(bid=bid).exclude(recipient=team.estimator).exists()
    assert home.reaches(bid, team.estimator) and not home.reaches(bid, manager)
    assert home.reaches(live, manager)
    assert all(item.bid.bid_id != bid.bid_id for item in home.inbox(manager))
    calendar = reportdata.workload(manager, {"window": "30"}, timezone.now())
    assert not any(bid.bid_no in " ".join(row) for row in calendar.rows)
