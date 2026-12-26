"""B127: the guided My Bids and Administration pages (design 7.9, 11.2a; bsbugs BS-003).
SAMPLE data only."""

import re
from datetime import UTC, date, datetime, timedelta

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _accept, _bid
from test_b18a_steps import team as team

from app.core import timing
from app.core.models import TimingKey, User
from app.estimating import guide, home, steps
from app.estimating.models import Bid

pytestmark = pytest.mark.django_db


def _due(days: int) -> datetime:
    return (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0)


def _guide(user: User) -> guide.Guide:
    return guide.guide(user, home.my_bids(user))


def test_b127_the_bid_due_soonest_comes_first(team: Team) -> None:
    _bid(team, "SAMPLE-B127-LATER", due_utc=_due(30))
    _bid(team, "SAMPLE-B127-PAST", due_utc=_due(-2))
    _bid(team, "SAMPLE-B127-SOON", due_utc=_due(5))
    tasks = _guide(team.estimator).tasks
    order = list(dict.fromkeys(t.bid.bid_no for t in tasks))
    assert order == ["SAMPLE-B127-SOON", "SAMPLE-B127-LATER", "SAMPLE-B127-PAST"]
    past = [t for t in tasks if t.bid.bid_no == "SAMPLE-B127-PAST"]
    assert [t.rank for t in past] == [guide.LATE] and past[0].past_due
    assert past[0].url.endswith("/due-date/")


def test_b127_within_a_bid_what_stops_the_step_comes_before_accepting_it(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B127-ORDER", due_utc=_due(20))
    first = _guide(team.lead).first
    assert first is not None and first.title == "Confirm the bid type"  # Contracts Lead's input
    assert first.url == reverse("bid_type", args=[bid.bid_id])
    for number in (0, 1, 2):
        assert _accept(team, bid, number).ok
    steps.start_step(bid.bid_id, 3, by=str(team.estimator.pk))
    tasks = _guide(team.lead).tasks
    assert [t.rank for t in tasks] == sorted(t.rank for t in tasks)
    accept = next(t for t in tasks if t.rank == guide.ACCEPT)
    assert accept.title.startswith("Accept step 3") and accept.url == reverse("approvals")
    assert accept.work_url  # where the step's work is done


def test_b127_every_task_leads_to_a_page_the_person_can_open(team: Team) -> None:
    """No dead ends: an input or hold with no page is counted, never offered as a task."""
    bid = _bid(team, "SAMPLE-B127-OPEN", due_utc=_due(20))
    for number in (0, 1, 2):
        assert _accept(team, bid, number).ok
    found = _guide(team.estimator)
    assert found.nowhere  # Host country and its verifier (bsbugs BS-042)
    assert not any("Host country" in t.title for t in found.tasks)
    client = _client(team.estimator, team.estimator_secret)
    for task in found.tasks:
        for url in filter(None, (task.url, task.work_url)):
            assert client.get(url.partition("#")[0]).status_code == 200, task.title
            if "#" in url:
                page = client.get(url.partition("#")[0]).content.decode()
                assert f'id="{url.partition("#")[2]}"' in page
    html = client.get("/").content.decode()
    assert html.count('class="button primary"') == 1  # 11.2a: one main action
    assert 'id="no-page"' in html


def test_b127_nothing_to_do_says_who_the_bid_waits_for(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B127-WAIT", due_utc=_due(20))
    steps.start_step(bid.bid_id, 0, by=str(team.estimator.pk))
    found = _guide(team.reviewer)
    if found.tasks:  # holds that name no owner go to the whole team
        assert all(t.who for t in found.tasks)
    outsider = _client(team.outsider, team.outsider_secret).get("/").content.decode()
    assert "SAMPLE-B127-WAIT" not in outsider and 'id="next-task"' not in outsider
    assert guide.guide(team.outsider, []).first is None


def test_b127_holds_of_later_steps_are_counted_not_listed(team: Team) -> None:
    _bid(team, "SAMPLE-B127-HOLDS", due_utc=_due(20))
    found = _guide(team.estimator)
    assert found.later > 10
    assert not any("Release" in t.title for t in found.tasks)


def test_b127_a_submitted_bid_is_not_past_due(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B127-SENT", due_utc=_due(-3))
    Bid.objects.filter(pk=bid.pk).update(status="SUBMITTED")  # SAMPLE state only
    bid.refresh_from_db()
    assert not guide.late(bid, datetime.now(UTC))


def test_b127_administration_shows_only_what_is_missing(team: Team) -> None:
    """BS-003: the SAM.gov sentence goes away once the window is set."""
    client = _client(team.admin, team.admin_secret)
    page = client.get(reverse("administration")).content.decode()
    assert "Do this next" in page and "SAM.gov re-check window" in page
    count = len(timing.missing_inputs())
    main = page.split("<main", 1)[1]
    assert len(re.findall(r">Enter it</a>", main)) == count
    timing.save_timing(team.admin, TimingKey.SAM_RECHECK, 30, date.today(), "SAMPLE")
    page = client.get(reverse("administration")).content.decode()
    assert "SAM.gov re-check window" not in page
