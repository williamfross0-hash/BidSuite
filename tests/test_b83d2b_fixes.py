"""B83d2b1: errors that say the fix (design 11.2a "Errors that say the fix", 11.6
Accessibility) on the register grids (row form and cell autosave), the takeoff grid and the
manual line form. SAMPLE data only.

Done when: test_b83d2b_grid_row_form_says_the_fix, test_b83d2b_cell_autosave_says_the_fix,
test_b83d2b_takeoff_grid_says_the_fix and test_b83d2b_line_form_says_the_fix.
"""

import html as htmllib
import re

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import _bid as _plain_bid
from test_b34_takeoff import team  # noqa: F401
from test_b39b_manual import _bid, _form, _post
from test_b39c_grid import _bad_cells, _cell, _fields, _row

from app.core import fixes
from app.estimating import grids
from app.estimating.models import CalendarEvent
from app.takeoff import grid

pytestmark = pytest.mark.django_db
EVENT = {"event_id": "E-01", "event": "Site Visit", "due_tz": "America/Chicago"}


def _text(page: str) -> str:
    return htmllib.unescape(page)


def _beside(page: str, field_id: str) -> str:
    """The fix shown beside a field: the field points to it with aria-describedby."""
    assert f'aria-describedby="{field_id}-error"' in page
    found = re.search(rf'<span class="field-error" id="{re.escape(field_id)}-error"[^>]*>(.*?)'
                      r"</span>", page, re.S)  # fmt: skip
    assert found is not None, field_id
    return _text(found.group(1))


def test_b83d2b_fix_wording() -> None:
    """Each engine message becomes "<Header>: <what is wrong>. <What to enter>.", keeping the
    engine's words (11.2a: "Raw quantity must be a number above 0, or Unknown with an RFI")."""
    lead = grids.GRIDS["calendar"].column("lead_days")
    tz = grids.GRIDS["calendar"].column("due_tz")
    event = grids.GRIDS["calendar"].column("event")
    assert lead is not None and tz is not None and event is not None
    assert fixes.grid_fix(lead, "a whole number of 1 or more, or blank for Unknown") == (
        "Lead Time (days): the value is not accepted. Enter a whole number of 1 or more, or "
        "blank for Unknown."
    )
    assert fixes.grid_fix(tz, "required") == (
        "Time Zone: required, and nothing was entered. Enter a time zone name such as "
        "America/New_York."
    )
    said = fixes.grid_fix(event, "not one of the listed values")
    assert said.startswith(f"{event.header}: not one of the listed values. Choose one of: ")
    assert said.endswith("Site Visit, Addenda Check, Quote Cutoff, Surety Request, Price "
                         "Approval, Sign-off, Delivery.")  # fmt: skip
    assert fixes.takeoff_fix("Raw Quantity", "Raw Quantity is required") == (
        'Raw Quantity is required. Enter a number above 0, or "Unknown" with an RFI in Linked '
        "RFI ID, or leave it blank and give a Formula or Dimensions."
    )
    assert fixes.row_fix("refused by the database: SAMPLE") == (
        "This row was not saved: refused by the database: SAMPLE. Change the values the "
        "message names and save again."
    )


def test_b83d2b_grid_row_form_says_the_fix(team: Team) -> None:  # noqa: F811
    """A refused row-form save keeps the typed values and puts each column's fix next to its
    field (class field-error, role alert, the field's aria-describedby)."""
    bid = _plain_bid(team, "SAMPLE-B83D2B-1")
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_grid_new", args=[bid.bid_id, "calendar"])
    r = client.post(url, {**EVENT, "lead_days": "0", "due_tz": "Mars/Base", "event": "Party"})
    page = r.content.decode()
    assert r.status_code == 400 and not CalendarEvent.objects.filter(bid=bid).exists()
    assert "not an IANA time zone name" in page  # the engine's words are kept (B19a test)
    assert _beside(page, "id_lead_days") == (
        "Lead Time (days): the value is not accepted. Enter a whole number of 1 or more, or "
        "blank for Unknown."
    )
    assert _beside(page, "id_due_tz").startswith(
        "Time Zone: not an IANA time zone name (for example America/New_York). Enter a time "
        "zone name such as America/New_York"
    )
    listed = ": not one of the listed values. Choose one of: Questions Due"
    assert listed in _beside(page, "id_event")
    assert 'role="alert">Lead Time (days)' in page
    assert 'value="Mars/Base"' in page  # what was typed stays to be corrected
    ok = client.post(url, EVENT)
    assert ok.status_code == 302 and CalendarEvent.objects.filter(bid=bid).count() == 1
    form = client.get(reverse("bid_grid_row", args=[bid.bid_id, "calendar", "E-01"]))
    assert "field-error" not in form.content.decode()


def test_b83d2b_cell_autosave_says_the_fix(team: Team) -> None:  # noqa: F811
    """A refused cell save (B83b) answers with the column's fix, which the page shows in a
    row beside the cell (role alert, aria-describedby); the saved value is unchanged."""
    bid = _plain_bid(team, "SAMPLE-B83D2B-2")
    client = _client(team.estimator, team.estimator_secret)
    assert client.post(reverse("bid_grid_new", args=[bid.bid_id, "calendar"]), EVENT).status_code
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "calendar"])).content.decode()
    version = re.search(r'data-row="E-01" data-version="(\d*)"', page)
    assert version is not None
    assert "function fix(tr,td,text)" in page and "aria-describedby" in page
    cell = reverse("bid_grid_cell", args=[bid.bid_id, "calendar"])
    r = client.post(cell, {"row": "E-01", "column": "lead_days", "value": "0",
                           "row_version": version.group(1)})  # fmt: skip
    assert r.status_code == 400
    assert r.json() == {
        "error": "Lead Time (days): the value is not accepted. Enter a whole number of 1 or "
        "more, or blank for Unknown.",
        "column": "lead_days",
    }
    r = client.post(cell, {"row": "E-01", "column": "due_tz", "value": "",
                           "row_version": version.group(1)})  # fmt: skip
    assert r.status_code == 400 and r.json()["error"].startswith(
        "Time Zone: required, and nothing was entered. Enter a time zone name"
    )
    event = CalendarEvent.objects.get(bid=bid, event_id="E-01")
    assert event.due_tz == "America/Chicago"


def test_b83d2b_takeoff_grid_says_the_fix(team: Team) -> None:  # noqa: F811
    """A kept takeoff grid row marks its bad cells as before (td class bad with the title,
    then the input) and puts each cell's fix inside the cell, after the input."""
    bid = _bid(team)
    client = _client(team.estimator, team.estimator_secret)
    rows = [_row(Raw_Quantity="0", Description="SAMPLE zero"), _row(Unit="FT")]
    r = client.post(reverse("takeoff_grid", args=[bid.bid_id]), _fields(rows))
    page = r.content.decode()
    assert r.status_code == 400
    assert _bad_cells(page) == {_cell(1, "Raw Quantity"), _cell(2, "Unit")}
    assert _beside(page, _cell(1, "Raw Quantity")) == (
        'Raw Quantity: a quantity of 0 is refused: enter "Unknown" with an RFI. Enter a number '
        'above 0, or "Unknown" with an RFI in Linked RFI ID, or leave it blank and give a '
        "Formula or Dimensions."
    )
    unit = _beside(page, _cell(2, "Unit"))
    assert unit.startswith("Unit must be one of: ") and unit.endswith(
        "Choose a unit from the list."
    )
    assert "Unit" in grid.HEADERS  # the row problems column still lists the engine's words
    assert "Unit must be one of" in page.split('class="row-msg"')[2]


def test_b83d2b_line_form_says_the_fix(team: Team) -> None:  # noqa: F811
    """The manual line form keeps its #error summary and puts the fix next to the field the
    refusal names; a refusal naming no field stays in the summary only."""
    bid = _bid(team)
    client = _client(team.estimator, team.estimator_secret)
    status, page = _post(client, bid, _form(quantity="0"))
    assert status == 400 and 'id="error"' in page and "never 0" in page
    assert 'href="#quantity-error"' in page
    assert _beside(page, "quantity") == (
        "Raw Quantity: a quantity is never 0: enter Unknown with an RFI, or Known zero. Enter "
        'a number above 0, or "Unknown" with an RFI in Linked RFI ID, or leave it blank and '
        "give a Formula or Dimensions."
    )
    status, page = _post(client, bid, _form(quantity_m="Unknown"))
    assert status == 400 and _beside(page, "linked_rfi_id").startswith(
        "Linked RFI ID: an Unknown quantity needs a linked RFI (8.2, 8.7a). Enter the RFI ID"
    )
    status, page = _post(client, bid, _form(source_document="", quantity="4"))
    assert status == 400 and _beside(page, "source_document").startswith(
        "Source: cite a registered drawing sheet"
    )
    status, page = _post(client, bid, _form(waste="lots", quantity="4"))
    assert status == 400 and _beside(page, "waste").startswith("Waste % must be a number")
    status, page = _post(client, bid, _form(description="", quantity="4"))
    assert status == 400 and _beside(page, "description").startswith("Description: a")
    assert page.count('class="field-error"') == 1
