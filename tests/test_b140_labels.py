"""B140: names, times and words that mislead (bsbugs BS-002, BS-017, BS-018, BS-020, BS-021,
BS-022; design 11.2a, 11.6). SAMPLE data only."""

from datetime import UTC, datetime
from typing import Any

import pytest
from django.template import Context, Template
from django.urls import reverse
from django.utils import timezone
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b24b_bidform_grid import GOOD
from test_b58a_regulatory import _baseline

from app.core.fixes import grid_fix
from app.core.models import BidFile
from app.estimating import regulatory
from app.estimating.grids import GRIDS

pytestmark = pytest.mark.django_db


def test_b140_a_number_becomes_the_persons_name(team: Team) -> None:
    show = Template("{% load ui %}{{ a|person }}|{{ b|person }}|{{ c|person }}")
    text = show.render(Context({"a": str(team.admin.pk), "b": "999999", "c": ""}))
    name = team.admin.get_full_name() or team.admin.username
    assert text == f"{name}|999999|"


def test_b140_times_are_the_bids_own(team: Team, settings: Any) -> None:
    """BS-021: an upload at 19:24 in New York was listed as 00:24 the next day."""
    settings.BIDSUITE_BID_LOCAL_TIMES = True
    bid = _bid(team, "SAMPLE-B140-1")
    bid.due_tz = "America/New_York"
    bid.save()
    file = _file(bid, "SAMPLE-late.pdf", team.estimator)
    BidFile.objects.filter(pk=file.pk).update(uploaded_at=datetime(2026, 12, 22, 0, 24, tzinfo=UTC))
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_documents", args=[bid.bid_id])).content.decode()
    assert "2026-12-21 19:24 EST" in page
    assert timezone.get_current_timezone_name() == "UTC"  # never kept for the next request


def test_b140_nothing_recorded_is_not_complete(team: Team) -> None:
    """BS-018."""
    bid = _bid(team, "SAMPLE-B140-2")
    page = _client(team.estimator, team.estimator_secret).get(
        reverse("bid_release_inputs", args=[bid.bid_id])
    )
    editions = page.content.decode().split('id="editions"')[1].split("</fieldset>")[0]
    assert "No form is listed on the package index yet" in editions and "Complete" not in editions


def test_b140_words_say_what_to_do(team: Team) -> None:
    """BS-022: the baseline reason, the used ID, the undo button, amounts, and BS-020."""
    bid = _bid(team, "SAMPLE-B140-3")
    check = regulatory.add_check(bid, "Clause", "SAMPLE 52.000-1", by=team.lead)
    assert regulatory.NO_BASELINE in regulatory.state(check)[1]
    _baseline(bid, team)
    assert regulatory.BEFORE_BASELINE in regulatory.state(check)[1]

    col = GRIDS["compliance"].column("req_id")
    text = grid_fix(col, "R-001 is already used on this bid")
    assert text.endswith("Enter an ID that no other row of this bid has.")
    assert GRIDS["quotes"].column("internal_quote") is not None

    client = _client(team.estimator, team.estimator_secret)
    row = reverse("bid_grid_new", args=[bid.bid_id, "bidform"])
    data = {"bid_line": "0001", **GOOD, "unit_rate_basis": "LumpSumLine"}
    assert client.post(row, data).status_code == 302
    edit = reverse("bid_grid_row", args=[bid.bid_id, "bidform", "0001"])
    assert client.post(edit, data | {"description": "SAMPLE changed"}).status_code == 302
    own = client.get(reverse("bid_grid", args=[bid.bid_id, "bidform"])).content.decode()
    other = client.get(reverse("bid_grid", args=[bid.bid_id, "markups"])).content.decode()
    assert 'id="undo"' in own and 'id="undo"' not in other
