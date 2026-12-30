"""T13b (design 8.9.4 Custom takeoff columns; AT-T42): the values on the lines, the formulas worked
out on each line, and the columns in the grid, the workbook and the exports. SAMPLE data only."""

import io
import json
from decimal import Decimal
from typing import Any
from xml.etree import ElementTree as ET

import pytest
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import ROOM, THREE, _line, _viewer

from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import aids, columnvalues, customcolumns, takeoffexports, workbook
from app.takeoff.columnvalues import Typed
from app.takeoff.models import BidTakeoffColumns, DetailLine, TakeoffValue

pytestmark = pytest.mark.django_db
COLUMNS: list[dict[str, Any]] = [
    {"name": "Coverage", "kind": "Number"},
    {"name": "Gallons", "kind": "Formula", "formula": "Quantity / Coverage"},
    {"name": "Paint", "kind": "Choice", "choices": [
        {"item": "SAMPLE primer", "number": "350"}, {"item": "SAMPLE enamel", "package": "PIPE"},
        {"item": "SAMPLE primer", "package": "MECH", "number": "400"}, {"item": "SAMPLE none"}]},
    {"name": "Paint gallons", "kind": "Formula", "formula": "QuantityWithWaste / Paint"},
    {"name": "Checked", "kind": "Checkmark"}, {"name": "Due", "kind": "Date"},
    {"name": "Remark", "kind": "Text"},
]  # fmt: skip


def _own(team: Team, sheet: Any, columns: list[dict[str, Any]] | None = None) -> None:
    version = customcolumns.save_columns(team.admin, columns or COLUMNS, reason="SAMPLE", base=0)
    BidTakeoffColumns.objects.create(
        bid=sheet.bid, columns=version.columns, company_version=version, created_by=team.admin
    )


def _measure(client: Any, url: str, tool: str, geometry: Any, **more: Any) -> str:
    body = {"tool": tool, "geometry": geometry, "package": "MECH", "confidence": "High",
            "description": f"SAMPLE {tool}", **more}  # fmt: skip
    made = _post(client, url, body)
    assert made.status_code == 201, made.content
    return str(made.json()["item_id"])


def _set(line: DetailLine, team: Team, **values: str) -> dict[tuple[int, str], str]:
    now = _texts(line)
    typed = [Typed(line.pk, k.replace("_", " "), now[k.replace("_", " ")], v)
             for k, v in values.items()]  # fmt: skip
    return columnvalues.save(line.bid, typed, by=team.estimator)[1]


def _cells(line: DetailLine) -> dict[str, columnvalues.Cell]:
    return {c.column["name"]: c for c in columnvalues.rows_for(line.bid, [line])[line.pk]}


def _texts(line: DetailLine) -> dict[str, str]:
    return {k: c.text for k, c in _cells(line).items()}


def test_at_t42_formulas_on_the_lines(team: Team) -> None:
    """AT-T42: Area / Coverage with 1,000 and 32 gives 31.25; a blank operand or a zero divisor
    gives Unknown (a refused formula and the CSV import: test_t13a_custom_columns)."""
    sheet, client, url = _viewer(team)
    columns = [{"name": "Area", "kind": "Number"}, {"name": "Coverage", "kind": "Number"},
               {"name": "Gallons", "kind": "Formula", "formula": "Area / Coverage"}]  # fmt: skip
    _own(team, sheet, columns)
    line = _line(sheet, _measure(client, url, "Count", {"marks": _pts((1, 1))}))
    assert _cells(line)["Gallons"].shown == "Unknown"
    assert _set(line, team, Area="1,000") == {}
    blank = _cells(line)["Gallons"].value
    assert blank is not None and blank.marker is Marker.UNKNOWN
    assert _set(line, team, Coverage="32") == {}
    assert _cells(line)["Gallons"].shown == "31.25"
    assert _set(line, team, Coverage="0") == {}
    assert _cells(line)["Gallons"].shown == "Unknown" and _texts(line)["Coverage"] == "0"
    assert _set(line, team, Coverage="") == {}
    assert _cells(line)["Coverage"].shown == "Unknown"  # cleared, not 0


def test_the_line_s_own_values_and_the_choice_of_its_package(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _own(team, sheet)
    room = {"outline": ROOM}  # 40 x 27 ft = 1080 SF
    area = _line(sheet, _measure(client, url, "Area", room, fields={"waste": "10"}))
    assert _set(area, team, Coverage="100", Paint="sample primer") == {}
    cells = _cells(area)
    assert cells["Gallons"].shown == "10.8"
    assert cells["Paint"].text == "SAMPLE primer"
    assert cells["Paint gallons"].shown == "2.97"  # 1080 x 1.1 / 400, the package's own number
    offered = [c["item"] for c in columnvalues.choices_for(COLUMNS[2], "MECH")]
    assert offered == ["SAMPLE primer", "SAMPLE none"]
    assert _set(area, team, Paint="SAMPLE none") == {}
    assert _cells(area)["Paint gallons"].shown == "Unknown"  # an item with no number
    for column, typed, says in (
        ("Paint", "SAMPLE enamel", "not a choice for MECH"), ("Coverage", "ten", "not a number"),
        ("Coverage", "1.23456", "4 decimal"), ("Due", "31/12/2026", "year-month-day"),
        ("Checked", "maybe", "ticked"), ("Remark", "x" * 501, "500 characters"),
    ):  # fmt: skip
        assert says in _set(area, team, **{column: typed})[area.pk, column]
    # one refused cell keeps every other one back
    refused = _set(area, team, Remark="SAMPLE", Due="soon")
    assert list(refused) == [(area.pk, "Due")] and _texts(area)["Remark"] == ""


def test_the_page_saves_and_never_overwrites_someone_else(team: Team) -> None:
    sheet, client, url = _viewer(team)
    page = reverse("takeoff_values", args=[sheet.bid_id])
    assert "no columns of your own" in client.get(page).content.decode()
    _own(team, sheet)
    line = _line(sheet, _measure(client, url, "Count", {"marks": _pts((1, 1), (9, 9))}))
    form = {"line": line.pk, **{f"o-{line.pk}-{i}": "" for i in (0, 2, 4, 5, 6)}}
    typed = {f"v-{line.pk}-0": "4", f"v-{line.pk}-4": "Yes", f"v-{line.pk}-5": "2026-12-31",
             f"v-{line.pk}-6": "SAMPLE <b>note</b>"}  # fmt: skip
    saved = client.post(page, {**form, **typed})
    assert saved.status_code == 302 and "4+values+saved" in saved.url
    shown = client.get(page).content.decode()
    assert ">0.5</td>" in shown and "SAMPLE &lt;b&gt;note" in shown and "checked" in shown
    # the same page posted again shows blanks as they were: refused, nothing changed
    late = client.post(page, {**form, f"v-{line.pk}-0": "8"})
    assert late.status_code == 400 and "changed by someone else" in late.content.decode()
    assert 'value="8"' in late.content.decode() and _texts(line)["Coverage"] == "4"
    assert (
        client.post(page, {"line": "999999", "o-999999-0": "", "v-999999-0": "1"}).status_code
        == 400
    )
    outsider = _client(team.admin, team.admin_secret)
    assert outsider.get(page).status_code == 403
    # the Takeoff page and the line page show them
    takeoff = client.get(reverse("takeoff_page", args=[sheet.bid_id])).content.decode()
    assert "<th>Gallons</th>" in takeoff and '<td class="custom num">0.5</td>' in takeoff
    own = client.get(reverse("takeoff_line", args=[sheet.bid_id, line.item_id])).content.decode()
    assert "<dt>Gallons</dt>" in own and f"?item={line.item_id}" in own


def test_a_line_made_from_another_keeps_the_values(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _own(team, sheet)
    run = _line(sheet, _measure(client, url, "Length", {"points": THREE}))
    values = {"Coverage": "5", "Paint": "SAMPLE primer", "Checked": "Yes", "Due": "2026-12-31"}
    assert _set(run, team, **values) == {}
    want = {**_texts(run)}
    again = _measure(client, url, "Length", {"points": THREE}, replaces=run.item_id)
    assert _texts(_line(sheet, again)) == want
    copy = _post(client, url, {"copy_as": again, "kind": "same", "description": "SAMPLE other"})
    assert copy.status_code == 201, copy.content
    copies = aids.copy_typical(_line(sheet, again), ["SAMPLE Floor 2"], by=team.estimator)
    assert _texts(copies[0]) == want
    parts = _post(client, url, {"split": again, "at": "1"}).json()["split"]
    assert [_texts(_line(sheet, p["item_id"])) for p in parts] == [want, want]
    made = DetailLine.objects.filter(bid=sheet.bid, description="SAMPLE other").get()
    assert _texts(made) == want
    # a superseded line is not changed
    assert "superseded" in _set(run, team, Coverage="6")[run.pk, "Coverage"]


def test_the_workbook_and_the_exports_hold_the_columns(team: Team) -> None:
    sheet, client, url = _viewer(team)
    before = workbook._detail([_line(sheet, _measure(client, url, "Area", {"outline": ROOM}))])[2]
    _own(team, sheet)
    line = DetailLine.objects.get(bid=sheet.bid)
    assert _set(line, team, Coverage="100", Remark="=1+1", Due="2026-12-31") == {}
    book = load_workbook(io.BytesIO(workbook.export_workbook(sheet.bid, "SAMPLE")))
    detail = book[workbook.DETAIL]
    heads = [c.value for c in detail[1]]
    fixed = len(workbook.DETAIL_HEADERS)
    assert heads[:fixed] == list(workbook.DETAIL_HEADERS)
    assert heads[fixed : fixed + 7] == [c["name"] for c in COLUMNS]
    cells = detail[2][fixed : fixed + 7]
    assert [c.value for c in cells][:2] == [100, 10.8]
    assert cells[3].value == "Unknown" and cells[5].value == "2026-12-31"
    assert cells[6].data_type == "s" and all(c.protection.locked for c in cells)
    # the row's fingerprint is of the fixed columns only, so the upload reads it as unchanged
    assert workbook._detail([line])[2] == before
    node = ET.fromstring(takeoffexports.to_xml(sheet.bid)).find("line")  # noqa: S314
    assert node is not None
    found = {c.get("name"): (c.text, c.get("marker")) for c in node.findall("column")}
    assert found["Gallons"] == ("10.8", None) and found["Paint gallons"] == ("Unknown", "Unknown")
    assert found["Remark"] == ("=1+1", None)
    tables: Any = takeoffexports.summary_context(sheet.bid)["custom"]
    assert [len(t["names"]) for t in tables] == [6, 1]
    assert tables[0]["rows"][0][1][1] == "10.8"
    assert takeoffexports.to_pdf(sheet.bid)[:5] == b"%PDF-"


def test_a_number_is_a_tracked_value(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _own(team, sheet)
    line = _line(sheet, _measure(client, url, "Count", {"marks": _pts((1, 1))}))
    assert _set(line, team, Coverage="-2.5") == {}
    row = TakeoffValue.objects.get(line=line)
    number: Tracked = getattr(row, "number")  # noqa: B009
    assert (number.value, number.marker) == (Decimal("-2.5"), Marker.NONE)
    assert json.dumps(_texts(line)["Coverage"]) == '"-2.5"'
