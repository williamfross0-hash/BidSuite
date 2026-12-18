"""B83e: picking a document beside the takeoff grid keeps the rows typed and not saved
(Bill's follow-up to B83d2b2; design 11.2a "Split view", "Autosave and drafts"). SAMPLE data
only.

Done when: test_b83e_show_keeps_unsaved_rows, test_b83e_picker_inside_the_grid_form,
test_b83e_document_follows_every_post and test_b83e_register_grids_wait_for_cell_saves.
"""

import html as htmllib
import re

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b39b_manual import _bid
from test_b39c_grid import _fields, _row
from test_b83d2b2_splitview import _download, _file

from app.estimating.models import Bid
from app.takeoff import grid
from app.takeoff.models import DetailLine

pytestmark = pytest.mark.django_db


def _url(bid: Bid) -> str:
    return reverse("takeoff_grid", args=[bid.bid_id])


def _cell(page: str, row: int, header: str) -> str:
    """The value drawn in one grid input (row counted from 1)."""
    name = f"r{row}-c{grid.HEADERS.index(header)}"
    found = re.search(rf'<input name="{name}" value="([^"]*)"', page)
    assert found is not None, name
    return htmllib.unescape(found.group(1))


def test_b83e_show_keeps_unsaved_rows(team: Team) -> None:  # noqa: F811
    """Show posts the typed rows with the choice: the document changes, every typed row is
    drawn again as typed (a bad one too, unmarked) and nothing is saved."""
    bid = _bid(team)
    plan = _file(bid, "SAMPLE plan M-201.pdf")
    quote = _file(bid, "SAMPLE supplier quote.xlsx")
    client = _client(team.estimator, team.estimator_secret)
    rows = [_row(Description="SAMPLE typed row one"),
            _row(Description="SAMPLE typed row two", Raw_Quantity="")]  # fmt: skip
    for doc, shown in ((plan, f'data-pdf="{_download(plan)}"'),
                       (quote, f'href="{_download(quote)}" id="split-download"')):  # fmt: skip
        r = client.post(_url(bid), _fields(rows, action="show", doc=str(doc.file_id)))
        assert r.status_code == 200
        page = r.content.decode()
        assert shown in htmllib.unescape(page) and 'class="split split-on"' in page
        assert f'<option value="{doc.file_id}" selected>' in page
        assert _cell(page, 1, "Description") == "SAMPLE typed row one"
        assert _cell(page, 2, "Description") == "SAMPLE typed row two"
        assert _cell(page, 2, "Raw Quantity") == ""
        assert 'class="bad"' not in page and 'id="kept"' not in page
    # No document: the rows still stay, and still nothing is saved.
    r = client.post(_url(bid), _fields(rows, action="show", doc=""))
    page = r.content.decode()
    assert 'id="split-doc"' not in page and _cell(page, 1, "Description") == "SAMPLE typed row one"
    assert DetailLine.objects.filter(bid=bid).count() == 0


def test_b83e_picker_inside_the_grid_form(team: Team) -> None:  # noqa: F811
    """On the takeoff grid the picker is part of the grid form (no GET form of its own), after
    Save rows, so Enter in a cell still saves; its Show button is action "show"."""
    bid = _bid(team)
    _file(bid, "SAMPLE plan M-201.pdf")
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(_url(bid)).content.decode()
    form = page.split('<form method="post" id="grid-form">', 1)[1].split("</form>", 1)[0]
    assert '<form method="get" id="doc-pick"' not in page
    assert '<select name="doc" id="doc"' in form
    assert '<button type="submit" name="action" value="show" id="doc-show">Show</button>' in form
    buttons = re.findall(r'<button type="submit" name="action" value="(\w+)"', form)
    assert buttons[0] == "save" and "show" in buttons
    assert "Rows you have typed stay in the grid until you save them." in form


def test_b83e_document_follows_every_post(team: Team) -> None:  # noqa: F811
    """A save or paste takes the document from the posted picker; a post without one keeps
    ?doc= from its URL (B83d2b2); a refused choice is said beside the picker, rows kept."""
    bid = _bid(team)
    old = _file(bid, "SAMPLE plan M-201.pdf", revision=1, superseded=True)
    plan = _file(bid, "SAMPLE plan M-201.pdf", revision=2)
    client = _client(team.estimator, team.estimator_secret)
    r = client.post(_url(bid), _fields([_row()], doc=str(plan.file_id)))
    assert r.status_code == 200 and DetailLine.objects.filter(bid=bid).count() == 1
    assert f'data-pdf="{_download(plan)}"' in htmllib.unescape(r.content.decode())
    r = client.post(f"{_url(bid)}?doc={plan.file_id}", _fields([], action="paste", doc=""))
    assert 'id="split-doc"' not in r.content.decode()
    r = client.post(f"{_url(bid)}?doc={plan.file_id}", _fields([], action="paste"))
    assert 'id="split-doc"' in r.content.decode()
    r = client.post(_url(bid), _fields([_row(Description="SAMPLE kept")], action="show",
                                       doc=str(old.file_id)))  # fmt: skip
    page = htmllib.unescape(r.content.decode())
    assert "earlier revision that a newer upload replaced" in page
    assert 'id="split-doc"' not in page and _cell(page, 1, "Description") == "SAMPLE kept"
    assert DetailLine.objects.filter(bid=bid).count() == 1


def test_b83e_register_grids_wait_for_cell_saves(team: Team) -> None:  # noqa: F811
    """Quote leveling and compliance keep their GET picker (each cell saves itself when it
    loses focus, B83b); the page holds a document change until every cell save is done and
    stays put when one is refused."""
    bid = _bid(team)
    _file(bid, "SAMPLE plan M-201.pdf")
    client = _client(team.estimator, team.estimator_secret)
    for key in ("quotes", "compliance"):
        page = client.get(reverse("bid_grid", args=[bid.bid_id, key])).content.decode()
        assert '<form method="get" id="doc-pick" class="split-pick">' in page, key
        # B98: the script carries the request's CSP nonce.
        script = re.split(r'<script nonce="[^"]+">\(function\(\)\{var t=', page, maxsplit=1)[1]
        script = script.split("</script>", 1)[0]
        assert "getElementById('doc-pick')" in script
        assert "pending++" in script and "pending--;settle();" in script
        assert "Saving your change first" in script
        assert "The document was not changed because a cell was not saved" in script
