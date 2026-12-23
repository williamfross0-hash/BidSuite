"""B122: moving a bid's due date (design 7.4 bid.due_utc; bsbugs BS-035, BS-007).
SAMPLE data only."""

from datetime import UTC, date, datetime

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b54a_scope import _sample
from test_b71a_los import _evidence

from app.core.models import ChangeLog
from app.estimating import duedate, home, latechange, quotevalidity, steps
from app.estimating.models import Bid

pytestmark = pytest.mark.django_db


def _url(bid: Bid) -> str:
    return reverse("bid_due_date", args=[bid.bid_id])


def _new_york(bid: Bid) -> Bid:
    """The SAMPLE bid due 2027-01-14 14:00 in New York."""
    bid.due_tz, bid.due_utc = "America/New_York", datetime(2027, 1, 14, 19, 0, tzinfo=UTC)
    bid.save()
    return bid


def _data(file_id: object, **changes: str) -> dict[str, str]:
    return {"due_date": "2027-01-19", "due_time": "14:00", "file": str(file_id),
            "reason": "SAMPLE amendment 0002, item 3", **changes}  # fmt: skip


def test_b122_the_new_date_is_used_everywhere_and_the_old_one_is_kept(team: Team) -> None:
    bid = _new_york(_sample(team, "SAMPLE-B122-1"))
    client, url = _client(team.estimator, team.estimator_secret), _url(bid)
    before, start = steps.states(bid), latechange.window_start(bid)[0]
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert f'href="{url}"' in page and "14 Jan 2027 14:00 EST (America/New_York)" in page

    saved = client.post(url, _data(_evidence(bid, team, "amendment")))
    assert saved.status_code == 302 and saved["Location"] == url
    bid.refresh_from_db()
    assert bid.due_utc == datetime(2027, 1, 19, 19, 0, tzinfo=UTC)
    assert home.due_local(bid).startswith("19 Jan 2027 14:00 EST")
    assert quotevalidity.due_date(bid) == date(2027, 1, 19)
    after = latechange.window_start(bid)[0]
    assert (start is None and after is None) or (start and after and (after - start).days == 5)
    assert steps.states(bid) == before  # no step reopened

    html = client.get(url).content.decode()
    assert "14 Jan 2027 14:00 EST" in html and "19 Jan 2027 14:00 EST" in html
    assert "SAMPLE amendment 0002, item 3 (evidence: SAMPLE amendment.pdf, revision" in html
    assert duedate.moves(bid)[0].person == team.estimator.username


def test_b122_summer_time_follows_the_bids_zone(team: Team) -> None:
    bid = _new_york(_sample(team, "SAMPLE-B122-2"))
    file_id = str(_evidence(bid, team, "amendment"))
    duedate.move_due(
        bid.bid_id, "2027-07-01", "14:00", reason="SAMPLE", file_id=file_id, by=team.estimator
    )
    bid.refresh_from_db()
    assert bid.due_utc == datetime(2027, 7, 1, 18, 0, tzinfo=UTC)


def test_b122_refusals_save_nothing(team: Team) -> None:
    bid = _new_york(_sample(team, "SAMPLE-B122-3"))
    client, url = _client(team.estimator, team.estimator_secret), _url(bid)
    file_id = _evidence(bid, team, "amendment")
    for data, words in (
        (_data(file_id, due_date=""), "enter the new due date and time"),
        (_data(file_id, due_time="14:00+01:00"), "without a zone"),
        (_data(file_id, due_date="2027-01-14"), "already the bid"),
        (_data(file_id, reason=" "), "give the reason"),
        (_data(""), "choose the evidence"),
    ):
        refused = client.post(url, data)
        assert refused.status_code == 400 and words in refused.content.decode()
    bid.status = "SUBMITTED"  # not saved: the status rule alone
    assert "fixed once" in duedate.why_not(bid, team.estimator)
    bid.refresh_from_db()
    assert bid.due_utc == datetime(2027, 1, 14, 19, 0, tzinfo=UTC)


def test_b122_only_people_on_the_bid(team: Team) -> None:
    bid = _new_york(_sample(team, "SAMPLE-B122-4"))
    rows = ChangeLog.objects.filter(record_id=str(bid.pk), field="due_utc").count()
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(_url(bid)).status_code == 403
    assert outsider.post(_url(bid), _data("1")).status_code == 403
    assert duedate.why_not(bid, team.outsider) == duedate.TEAM_ONLY
    assert ChangeLog.objects.filter(record_id=str(bid.pk), field="due_utc").count() == rows
