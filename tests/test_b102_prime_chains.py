"""B102: starting a prime's version chain from the New bid version page (design 7.4
"subcontract bids: one version chain per prime", AT-V1). SAMPLE data only."""

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b21a_markups import team as team
from test_b60a_bid_records import _sub_bid

from app.estimating import outputs
from app.estimating.models import BidPrime

pytestmark = pytest.mark.django_db


def test_bid_team_starts_a_prime_chain(team: Team) -> None:  # noqa: F811
    bid = _sub_bid(team, "SAMPLE-B102-1")
    alpha = BidPrime.objects.get(bid=bid, prime_name="SAMPLE Prime Alpha")
    with pytest.raises(outputs.OutputRefused, match="New bid version page"):
        outputs._version(bid, sorted(outputs.PER_PRIME)[0], alpha)
    url = reverse("bid_new_version", args=[bid.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(url).content.decode()
    assert 'id="prime-chains"' in page and page.count("Start this prime's chain") == 2
    started = client.post(url, {"action": "start_chain", "prime": str(alpha.bid_prime_id)})
    assert started.status_code == 200 and 'id="chain-started"' in started.content.decode()
    version = outputs._version(bid, sorted(outputs.PER_PRIME)[0], alpha)
    assert version.bid_prime_id == alpha.bid_prime_id
    again = client.post(url, {"action": "start_chain", "prime": str(alpha.bid_prime_id)})
    assert again.status_code == 400 and "already has its version chain" in again.content.decode()
    page = client.get(url).content.decode()
    assert page.count("Start this prime's chain") == 1 and "SAMPLE Prime Alpha (version" in page
    stranger = client.post(url, {"action": "start_chain", "prime": "not-a-prime"})
    assert stranger.status_code == 400 and "choose one of this bid" in stranger.content.decode()
