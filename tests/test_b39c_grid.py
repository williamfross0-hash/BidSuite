"""B39c: manual takeoff entry, part 2 (design 8.7a "Grid", 8.7, 11.2a): the manual-entry grid
and the bid's Takeoff page.

Done when: AT-T25 and AT-T27 pass in full. The form parts are in tests/test_b39b_manual.py;
the grid parts are test_at_t25_grid_lines_get_item_ids (grid lines get permanent Item IDs and
appear in Takeoff Detail, QA and the workbook) and test_at_t27_grid_rows_with_errors_stay
(rows with errors stay marked and unsaved while correct rows save). SAMPLE data only.
"""

import io
import re
from decimal import Decimal

import openpyxl
import pytest
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import _bid as _plain_bid
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _pts, _register, _save
from test_b36_detail import _q
from test_b39b_manual import _bid, _rfi
from test_b51c_pages import _refused_to_others

from app.core.models import ChangeLog
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.takeoff import grid, qa
from app.takeoff.detail import line_from_measurement
from app.takeoff.models import DetailLine, LineEntry, Sheet
from app.takeoff.workbook import export_workbook

pytestmark = pytest.mark.django_db


def _row(**cells: str) -> dict[str, str]:
    """A valid SAMPLE grid row (header names with underscores for spaces and slashes)."""
    base = {
        "Package": "MECH", "Description": "SAMPLE 2 in pipe", "Measurement_Method": "Counted",
        "Raw_Quantity": "4", "Unit": "EA", "Confidence": "Medium",
        "Source_Document": "SAMPLE owner quantity list", "Source_Reason": "SAMPLE item 7",
    }  # fmt: skip
    return {k.replace("_", " "): v for k, v in (base | cells).items()}


def _fields(rows: list[dict[str, str]], action: str = "save", **extra: str) -> dict[str, str]:
    post = {"rows": str(len(rows)), "action": action, **extra}
    for n, row in enumerate(rows, start=1):
        for header, value in row.items():
            post[f"r{n}-c{grid.HEADERS.index(header)}"] = value
    return post


def _url(bid: Bid) -> str:
    return reverse("takeoff_grid", args=[bid.bid_id])


def _bad_cells(html: str) -> set[str]:
    """The input names of the marked cells on the page."""
    return set(re.findall(r'<td class="bad"[^>]*><input name="(r\d+-c\d+)"', html))


def _cell(n: int, header: str) -> str:
    return f"r{n}-c{grid.HEADERS.index(header)}"


def _checked_sheet(bid: Bid) -> Sheet:
    sheet = bid.sheets.first()
    assert sheet is not None
    return sheet


def test_at_t27_grid_rows_with_errors_stay(team: Team) -> None:  # noqa: F811
    bid = _bid(team)
    _rfi(bid, team)
    unchecked = _register(team, "SAMPLE PLAN WITHOUT A SCALE CHECK")
    sheet = _checked_sheet(bid)
    rows = [
        _row(Description="SAMPLE valves"),                                     # 1 saves
        _row(Unit="FT"),                                                       # 2 not on the list
        _row(Raw_Quantity="0"),                                                # 3 never 0
        _row(Raw_Quantity="Unknown"),                                          # 4 no RFI
        _row(Source_Document="", Source_Reason=""),                            # 5 no source
        _row(Measurement_Method="Scaled", Sheet=str(unchecked)),               # 6 no scale check
        _row(Raw_Quantity="", Formula_or_Dimensions="12 apples", Unit="LF"),   # 7 unreadable
        _row(Description="SAMPLE flanges", Raw_Quantity="Unknown",
             Linked_RFI_ID="RFI-SAMPLE-39", Confidence="High"),                # 8 saves, capped
        _row(Description="SAMPLE scaled run", Measurement_Method="Scaled", Unit="LF",
             Raw_Quantity="", Formula_or_Dimensions="12'-6\" + 7'-6\"", Sheet=str(sheet),
             Source_Document="", Source_Reason="", Confidence="High"),       # 9 saves
    ]  # fmt: skip
    client = _client(team.estimator, team.estimator_secret)
    response = client.post(_url(bid), _fields(rows))
    html = response.content.decode()
    assert response.status_code == 400 and "6 rows not saved" in html
    # the correct rows saved and got their Item IDs; the others were not saved
    saved = list(DetailLine.objects.filter(bid=bid).order_by("item_id"))
    assert [(x.item_id, x.description) for x in saved] == [
        ("MECH-0001", "SAMPLE valves"), ("MECH-0002", "SAMPLE flanges"),
        ("MECH-0003", "SAMPLE scaled run"),
    ]  # fmt: skip
    for item_id in ("MECH-0001", "MECH-0002", "MECH-0003"):
        assert item_id in html.split('id="saved"')[1].split("</div>")[0]
    # a line with no drawing sheet is capped at Medium; the sheet line keeps High
    assert (saved[1].confidence, _q(saved[1]).marker) == ("Medium", Marker.UNKNOWN)
    assert (saved[2].confidence, _q(saved[2]).value, saved[2].formula) == (
        "High", Decimal("20.0000"), "12'-6\" + 7'-6\"")  # fmt: skip
    assert saved[2].sheet_id == sheet.pk and saved[2].sheet_ref == str(sheet)
    # the rows with errors stay on the grid, renumbered 1-6, with the bad cells marked
    assert _bad_cells(html) == {
        _cell(1, "Unit"), _cell(2, "Raw Quantity"), _cell(3, "Linked RFI ID"),
        _cell(4, "Source Document"), _cell(4, "Source Reason"), _cell(5, "Sheet"),
        _cell(6, "Formula or Dimensions"), _cell(6, "Raw Quantity"),
    }  # fmt: skip
    assert 'name="r1-c' in html and 'value="FT"' in html and "12 apples" in html
    assert "Unit must be one of" in html and "no scale check yet" in html
    assert "formula refused" in html and "(8.7a Source)" in html
    # fixed and saved again: they save with the next Item IDs, the first ones never change
    fixed = [_row(Description=f"SAMPLE fixed {n}") for n in range(1, 3)]
    response = client.post(_url(bid), _fields(fixed))
    assert response.status_code == 200 and "not saved" not in response.content.decode()
    assert list(
        DetailLine.objects.filter(bid=bid).order_by("item_id").values_list("item_id", flat=True)
    ) == ["MECH-0001", "MECH-0002", "MECH-0003", "MECH-0004", "MECH-0005"]


def test_at_t25_grid_lines_get_item_ids(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "Imperial", "MECH", "PLMB")
    rows = [
        _row(Description="SAMPLE grid pipe", Measurement_Method="Written Dimension", Unit="LF",
             Raw_Quantity="", Formula_or_Dimensions="3 x 20'", Confidence="Low",
             System="SAMPLE PG", Waste_pct="0.05"),
        _row(Package="PLMB", Description="SAMPLE grid fixtures"),
    ]  # fmt: skip
    rows[0]["Waste %"] = rows[0].pop("Waste pct")
    typed = [grid.row_of(n, [r.get(h, "") for h in grid.HEADERS])
             for n, r in enumerate(rows, start=1)]  # fmt: skip
    checked = grid.save_rows(bid, typed, by=team.estimator)
    assert grid.problems(checked) == []
    pipe, fixtures = (r.line for r in checked)
    assert pipe is not None and fixtures is not None
    assert (pipe.item_id, fixtures.item_id) == ("MECH-0001", "PLMB-0001")
    assert (_q(pipe).value, pipe.formula) == (Decimal("60.0000"), "3 x 20'")
    assert pipe.system == "SAMPLE PG"
    assert getattr(pipe, "waste").value == Decimal("0.05")  # noqa: B009
    entry = LineEntry.objects.get(line=pipe)
    assert (entry.way, entry.source_document) == ("Manual entry", "SAMPLE owner quantity list")
    assert ChangeLog.objects.filter(source="Manual entry", person=str(team.estimator.pk)).exists()
    # QA: the Low-confidence grid line is listed
    low = next(r for r in qa.run(bid).rows if r.name == qa.LOW)
    assert any(pipe.item_id in d for d in low.details)
    # the workbook carries both lines with their Item IDs
    ws = openpyxl.load_workbook(io.BytesIO(export_workbook(bid, "sample")))["Takeoff Detail"]
    assert {pipe.item_id, fixtures.item_id} <= {c.value for c in ws["A"]}
    # Takeoff Detail on the bid's Takeoff page: how each line was entered and its source
    page = (
        _client(team.estimator, team.estimator_secret)
        .get(reverse("takeoff_page", args=[bid.bid_id]))
        .content.decode()
    )
    row = page.split(f'data-item="{pipe.item_id}"')[1].split("</tr>")[0]
    assert "Manual entry" in row and "SAMPLE owner quantity list (SAMPLE item 7)" in row
    assert "60 LF" in row and reverse("takeoff_line", args=[bid.bid_id, pipe.item_id]) in row


def test_grid_paste_and_page(team: Team) -> None:  # noqa: F811
    bid = _bid(team)
    url = _url(bid)
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(url).content.decode()
    for header in grid.HEADERS:
        assert f"<th>{header}</th>" in page, header
    assert '<datalist id="list-methods">' in page and '<option value="Scaled">' in page
    assert '<datalist id="list-packages"><option value="MECH">' in page
    assert 'id="save"' in page and page.count("<strong>") == 1  # one main action
    text = "\t".join(grid.HEADERS) + "\r\n" + "\n".join(
        "\t".join(_row(Description=f"SAMPLE pasted {n}").get(h, "") for h in grid.HEADERS)
        for n in (1, 2)
    )  # fmt: skip
    response = client.post(url, _fields([_row(Description="SAMPLE typed")], "paste", paste=text))
    html = response.content.decode()
    assert response.status_code == 200 and not DetailLine.objects.filter(bid=bid).exists()
    for n, desc in enumerate(("SAMPLE typed", "SAMPLE pasted 1", "SAMPLE pasted 2"), start=1):
        assert f'name="{_cell(n, "Description")}" value="{desc}"' in html
    assert 'name="rows" value="10"' in html
    _refused_to_others(team, url, _fields([_row()]))
    assert not DetailLine.objects.filter(bid=bid).exists()


def test_takeoff_page_three_paths(team: Team) -> None:  # noqa: F811
    bid = _bid(team)
    sheet = _checked_sheet(bid)
    url = reverse("takeoff_page", args=[bid.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    m = _save(sheet, team, "Count", {"marks": _pts((10, 10))}, description="SAMPLE valve")
    measured = line_from_measurement(m, confidence="High", by=team.estimator)
    page = client.get(url).content.decode()
    # title and label, then the one main action, then the three paths and the lines
    assert page.index('id="label"') < page.index('id="main-action"') < page.index('id="measure"')
    viewer = reverse("takeoff_sheet_viewer", args=[bid.bid_id, sheet.pk])
    assert f'id="main-action" href="{viewer}"><strong>Measure on screen</strong>' in page
    for name in ("takeoff_workbook_download", "takeoff_workbook_upload", "takeoff_line_new",
                 "takeoff_grid"):  # fmt: skip
        assert reverse(name, args=[bid.bid_id]) in page, name
    row = page.split(f'data-item="{measured.item_id}"')[1].split("</tr>")[0]
    assert "Measured on screen" in row and f"Sheet {sheet}" in row
    # the QA Checks page now points to the Takeoff page
    qa_page = client.get(reverse("takeoff_qa", args=[bid.bid_id])).content.decode()
    assert url in qa_page and "takeoff_workbook_download" not in qa_page
    # only the bid team opens the page
    for user, secret in ((team.outsider, team.outsider_secret), (team.admin, team.admin_secret)):
        assert _client(user, secret).get(url).status_code == 403
    out = Client().get(url)
    assert out.status_code == 302 and "/accounts/login/" in out["Location"]


def test_takeoff_page_teaches_when_empty(team: Team) -> None:  # noqa: F811
    bid = _plain_bid(team, "SAMPLE-B39C-001")
    page = (
        _client(team.estimator, team.estimator_secret)
        .get(reverse("takeoff_page", args=[bid.bid_id]))
        .content.decode()
    )
    grid_url = reverse("takeoff_grid", args=[bid.bid_id])
    assert f'id="main-action" href="{grid_url}"><strong>Enter lines by hand</strong>' in page
    assert "No drawing sheets are on the Sheet Register yet" in page
    assert "No takeoff lines yet" in page
