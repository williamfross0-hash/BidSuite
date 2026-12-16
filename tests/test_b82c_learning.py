"""B82c: learning aids (design 11.2a "First-time tips", "Pages that teach when empty",
"Walkthroughs", "Usability measure"; 6.3 user_preference). B82c1 builds the tips and the
empty pages; B82c2 adds the walkthroughs, the usability measure and AT-UI11.
SAMPLE accounts and bids only."""

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b62c_reports import _manager

from app.core import help as helptopics
from app.core import tips
from app.core.models import ChangeLog, UserPreference
from app.estimating import practice

pytestmark = pytest.mark.django_db

TIP = 'id="first-time-tip"'


def test_b82c1_first_time_tips(team: Team) -> None:
    """11.2a: the first three times a person opens a page, a short tip explains it, with
    Don't show again; tips are remembered per person (6.3 user_preference)."""
    helptopics.seed_help()
    first = helptopics.for_page("home")[0].body.split(". ")[0] + "."
    assert tips.tip_text("home") == first
    assert tips.tip_text("no_such_page") is None

    client = _client(team.estimator, team.estimator_secret)
    pages = [client.get("/").content.decode() for _ in range(4)]
    assert [TIP in p for p in pages] == [True, True, True, False]  # stops after three
    assert "1 of 3" in pages[0] and "3 of 3" in pages[2] and first in pages[0]
    assert pages[0].index(TIP) < pages[0].index("<main")
    assert UserPreference.objects.get(user=team.estimator).tips["home"] == {
        "opens": 3,
        "dismissed": False,
    }
    assert ChangeLog.objects.filter(record_type="core.UserPreference").exists()  # logged

    # Don't show again, on another page: never shown again; back to the same page.
    approvals = client.get(reverse("approvals")).content.decode()
    assert TIP in approvals and "Don't show again" in approvals
    back = client.post(reverse("tip_dismiss"), {"page": "approvals", "next": "/approvals/"})
    assert back.status_code == 302 and back["Location"] == "/approvals/"
    assert TIP not in client.get(reverse("approvals")).content.decode()
    assert UserPreference.objects.get(user=team.estimator).tips["approvals"] == {
        "opens": 1,
        "dismissed": True,
    }
    away = client.post(reverse("tip_dismiss"), {"page": "home", "next": "https://example.com/"})
    assert away["Location"] == "/"  # never sent off the site
    assert client.post(reverse("tip_dismiss"), {"page": "no_such_page"}).status_code == 400
    assert client.get(reverse("tip_dismiss")).status_code == 405

    # Remembered per person: another person still gets the tip.
    other = _client(team.outsider, team.outsider_secret)
    assert TIP in other.get(reverse("approvals")).content.decode()
    # The PRACTICE banner stays first on a practice bid's page.
    bid = practice.start(team.estimator, "SAMPLE-1")
    body = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert body.index('id="practice-banner"') < body.index(TIP) < body.index("<main")


def _empty(body: str) -> bool:
    return all(
        part in body for part in ('id="empty"', 'class="empty-what"', 'class="empty-why"')
    ) and ('class="empty-action"' in body)


def test_b82c1_empty_pages_teach(team: Team) -> None:
    """11.2a: an empty page says what belongs there, why it matters and the one action that
    starts it: My Bids, the Approvals inbox, Practice bids, Reports and Supplier messages."""
    manager, secret = _manager(team, "b82c-manager")
    reader = _client(manager, secret)
    assert _empty(reader.get(reverse("reports")).content.decode())
    for name in ("home", "approvals", "practice_bids"):
        assert _empty(reader.get(reverse(name)).content.decode()), name

    client = _client(team.estimator, team.estimator_secret)
    bid = _bid(team, "SAMPLE-B82C-EMPTY")
    messages = client.get(reverse("bid_supplier_messages", args=[bid.bid_id])).content.decode()
    assert _empty(messages) and "invitations" in messages
    # Not empty once there is something to show.
    assert not _empty(client.get(reverse("home")).content.decode())
    assert not _empty(reader.get(reverse("reports")).content.decode())
    practice.start(team.estimator, "SAMPLE-1")
    assert not _empty(client.get(reverse("practice_bids")).content.decode())
