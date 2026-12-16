"""B83d2b2: split view on the takeoff grid, quote leveling and compliance pages (design
11.2a "Split view", 11.6 Accessibility). SAMPLE data only.

Done when: test_b83d2b2_pickers_offer_current_files_of_own_bid,
test_b83d2b2_chosen_pdf_opens_beside_the_grid, test_b83d2b2_refuses_other_files_beside_picker
and test_b83d2b2_asset_signed_in_only.
"""

import html as htmllib
import re

import pytest
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import _bid as _plain_bid
from test_b34_takeoff import team  # noqa: F401
from test_b39b_manual import _bid
from test_b39c_grid import _fields, _row

from app.core.models import BidFile
from app.estimating.models import Bid
from app.takeoff.models import DetailLine

pytestmark = pytest.mark.django_db


def _file(bid: Bid, name: str, revision: int = 1, superseded: bool = False) -> BidFile:
    """A SAMPLE register row (the scan and store path is B13a's, tested there)."""
    return BidFile.objects.create(
        bid_ref=str(bid.bid_id), name=name, revision=revision, superseded=superseded,
        sha256=f"{name}{revision}".encode().hex().ljust(64, "0")[:64], size=10,
        uploaded_by="SAMPLE", path=f"{bid.bid_id}/sample-{revision}",
    )  # fmt: skip


def _pages(bid: Bid) -> list[str]:
    """The three split-view pages: takeoff grid, quote leveling, compliance."""
    return [
        reverse("takeoff_grid", args=[bid.bid_id]),
        reverse("bid_grid", args=[bid.bid_id, "quotes"]),
        reverse("bid_grid", args=[bid.bid_id, "compliance"]),
    ]


def _offered(page: str) -> set[str]:
    found = re.search(r'<select name="doc" id="doc"[^>]*>(.*?)</select>', page, re.S)
    assert found is not None
    return set(re.findall(r'<option value="(\d+)"', found.group(1)))


def _download(f: BidFile) -> str:
    return reverse("bid_file_download", kwargs={"bid_ref": f.bid_ref, "file_id": f.file_id})


def _setup(team: Team) -> tuple[Bid, Bid, dict[str, BidFile]]:  # noqa: F811
    bid = _bid(team)
    other = _plain_bid(team, "SAMPLE-B83D2B2-OTHER")
    files = {
        "old": _file(bid, "SAMPLE plan M-101.pdf", 1, superseded=True),
        "plan": _file(bid, "SAMPLE plan M-101.pdf", 2),
        "quote": _file(bid, "SAMPLE supplier quote.xlsx"),
        "other": _file(other, "SAMPLE other bid plan.pdf"),
    }
    return bid, other, files


def test_b83d2b2_pickers_offer_current_files_of_own_bid(team: Team) -> None:  # noqa: F811
    """Each of the three pages offers only the bid's current files, by name."""
    bid, _other, files = _setup(team)
    client = _client(team.estimator, team.estimator_secret)
    current = BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False)
    expected = {str(f.file_id) for f in current}  # the sheet's PDF, the plan and the quote
    assert {str(files["plan"].file_id), str(files["quote"].file_id)} < expected
    for url in _pages(bid):
        r = client.get(url)
        assert r.status_code == 200, url
        page = r.content.decode()
        assert '<label for="doc">Show a document beside the grid</label>' in page
        assert _offered(page) == expected
        assert 'id="split-doc"' not in page and "split-on" not in page
    # Other register grids are left as they were.
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "documents"])).content.decode()
    assert 'name="doc"' not in page


def test_b83d2b2_chosen_pdf_opens_beside_the_grid(team: Team) -> None:  # noqa: F811
    """A chosen PDF opens beside the grid through the checked download and the PDF.js
    module; another file type gets a link only; ?doc= survives the grid's own forms."""
    bid, _other, files = _setup(team)
    client = _client(team.estimator, team.estimator_secret)
    plan, quote = files["plan"], files["quote"]
    module = reverse("takeoff_asset", args=["splitview.mjs"])
    for url in _pages(bid):
        page = htmllib.unescape(client.get(f"{url}?doc={plan.file_id}").content.decode())
        assert 'class="split split-on"' in page and 'id="split-doc"' in page
        assert f'data-pdf="{_download(plan)}"' in page
        assert f'<script type="module" src="{module}">' in page
        assert f'href="{_download(plan)}" id="split-download"' in page
        assert f'<option value="{plan.file_id}" selected>' in page
        assert "Previous page" in page and "Next page" in page
        page = client.get(f"{url}?doc={quote.file_id}").content.decode()
        assert f'href="{_download(quote)}" id="split-download"' in page
        assert "data-pdf=" not in page and module not in page
    # The register grid keeps the document through filter, sort and Columns shown.
    url = reverse("bid_grid", args=[bid.bid_id, "quotes"])
    page = client.get(f"{url}?doc={plan.file_id}").content.decode()
    hidden = f'<input type="hidden" name="doc" value="{plan.file_id}">'
    filter_form = page.split('id="grid-filter"', 1)[1].split("</form>", 1)[0]
    columns_form = page.split('id="choose-columns"', 1)[1].split("</form>", 1)[0]
    assert hidden in filter_form and hidden in columns_form
    assert f"&amp;doc={plan.file_id}" in filter_form  # the sort links
    # The takeoff grid's POST goes to the URL with its query, so the document stays.
    url = reverse("takeoff_grid", args=[bid.bid_id])
    r = client.post(f"{url}?doc={plan.file_id}", _fields([_row()]))
    assert r.status_code == 200 and DetailLine.objects.filter(bid=bid).count() == 1
    assert f'data-pdf="{_download(plan)}"' in r.content.decode()


def test_b83d2b2_refuses_other_files_beside_picker(team: Team) -> None:  # noqa: F811
    """Another bid's file, a superseded revision or an unknown ID is refused beside the
    picker (field-error, role alert, aria-describedby) and no link to it appears."""
    bid, _other, files = _setup(team)
    client = _client(team.estimator, team.estimator_secret)
    cases = {
        str(files["other"].file_id): "not a current file of this bid",
        str(files["old"].file_id): "earlier revision that a newer upload replaced",
        "999999": "not a current file of this bid",
        "abc": "not a current file of this bid",
    }
    for url in _pages(bid):
        for doc, wrong in cases.items():
            page = htmllib.unescape(client.get(f"{url}?doc={doc}").content.decode())
            assert 'aria-invalid="true" aria-describedby="doc-error"' in page, (url, doc)
            fix = re.search(r'<span class="field-error" id="doc-error" role="alert">(.*?)</span>',
                            page)  # fmt: skip
            assert fix is not None and wrong in fix.group(1)
            assert fix.group(1).endswith(
                "Choose one of this bid's current files from the list, or No document."
            )
            assert 'id="split-doc"' not in page and "split-on" not in page
            assert _download(files["other"]) not in page
            assert _download(files["old"]) not in page


def test_b83d2b2_asset_signed_in_only(team: Team) -> None:  # noqa: F811
    """The split-view module is served from the fixed asset list to a signed-in person."""
    url = reverse("takeoff_asset", args=["splitview.mjs"])
    client = _client(team.estimator, team.estimator_secret)
    r = client.get(url)
    assert r.status_code == 200 and r["Content-Type"] == "text/javascript"
    assert b"split-pdf" in b"".join(r.streaming_content)  # type: ignore[attr-defined]
    out = Client().get(url)
    assert out.status_code == 302 and "/accounts/login/" in out["Location"]
