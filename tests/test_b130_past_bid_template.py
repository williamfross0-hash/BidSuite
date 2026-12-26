"""B130: a past bid of any result as the template for a new one (design 7.3c, 11.2a; owner
request 2026-12-26). SAMPLE data only."""

import re

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b84a_copy import _latest
from test_b84c_pages import _walk

from app.estimating import closeout, copypages
from app.estimating.models import Bid, BidVersion, Lesson

pytestmark = pytest.mark.django_db


def _with_result(team: Team, bid_no: str, status: str) -> Bid:
    """A SAMPLE bid put straight into a status: how it got there is tested in B25a."""
    bid = _bid(team, bid_no)
    Bid.objects.filter(pk=bid.pk).update(status=status)
    BidVersion.objects.filter(bid=bid).update(status=status)
    bid.refresh_from_db()
    return bid


def _picker(team: Team, query: str = "") -> str:
    client = _client(team.estimator, team.estimator_secret)
    return client.get(reverse("bid_copy") + query).content.decode()


def test_b130_bids_of_every_result_are_offered_in_plain_words(team: Team) -> None:
    for number, (status, title) in enumerate(
        (
            ("AWARDED", "Won"),
            ("NOT AWARDED", "Not won"),
            ("WITHDRAWN", "Withdrawn"),
            ("SUBMITTED", "Submitted, waiting for the result"),
            ("HOLD", "Still being worked on"),
        )
    ):
        bid = _with_result(team, f"SAMPLE-B130-R{number}", status)
        groups = dict(copypages.past_bids(team.estimator))
        assert [p.bid.pk for p in groups[title]] == [bid.pk]
    html = _picker(team)
    order = [html.index(f"<h2>{t} ") for _k, t, _s in copypages.RESULTS]
    assert order == sorted(order)
    assert copypages.past_bids(team.outsider) == []  # 7.3c: only bids the person can open


@pytest.mark.parametrize("status", ["AWARDED", "NOT AWARDED", "WITHDRAWN"])
def test_b130_a_won_or_lost_bid_starts_a_new_one(team: Team, status: str) -> None:
    source = _with_result(team, "SAMPLE-B130-OLD", status)
    client = _client(team.estimator, team.estimator_secret)
    assert _walk(client, source, "SAMPLE-B130-NEW").status_code == 302
    new = Bid.objects.get(bid_no="SAMPLE-B130-NEW")
    assert new.status == "HOLD" and new.owner_agency == source.owner_agency
    source.refresh_from_db()
    assert source.status == status  # the past bid is not changed


def test_b130_use_as_a_template_opens_with_that_bid_ticked(team: Team) -> None:
    bid, other = _bid(team, "SAMPLE-B130-A"), _bid(team, "SAMPLE-B130-B")
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    link = f"{reverse('bid_copy')}?from={bid.bid_id}"
    assert f'href="{link}"' in page and "Use this bid as a template" in page
    html = client.get(link).content.decode()
    ticked = re.findall(r'name="version" value="([^"]+)" checked', html)
    assert ticked == [str(_latest(bid).version_id)]
    assert str(_latest(other).version_id) in html
    outsider = _client(team.outsider, team.outsider_secret).get(link)
    assert outsider.status_code == 200 and "SAMPLE-B130-A" not in outsider.content.decode()
    assert "checked" not in _picker(team, "?from=nonsense").split("What do you copy?")[0]


def test_b130_find_a_past_bid(team: Team) -> None:
    _bid(team, "SAMPLE-B130-LAB")
    _bid(team, "SAMPLE-B130-PUMP")
    found = _picker(team, "?q=b130+lab").split("<main", 1)[1]  # the menu names bids too
    assert "SAMPLE-B130-LAB" in found and "SAMPLE-B130-PUMP" not in found
    none = _picker(team, "?q=nothing+like+it")
    assert 'id="no-match"' in none and "nothing like it" in none and "Show all" in none


def test_b130_lessons_are_shown_and_not_copied(team: Team) -> None:
    source = _with_result(team, "SAMPLE-B130-LESSON", "NOT AWARDED")
    closeout.add_lesson(source, "L-1", "SAMPLE lesson: visit the site first", owner=team.lead,
                        by=team.estimator, action="SAMPLE add a site visit")  # fmt: skip
    assert "SAMPLE lesson: visit the site first" in _picker(team)
    client = _client(team.estimator, team.estimator_secret)
    assert _walk(client, source, "SAMPLE-B130-NEXT").status_code == 302
    new = Bid.objects.get(bid_no="SAMPLE-B130-NEXT")
    html = client.get(reverse("bid_copied", args=[new.bid_id])).content.decode()
    assert "SAMPLE lesson: visit the site first" in html and "SAMPLE add a site visit" in html
    assert not Lesson.objects.filter(bid=new).exists()
