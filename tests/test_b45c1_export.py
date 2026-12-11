"""B45c1: the Purchasing workbook export (design 9.2a, 9.2b "Import and export", 9.5).

Done when (B45c1 part of B45c; AT-P2 and the AT-P6 import half are B45c2):
- test_b45c1_eight_sheets_banner_and_identification,
- test_b45c1_control_block_and_search_selector,
- test_b45c1_quotes_show_price_and_cost_read_only,
- test_b45c1_agent_baseline_per_editable_field.
SAMPLE data only.
"""

import io
import re
from typing import Any

import pytest
from openpyxl import load_workbook
from test_b18a_steps import Team
from test_b20a_estimate import team  # noqa: F401
from test_b43_vendors_quotes import _started
from test_b44b_flowdowns import _package
from test_b45b_costrules import _d, _priced, _quote

from app.estimating.models import Bid, BidCategory
from app.exports.xlsx import read_workbook
from app.purchasing.contracts import SearchMode
from app.purchasing.flowdowns import add_flowdown
from app.purchasing.models import FieldBaseline, PurchasingWorkbook
from app.purchasing.quoteprices import COMPLETE, set_price
from app.purchasing.submittals import add_submittal
from app.purchasing.vendors import add_vendor
from app.purchasing.workbook import (
    BASELINE_SHEET,
    KIND,
    ExportRefused,
    export_workbook,
)
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db
EIGHT = ["Purchasing", "Vendors", "Quotes", "Submittals", "Flowdowns", "Sources",
         "Exceptions", "Changes"]  # fmt: skip


def _filled(people: Team, no: str) -> tuple[Bid, str, str]:
    """A started SAMPLE Purchasing bid with a vendor, two quotes, a submittal, a flowdown."""
    bid, item, by = _started(people, no)
    add_vendor(bid.bid_id, "SAMPLE Listed Valve Co", use_flag="Use", by=by)
    _priced(bid, item, by, "12.50", slot=1, name="SAMPLE Supply One")
    _quote(bid, item, by, slot=2, name="SAMPLE Supply Two")  # no price recorded
    add_submittal(bid.bid_id, "SUB-SAMPLE-1", "SAMPLE valve data", by=by, items=(item,))
    _package(bid, people, "PO-SAMPLE-1")
    add_flowdown(bid.bid_id, "PO-SAMPLE-1", "SAMPLE 52.000-1", by=by, clause_title="SAMPLE")
    return bid, item, by


def _book(data: bytes) -> Any:
    return load_workbook(io.BytesIO(data))


def _column(ws: Any, header_row: int, header: str) -> int:
    for cell in ws[header_row]:
        if cell.value == header:
            return int(cell.column)
    raise AssertionError(f"no column {header}")


def test_b45c1_eight_sheets_banner_and_identification(team: Team) -> None:  # noqa: F811
    bid, _, by = _filled(team, "SAMPLE-B45C1-1")
    for category in (InformationCategory.CUI, InformationCategory.EXPORT_CONTROLLED):
        BidCategory.objects.create(bid=bid, category=category.value, created_by=team.manager)
    first = export_workbook(bid.bid_id, by=by)
    book = _book(first.data)
    visible = [ws.title for ws in book.worksheets if ws.sheet_state == "visible"]
    assert visible == EIGHT  # exactly eight visible sheets in the 9.2a order
    hidden = {ws.title for ws in book.worksheets if ws.sheet_state != "visible"}
    assert hidden == {"_bidsuite", BASELINE_SHEET, "Lists"}
    marking = "CUI / EXPORT-CONTROLLED"
    for ws in book.worksheets:
        assert ws.oddHeader.center.text == marking  # top and bottom of every page
        assert ws.oddFooter.center.text == marking
        assert "Bold" in (ws.oddHeader.center.font or "")
        assert not ws.merged_cells.ranges  # no merged cells
    assert book.vba_archive is None  # no macros
    assert not book._external_links  # no external links
    meta = {r[0].value: r[1].value for r in book["_bidsuite"].iter_rows()}
    assert meta["kind"] == KIND and meta["bid_ref"] == str(bid.bid_id)
    assert meta["workbook_version"] == "1"
    assert re.fullmatch(rf"{bid.project_id}_\d{{4}}-\d\d-\d\d_v1\.xlsx", first.file_name)
    second = export_workbook(bid.bid_id, by=by)  # the version goes up on every export
    assert second.version == 2 and second.file_name.endswith("_v2.xlsx")
    assert PurchasingWorkbook.objects.get(bid=bid).version == 2


def test_b45c1_control_block_and_search_selector(team: Team) -> None:  # noqa: F811
    bid, item, by = _filled(team, "SAMPLE-B45C1-2")
    data = export_workbook(bid.bid_id, by=by).data
    book = _book(data)
    ws = book["Purchasing"]
    labels = [ws.cell(row=r, column=1).value for r in range(1, 40)]
    for group in ("Identification", "Data handling", "Instructions and legend",
                  "Summary (calculated)"):  # fmt: skip
        assert group in labels
    row = {ws.cell(row=r, column=1).value: ws.cell(row=r, column=2).value for r in range(1, 40)}
    assert row["Data-handling approval"].startswith("Unknown")
    assert row["Unpriced count"] == "0"  # the item's Selected quote is not set: not included
    assert "not a complete estimate" in row["Base-scope known costs"]
    vendors = book["Vendors"]
    assert vendors["A2"].value == "Search"
    assert vendors["B2"].value == SearchMode.PRIORITIZE.value
    rules = [str(dv.sqref) for dv in vendors.data_validations.dataValidation]
    assert "B2" in rules and vendors["B2"].protection.locked is False
    read = {s.name: s for s in read_workbook(data).sheets}
    assert read["Purchasing"].headers[0] == "Item ID"  # the control block is skipped
    assert read["Purchasing"].rows[0][0] == item
    assert read["Vendors"].headers[:2] == ("Vendor ID", "Use")
    assert read["Flowdowns"].rows[0][3] == "SAMPLE 52.000-1"


def test_b45c1_quotes_show_price_and_cost_read_only(team: Team) -> None:  # noqa: F811
    bid, item, by = _filled(team, "SAMPLE-B45C1-3")
    set_price(bid.bid_id, "QTE-0002", by=by, unit_price=_d("9.00"))  # freight etc. Unknown
    book = _book(export_workbook(bid.bid_id, by=by).data)
    ws = book["Quotes"]
    rows = {ws.cell(row=r, column=1).value: r for r in range(2, ws.max_row + 1)}
    full, part = rows["QTE-0001"], rows["QTE-0002"]
    cost = _column(ws, 1, "Complete delivered cost")
    label = _column(ws, 1, "Cost label")
    assert ws.cell(row=full, column=label).value == COMPLETE
    assert ws.cell(row=part, column=cost).value == "Unknown"  # never 0 (5.1)
    assert "Unknown" in ws.cell(row=part, column=label).value
    for header in ("Price per selling unit", "Freight", "Extension", "Normalized unit price",
                   "Known subtotal", "Complete delivered cost", "Quote ID"):  # fmt: skip
        assert ws.cell(row=full, column=_column(ws, 1, header)).protection.locked
    assert ws.cell(row=full, column=_column(ws, 1, "Price per selling unit")).value == "12.5"
    assert not ws.cell(row=full, column=_column(ws, 1, "Keep this quote")).protection.locked
    purchasing = book["Purchasing"]
    top = next(r for r in range(1, 60) if purchasing.cell(row=r, column=1).value == "Item ID")
    supplier = _column(purchasing, top, "Quote 1 supplier")
    assert purchasing.cell(row=top + 1, column=supplier).value == "SAMPLE Supply One"
    assert purchasing.cell(row=top + 1, column=supplier).protection.locked  # read-only


def test_b45c1_agent_baseline_per_editable_field(team: Team) -> None:  # noqa: F811
    bid, item, by = _filled(team, "SAMPLE-B45C1-4")
    export_workbook(bid.bid_id, by=by)
    row = FieldBaseline.objects.get(bid=bid, sheet="purchasing", record_id=item,
                                    field="Description")  # fmt: skip
    assert row.version == 1 and not row.user_owned and row.value
    assert not FieldBaseline.objects.filter(bid=bid, field="Item ID").exists()  # read-only
    assert FieldBaseline.objects.filter(bid=bid, sheet="quotes", record_id="QTE-0001",
                                        field="Keep this quote", value="No").exists()  # fmt: skip
    row.user_owned, row.value = True, "SAMPLE value a person typed"
    row.save()
    book = _book(export_workbook(bid.bid_id, by=by).data)
    row.refresh_from_db()
    assert row.value == "SAMPLE value a person typed" and row.version == 1  # kept
    other = FieldBaseline.objects.get(bid=bid, sheet="purchasing", record_id=item,
                                      field="User notes")  # fmt: skip
    assert other.version == 2
    sheet = book[BASELINE_SHEET]
    lines = {(r[0], r[1], r[2]): (r[3], r[4]) for r in sheet.iter_rows(min_row=2, values_only=True)}
    assert lines[("purchasing", item, "Description")] == ("SAMPLE value a person typed", "Yes")


def test_b45c1_export_needs_started_purchasing(team: Team) -> None:  # noqa: F811
    from test_b18a_steps import _bid

    bid = _bid(team, "SAMPLE-B45C1-5")
    with pytest.raises(ExportRefused):
        export_workbook(bid.bid_id, by=str(team.estimator.pk))
