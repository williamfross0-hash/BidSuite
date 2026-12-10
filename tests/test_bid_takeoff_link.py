"""The bid page links to the bid's Takeoff page (design 8.7 "Every bid's Takeoff page";
B39c follow-up, approved under the standing project approval). SAMPLE data only."""

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import _bid as _plain_bid
from test_b34_takeoff import team  # noqa: F401


@pytest.mark.django_db
def test_bid_page_links_to_takeoff_page(team: Team) -> None:  # noqa: F811
    bid = _plain_bid(team, "SAMPLE-LINK-001")
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    takeoff = reverse("takeoff_page", args=[bid.bid_id])
    assert f'id="takeoff-link" href="{takeoff}">Takeoff</a>' in page
    assert client.get(takeoff).status_code == 200
