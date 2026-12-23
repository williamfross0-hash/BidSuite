"""B119: the limitations-on-subcontracting page (design 7.4f, 4D.5 G-18; bsbugs BS-024).
SAMPLE data only. The bid is B71a's `_los_bid`; the rules themselves are tested there."""

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b54a_scope import _sample
from test_b71a_los import SUB, _evidence, _held, _los_bid, _step6

from app.estimating.models import Bid, LosPerformer, LosRecord

pytestmark = pytest.mark.django_db


def _url(bid: Bid) -> str:
    return reverse("bid_subcontracting_limit", args=[bid.bid_id])


def test_b119_g18_is_cleared_through_the_page(team: Team) -> None:
    """Category, status with evidence, cap: the hold on step 6 and READY goes away."""
    bid = _los_bid(team, "SAMPLE-B119-1")
    client, url = _client(team.estimator, team.estimator_secret), _url(bid)
    assert f'href="{url}"' in client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    html = client.get(url).content.decode()
    assert "Step 6 is held" in html and "record the LOS category and cap" in html
    assert SUB in html and "LV-001 3500" in html
    assert "Record the category and the clause first." in html  # the cap form waits

    saved = client.post(url, {"action": "category", "los_category": "Services", "req_id": "R-LOS"})
    assert saved.status_code == 302 and saved["Location"] == url
    html = client.get(url).content.decode()
    assert "Not verified: a suggestion until it is checked on this bid" in html
    assert 'value="0.50"' in html and "similarly situated status is Unknown" in html

    status = {"action": "performer", "performer": SUB, "similarly_situated": "No",
              "evidence_id": str(_evidence(bid, team, "SBA")), "basis": "SAMPLE"}  # fmt: skip
    assert client.post(url, status).status_code == 302
    cap = {"action": "cap", "cap": "0.50", "rationale": "SAMPLE clause text checked"}
    assert client.post(url, cap).status_code == 302
    html = client.get(url).content.decode()
    assert "Within the limit." in html and "46.67%" in html and "50.00%" in html
    assert _step6(bid) == [] and not _held(bid)


def test_b119_refusals_are_listed_and_save_nothing(team: Team) -> None:
    bid = _los_bid(team, "SAMPLE-B119-2")
    client, url = _client(team.estimator, team.estimator_secret), _url(bid)
    for data, words in (
        ({"action": "category", "los_category": "", "req_id": "R-NONE"}, "not a T1 row"),
        ({"action": "cap", "cap": "0.5", "rationale": "x"}, "record the LOS category"),
        ({"action": "cap", "cap": "50 %", "rationale": "x"}, "as a fraction"),
        ({"action": "performer", "performer": SUB, "similarly_situated": "No"}, "evidence file"),
    ):
        refused = client.post(url, data)
        assert refused.status_code == 400
        text = refused.content.decode()
        assert 'id="errors"' in text and words in text
    assert not LosRecord.objects.filter(bid=bid).exists()
    assert not LosPerformer.objects.filter(bid=bid).exists()


def test_b119_people_and_bids_without_the_clause(team: Team) -> None:
    bid = _sample(team, "SAMPLE-B119-3")
    assert _client(team.outsider, team.outsider_secret).get(_url(bid)).status_code == 403
    assert _client(team.admin, team.admin_secret).get(_url(bid)).status_code == 403
    html = _client(team.estimator, team.estimator_secret).get(_url(bid)).content.decode()
    assert "No compliance row (T1) names a limitations-on-subcontracting clause" in html
    assert "Step 6 is held" not in html
