"""B131: a grid row is edited in a panel beside the grid (bsbugs BS-UI-1 phase UI-3; design
11.2a). The panel is a script over the row page, so these tests hold what the script relies on:
the links, the row page's forms and where a save leads. SAMPLE data only."""

import re

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team

pytestmark = pytest.mark.django_db
EVENT = {"event_id": "E-01", "event": "Site Visit", "due_tz": "America/Chicago"}


def test_b131_edit_and_add_open_in_the_panel(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B131-1")
    client = _client(team.estimator, team.estimator_secret)
    new = reverse("bid_grid_new", args=[bid.bid_id, "calendar"])
    assert client.post(new, EVENT).status_code == 302
    row = reverse("bid_grid_row", args=[bid.bid_id, "calendar", "E-01"])
    response = client.get(reverse("bid_grid", args=[bid.bid_id, "calendar"]))
    page = response.content.decode()
    # real links: without the script, or in a new tab, they open the row page as before
    assert f'<a href="{new}" data-panel>' in page and f'<a href="{row}" data-panel>' in page
    assert '<dialog id="row-panel"' in page and 'id="row-panel-close"' in page
    nonces = set(re.findall(r'<script nonce="([^"]*)"', page))
    assert len(nonces) == 1 and "" not in nonces and "<script>" not in page  # 11.1 (B98)


def test_b131_the_row_page_still_works_alone_and_keeps_the_panels_names(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B131-2")
    client = _client(team.estimator, team.estimator_secret)
    new = reverse("bid_grid_new", args=[bid.bid_id, "calendar"])
    grid = reverse("bid_grid", args=[bid.bid_id, "calendar"])
    refused = client.post(new, EVENT | {"event_id": ""})
    html = refused.content.decode()
    assert refused.status_code == 400 and 'aria-invalid="true"' in html
    for part in ('id="row-form"', "data-draft=", 'id="draft-status"', f'<a href="{grid}">'):
        assert part in html
    assert client.post(new, EVENT)["Location"] == grid  # the panel reloads the grid on this
    row = reverse("bid_grid_row", args=[bid.bid_id, "calendar", "E-01"])
    stale = client.post(row, EVENT | {"row_version": "1"})
    assert stale.status_code == 409
    conflict = stale.content.decode()
    assert all(f'id="{name}"' in conflict for name in ("conflict", "keep-mine", "keep-saved"))
