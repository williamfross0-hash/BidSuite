"""BS-119 to BS-124: what a person clicking through the pages found (2027-01-01). SAMPLE only."""

from typing import Any

import pytest
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b20a_estimate import _item

from app.core import notify
from app.core.models import Notification
from app.estimating import evaluation, home, navigation
from app.estimating.grids import GRIDS

pytestmark = pytest.mark.django_db


def test_bs119_a_filter_starts_at_any_and_hides_nothing_by_itself(team: Team) -> None:
    bid = _bid(team, "SAMPLE-BS119")
    _item(bid, team, "MP-EST-0001")
    client = _client(team.estimator, team.estimator_secret)
    url = f"/bids/{bid.bid_id}/grids/scope-assignments/"
    made = client.post(url + "new/", {"item_id": "MP-EST-0001", "performer": "Subcontract",
                                      "furnish": "Sub", "install": "Sub", "test": "Sub",
                                      "warrant": "Sub", "basis": "SAMPLE"})  # fmt: skip
    assert made.status_code == 302, made.content
    for key, grid in GRIDS.items():
        page = client.get(f"/bids/{bid.bid_id}/grids/{key}/").content.decode()
        for part in page.split('<select name="f_')[1:]:
            assert part.split("<option ")[1].startswith(
                ('value="">Any<', 'value="" selected>Any<')
            ), (grid.title, part[:80])
    found = client.get(url, {"f_item_id": "MP-EST", "f_performer": "", "f_furnish": ""})
    assert "· 1 row\n" in found.content.decode() and "MP-EST-0001" in found.content.decode()
    only = client.get(url, {"f_performer": "Self-perform"}).content.decode()
    assert "· 0 rows\n" in only


def test_bs120_a_notice_settles_when_its_item_no_longer_waits(team: Team, monkeypatch: Any) -> None:
    item = notify.notify(team.estimator, "Waiting on you: SAMPLE", kind=notify.WAITING,
                         key="waiting:SAMPLE-1")  # fmt: skip
    still = notify.notify(team.estimator, "Waiting on you: SAMPLE two", kind=notify.WAITING,
                          key="waiting:SAMPLE-2")  # fmt: skip
    other = notify.notify(team.estimator, "SAMPLE news", key="news:SAMPLE")
    assert item and still and other
    assert notify.settle(team.estimator, {"waiting:SAMPLE-2"}) == 1
    read = {n.key: n.read_at is not None for n in Notification.objects.all()}
    assert read == {"waiting:SAMPLE-1": True, "waiting:SAMPLE-2": False, "news:SAMPLE": False}
    _bid(team, "SAMPLE-BS120")  # the timer does it for everyone on an open bid
    monkeypatch.setattr(home, "inbox", lambda person: [])
    home.notify_waiting()
    assert not Notification.objects.filter(kind=notify.WAITING, read_at=None).exists()


def test_bs121_a_page_not_open_to_you_says_so_in_words(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    refused = admin.get("/notifications/")
    page = refused.content.decode()
    assert refused.status_code == 403 and "This page is not open to you" in page
    assert "403 Forbidden" not in page and 'href="/"' in page
    assert "/notifications/" not in admin.get("/preferences/").content.decode()
    user = _client(team.estimator, team.estimator_secret)
    assert "/notifications/" in user.get("/preferences/").content.decode()


def test_bs122_a_missing_role_links_to_the_bid_team(team: Team) -> None:
    bid = _bid(team, "SAMPLE-BS122")
    hold = evaluation.HoldReason(text="G-2 Role not assigned", owner="Unknown", clears="",
                                 link="#gates")  # fmt: skip
    place = navigation.hold_place(bid, hold)
    assert place.url.endswith("/team/") and place.label == "Bid team"


def test_bs123_ai_buttons_are_off_while_ai_is_closed(team: Team) -> None:
    bid = _bid(team, "SAMPLE-BS123")
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(f"/bids/{bid.bid_id}/ai/").content.decode()
    assert "AI tasks are closed on this bid." in page and "/data-handling/" in page
    tasks = page.split('id="tasks"')[1].split("</section>")[0]
    assert tasks.count("<button") == tasks.count('<button type="submit" disabled>') > 0


def test_bs124_find_keeps_what_was_typed(team: Team) -> None:
    client = _client(team.estimator, team.estimator_secret)
    page = client.get("/search/", {"q": 'SAMPLE "duct" <b>'}).content.decode()
    assert 'value="SAMPLE &quot;duct&quot; &lt;b&gt;"' in page
    assert 'value=""' in client.get("/").content.decode().split("site-search-q", 2)[2][:120]


def test_bs125_dates_amounts_and_logged_values_read_plainly() -> None:
    from datetime import UTC, date, datetime, time
    from decimal import Decimal

    from django.template import Context, Template

    from app.core.templatetags.ui import plain
    from app.estimating.itempage import _plain

    shown = Template("{{ d }}|{{ t }}|{{ h }}").render(
        Context({"d": date(2026, 1, 1), "t": datetime(2026, 12, 28, 21, 5, tzinfo=UTC),
                 "h": time(16, 0)})
    )  # fmt: skip
    assert shown == "2026-01-01|2026-12-28 21:05 UTC|16:00"
    assert plain("250000") == plain(Decimal("250000.0000")) == "$250,000.00"
    assert plain("no upper limit") == "no upper limit" and plain("Unknown") == "Unknown"
    number = "1b6af03a-973a-41ea-bf11-a6dbf2d7b1db"
    assert _plain(f"bid {number} quote level", "") == "quote level"
    assert _plain(number) == "another record"  # never "blank": something was recorded
    assert _plain("2026-12-28 21:03:19.238088+00:00") == "2026-12-28 21:03 UTC"
    assert (_plain("False"), _plain(""), _plain("12.5000")) == ("No", "", "12.5000")


def test_bs127_a_long_hold_folds_and_leaves_nothing_out() -> None:
    from app.core.templatetags.ui import folded

    points = [f"Item SAMPLE-{n} <b> is open" for n in range(40)]
    shown = folded("; ".join(points))
    assert "and 37 more</summary>" in shown and shown.count("&lt;b&gt;") == 40
    assert "<details>" not in folded("; ".join(points[:4]))
