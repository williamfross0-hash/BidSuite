"""B83d2a: saved grid views, header rows and the key column in view (design 11.2a "Grids",
6.3 grid_view). SAMPLE bids, people and calendar rows only; dates are fixed SAMPLE dates in
2027, so a run that crosses midnight UTC is not affected.

Done when: test_b83d2a_save_a_view, test_b83d2a_shared_view_read_only_and_copy and
test_b83d2a_header_and_key_column_in_view.
"""

import html
import re

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: PLC0414

from app.core import gridviews
from app.core.models import ChangeLog, GridView, GridViewRefused
from app.estimating import grids
from app.estimating.models import Bid

pytestmark = pytest.mark.django_db

ROWS = (
    {
        "event_id": "E-01",
        "event": "Site Visit",
        "due_tz": "America/Chicago",
        "due_date": "2027-03-02",
        "controlling_source": "SAMPLE RFP p. 2",
    },
    {
        "event_id": "E-02",
        "event": "Questions Due",
        "due_tz": "America/Chicago",
        "due_date": "2027-03-05",
        "controlling_source": "SAMPLE RFP p. 3",
    },
    {
        "event_id": "E-03",
        "event": "Site Visit",
        "due_tz": "America/Denver",
        "due_date": "2027-03-09",
        "controlling_source": "SAMPLE addendum 1",
    },
)


def _calendar_bid(team: Team, bid_no: str) -> Bid:
    bid = _bid(team, bid_no)
    for row in ROWS:
        grids.save_row(grids.GRIDS["calendar"], bid, team.estimator, row)
    return bid


def _grid(bid: Bid) -> str:
    return reverse("bid_grid", args=[bid.bid_id, "calendar"])


def _views(bid: Bid) -> str:
    return reverse("bid_grid_views", args=[bid.bid_id, "calendar"])


def _shown_rows(page: str) -> list[str]:
    return re.findall(r'<tr data-row="([^"]+)"', page)


def _headers(page: str) -> list[str]:
    head = page.split("<thead>", 1)[1].split("</tr>", 1)[0]
    found = re.findall(r'<a href="[^"]*sort=[^"]*">([^<]+)</a>', head)
    return [h.split(" (")[0] for h in found]


def test_b83d2a_save_a_view(team: Team) -> None:
    """11.2a / 6.3: a person saves a view of a register grid (columns shown, filters, sort);
    opening it shows those again; saving again under the name changes it; a bad name is
    refused next to its field with the fix; nobody else sees the person's own view."""
    bid = _calendar_bid(team, "SAMPLE-B83D2A-1")
    client = _client(team.estimator, team.estimator_secret)

    # Choose the columns (ticked boxes), a filter and a sort on the grid page.
    chosen = client.get(
        _grid(bid), {"col": ["event", "due_date"], "f_event": "Site Visit", "sort": "-due_date"}
    ).content.decode()
    assert _headers(chosen) == ["Event ID", "Event", "Due Date"]  # the key column is kept
    assert _shown_rows(chosen) == ["E-03", "E-01"]
    assert 'name="cols" value="event,due_date"' in chosen  # kept by the filter form

    # Save it: the hidden fields carry what the grid shows now.
    state = {
        "action": "save",
        "name": "Site visits",
        "cols": "event,due_date",
        "f_event": "Site Visit",
        "sort": "-due_date",
    }
    saved = client.post(_views(bid), state)
    view = GridView.objects.get(owner=team.estimator, page="calendar", name="Site visits")
    assert saved.status_code == 302 and saved["Location"].endswith(f"?view={view.view_id}")
    assert (view.columns, view.filters, view.sort) == (
        ["event", "due_date"],
        {"event": "Site Visit"},
        "-due_date",
    )
    assert (view.shared_designation, view.shared_by, view.created_by) == ("", None, team.estimator)
    assert ChangeLog.objects.filter(
        record_type="core.GridView", record_id=str(view.view_id)
    ).exists()

    page = client.get(_grid(bid), {"view": view.view_id}).content.decode()
    assert _headers(page) == ["Event ID", "Event", "Due Date"]
    assert _shown_rows(page) == ["E-03", "E-01"]
    assert 'id="view-shown"' in page and "Site visits" in page and "read-only" not in page
    export = client.get(
        reverse("bid_grid_export", args=[bid.bid_id, "calendar"]), {"view": view.view_id}
    )
    lines = b"".join(export.streaming_content).decode().splitlines()  # type: ignore[attr-defined]
    assert len(lines) == 3  # the header and the view's two rows

    # Saving again under the same name changes the view; there is still one.
    again = dict(state, sort="due_date", cols="event")
    assert client.post(_views(bid), again).status_code == 302
    view.refresh_from_db()
    assert (view.columns, view.sort) == (["event"], "due_date")
    assert GridView.objects.filter(owner=team.estimator).count() == 1

    # A refused name sits next to its field and says what to enter; nothing is saved.
    bad = client.post(_views(bid), dict(state, name="  "))
    body = bad.content.decode()
    assert bad.status_code == 400
    assert 'aria-describedby="view-name-error"' in body
    assert re.search(
        r'class="field-error" id="view-name-error"[^>]*>The view needs a name of '
        r"1 to 80 characters\. Enter a name",
        body,
    )
    wrong = client.post(_views(bid), dict(state, name="Bad columns", cols="no_such_column"))
    assert wrong.status_code == 400 and "no_such_column is not a column of the" in (
        wrong.content.decode()
    )
    assert GridView.objects.filter(owner=team.estimator).count() == 1

    # Another team member neither sees nor opens it.
    other = _client(team.lead, team.lead_secret)
    assert "Site visits" not in other.get(_grid(bid)).content.decode()
    assert other.get(_grid(bid), {"view": view.view_id}).status_code == 404

    with pytest.raises(GridViewRefused):
        view.delete()


def test_b83d2a_shared_view_read_only_and_copy(team: Team) -> None:
    """6.3: an Administrator shares a view by designation; it is read-only for the holders,
    each of them can save a copy as their own, and people without the designation do not
    see it. Refusals on the share page sit next to their fields with the fix."""
    bid = _calendar_bid(team, "SAMPLE-B83D2A-2")
    admin = _client(team.admin, team.admin_secret)
    share_url = reverse("grid_views_shared")
    assert 'id="none-shared"' in admin.get(share_url).content.decode()

    refused = admin.post(
        share_url,
        {
            "page": "calendar",
            "name": "",
            "designation": "Nobody",
            "columns": "event, nope",
            "filters": "status Open",
            "sort": "zz",
        },
    )
    body = html.unescape(refused.content.decode())
    assert refused.status_code == 400 and not GridView.objects.exists()
    for field in ("name", "designation", "columns", "filters", "sort"):
        assert f'aria-describedby="{field}-error"' in body and f'id="{field}-error"' in body
    assert '"status Open" is not a filter line. Write one filter per line' in body
    assert "Choose the designation whose holders will see the view: Bid Manager" in body

    shared = admin.post(
        share_url,
        {
            "page": "calendar",
            "name": "Chicago dates",
            "designation": "Contracts Lead",
            "columns": "due_date",
            "filters": "due_tz = Chicago",
            "sort": "due_date",
        },
    )
    assert shared.status_code == 302
    view = GridView.objects.get(owner__isnull=True)
    assert (view.shared_designation, view.shared_by, view.filters) == (
        "Contracts Lead",
        team.admin,
        {"due_tz": "Chicago"},
    )
    assert "Chicago dates" in admin.get(share_url).content.decode()

    # The Contracts Lead sees and opens it, read-only.
    lead = _client(team.lead, team.lead_secret)
    page = lead.get(_grid(bid), {"view": view.view_id}).content.decode()
    assert _shown_rows(page) == ["E-01", "E-02"] and _headers(page) == ["Event ID", "Due Date"]
    assert "It is read-only: save a copy to change it." in page
    assert 'id="save-view"' not in page and 'id="copy-view"' in page

    # A save never changes the shared view; a copy becomes the person's own view.
    lead.post(_views(bid), {"action": "save", "name": "Chicago dates", "cols": "event"})
    view.refresh_from_db()
    assert view.columns == ["due_date"] and view.owner is None
    copied = lead.post(_views(bid), {"action": "copy", "view": view.view_id, "name": ""})
    copy = GridView.objects.get(owner=team.lead, name="Chicago dates (copy)")
    assert copied.status_code == 302 and copied["Location"].endswith(f"?view={copy.view_id}")
    assert (copy.columns, copy.filters, copy.sort) == (view.columns, view.filters, view.sort)
    clash = lead.post(
        _views(bid), {"action": "copy", "view": view.view_id, "name": "Chicago dates (copy)"}
    )
    assert clash.status_code == 400 and 'id="copy-name-error"' in clash.content.decode()
    assert "Enter another name for the copy." in clash.content.decode()

    # Without the designation the view is neither listed nor opened.
    estimator = _client(team.estimator, team.estimator_secret)
    assert "Chicago dates" not in estimator.get(_grid(bid)).content.decode()
    assert estimator.get(_grid(bid), {"view": view.view_id}).status_code == 404
    with pytest.raises(gridviews.ViewRefused):
        gridviews.share_view(team.estimator, "calendar", "Mine", "Bid Manager", [], {}, "")
    assert estimator.get(share_url).status_code in (302, 403)


def test_b83d2a_header_and_key_column_in_view(team: Team) -> None:
    """11.2a: header rows and the key column stay in view on the register grids and the
    takeoff grid; the person's grid spacing applies to every grid."""
    bid = _calendar_bid(team, "SAMPLE-B83D2A-3")
    client = _client(team.estimator, team.estimator_secret)
    css = client.get(reverse("stylesheet")).content.decode()
    assert "table.grid thead { position: sticky; top: var(--bar);" in css  # below the B118 bar
    assert "table.grid tbody tr > :first-child" in css and "position: sticky; left: 0;" in css
    assert client.post(reverse("preferences"), {"grid_spacing": "Compact"}).status_code == 302
    for url in (_grid(bid), reverse("takeoff_grid", args=[bid.bid_id])):
        page = client.get(url).content.decode()
        assert '<table id="grid" class="grid">' in page or '<table class="grid">' in page
        assert 'data-spacing="compact"' in page
    page = client.get(_grid(bid), {"cols": "status"}).content.decode()
    assert _headers(page) == ["Event ID", "Status"]  # the key column is never left out
    assert re.search(r'value="event_id" checked disabled', page)
