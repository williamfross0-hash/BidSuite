"""B39a: Upload takeoff workbook: file checks, row checks, recalculation, error report
(design 8.7 "Upload and validation" steps 1 to 4).

Done when: AT-T4 (test_at_t4_workbook_validation): a blank or 0 quantity, a bad unit, an
overwritten formula and a workbook from another bid are caught; errors block the import and
come back as an error report and a highlighted copy. Workbooks are made by B38a's
export_workbook on SAMPLE bids and edited with openpyxl; nothing is real bid data.
"""

import io
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import _bid as _other_bid
from test_b34_takeoff import _stored, team  # noqa: F401
from test_b35a_measure import _register
from test_b38a_workbook import _bid

from app.core.models import BidFile, DownloadLog
from app.estimating.models import Bid
from app.exports.highlight import RED
from app.takeoff import upload, uploadpages, workbook
from app.takeoff.models import DetailLine
from app.takeoff.upload import ERROR, WARNING, UploadReport, validate

pytestmark = pytest.mark.django_db

COL = {h: i + 1 for i, h in enumerate(workbook.DETAIL_HEADERS)}
NEW = {"Package": "MECH", "Description": "SAMPLE new hanger", "Measurement Method": "Counted",
       "Raw Quantity": 4, "Unit": "EA", "Confidence": "High"}  # fmt: skip


def _edit(data: bytes, change: Callable[[Any], None]) -> bytes:
    book = load_workbook(io.BytesIO(data))
    change(book[workbook.DETAIL])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _put(ws: Any, row: int, **values: object) -> None:
    for header, value in {**NEW, **values}.items():
        ws.cell(row=row, column=COL[header.replace("_", " ")]).value = value


def _file(bid: Bid, people: Team, data: bytes, name: str = "SAMPLE_takeoff.xlsx") -> BidFile:
    n = BidFile.objects.filter(bid_ref=str(bid.bid_id)).count()
    return _stored(bid, f"{n}_{name}", data, people, Path(settings.BIDSUITE_FILES_ROOT))


def _check(bid: Bid, people: Team, data: bytes, **kw: bool) -> UploadReport:
    return validate(bid, _file(bid, people, data).file_id, **kw)


def _at(report: UploadReport, cell: str) -> list[str]:
    return [p.message for p in report.errors() if p.cell == cell]


def _row_of(ws: Any, item_id: str) -> int:
    return next(r for r in range(2, ws.max_row + 1) if ws.cell(row=r, column=1).value == item_id)


def test_at_t4_workbook_validation(team: Team) -> None:  # noqa: F811
    """AT-T4: a blank or 0 quantity, a bad unit, an overwritten formula, or a workbook from
    another bid is caught; errors block import and return a highlighted copy."""
    bid, run, _hidden = _bid(team)
    data = workbook.export_workbook(bid, "sample")
    first = _row_of(load_workbook(io.BytesIO(data))[workbook.DETAIL], run.item_id)

    def change(ws: Any) -> None:
        _put(ws, 10, Raw_Quantity=None)  # blank quantity
        _put(ws, 11, Raw_Quantity=0)  # 0 quantity
        _put(ws, 12, Unit="FT")  # bad unit
        ws.cell(row=first, column=COL["Quantity with Waste"], value=999)  # overwritten formula

    report = _check(bid, team, _edit(data, change))
    assert not report.ok, report.problems
    assert any("Raw Quantity is required" in m for m in _at(report, "O10"))
    assert any("0 is refused" in m for m in _at(report, "O11"))
    assert any("Unit must be one of" in m for m in _at(report, "P12"))
    assert any("formula was overwritten" in m for m in _at(report, f"S{first}"))
    s = next(r for r in report.rows if r.item_id == run.item_id).quantity_with_waste
    assert s.value == Decimal("15.75")  # recalculated from O and R, not the typed 999

    # The highlighted copy marks each bad cell; the error report lists every finding.
    copy = load_workbook(io.BytesIO(uploadpages.highlighted(bid, report, _file_data(report))))
    ws = copy[workbook.DETAIL]
    for cell in ("O10", "O11", "P12", f"S{first}"):
        assert ws[cell].fill.start_color.rgb == RED.start_color.rgb and ws[cell].comment
    assert ws["O13"].comment is None
    errors = load_workbook(io.BytesIO(uploadpages.error_report(bid, report, "sample")))
    listed = [r for r in errors["Upload Problems"].iter_rows(min_row=2, values_only=True) if r[0]]
    assert {r[2] for r in listed if r[0] == ERROR} >= {"O10", "O11", "P12", f"S{first}"}

    # A workbook from another bid is refused until the user confirms the target bid.
    other = _other_bid(team, "SAMPLE-B39-OTHER")
    report = _check(other, team, data)
    assert not report.ok and "confirm the import" in report.errors()[0].message
    assert report.rows == []
    report = _check(other, team, data, confirm_bid=True)
    assert report.cross_bid and report.named_bid == bid.bid_no and len(report.rows) == 2
    assert not _at(report, "A2")  # every row is new on a cross-bid import (8.7 note)
    assert any("not an RFI of this bid" in m for m in _at(report, "X3"))  # RFIs are per bid
    assert any("cross-bid" in p.message for p in report.warnings())


def _file_data(report: UploadReport) -> bytes:
    row = BidFile.objects.get(file_id=report.file_id)
    return (Path(settings.BIDSUITE_FILES_ROOT) / row.path).read_bytes()


def test_unchanged_workbook_passes_and_is_recalculated(team: Team) -> None:  # noqa: F811
    bid, run, hidden = _bid(team)
    report = _check(bid, team, workbook.export_workbook(bid, "sample"))
    assert report.ok, report.errors()
    rows = {r.item_id: r for r in report.rows}
    assert set(rows) == {run.item_id, hidden.item_id} and all(r.unchanged for r in rows.values())
    assert rows[run.item_id].purchase_quantity.value == Decimal(1)  # ROUNDUP(15.75 / 20)
    assert rows[hidden.item_id].quantity_with_waste.value is None  # Unknown stays Unknown
    assert [p.severity for p in report.problems if p.cell.startswith("W")] == [WARNING]


def test_row_checks_report_sheet_row_and_column(team: Team) -> None:  # noqa: F811
    bid, run, hidden = _bid(team)
    unchecked = _register(team, "SAMPLE PLAN WITHOUT A SCALE CHECK")
    data = workbook.export_workbook(bid, "sample")
    second = _row_of(load_workbook(io.BytesIO(data))[workbook.DETAIL], hidden.item_id)

    def change(ws: Any) -> None:
        _put(ws, 10, Measurement_Method="Scaled", Sheet=unchecked.label, Unit="LF")
        _put(ws, 11, Measurement_Method="Scaled", Sheet="SAMPLE-NO-SUCH", Unit="LF")
        _put(ws, 12, Raw_Quantity="Unknown")  # Unknown without an RFI
        _put(ws, 13, Raw_Quantity="lots", Linked_RFI_ID="RFI-SAMPLE-NONE")
        _put(ws, 14, Item_ID=run.item_id, Description="SAMPLE duplicate")
        _put(ws, 15, Item_ID="ZZZ-9999", Measurement_Method="Guessed", Confidence="")
        _put(ws, 16, Raw_Quantity="Unknown", Linked_RFI_ID="RFI-SAMPLE-38", Package=None)
        ws.cell(row=second, column=COL["Rounded Purchase Quantity"]).value = None

    report = _check(bid, team, _edit(data, change))
    assert all(p.sheet == workbook.DETAIL for p in report.errors())
    assert any("scale check passed: no scale check yet" in m for m in _at(report, "K10"))
    assert any("no such sheet" in m for m in _at(report, "K11"))
    assert any("needs the RFI reference" in m for m in _at(report, "X12"))
    assert any("must be a number" in m for m in _at(report, "O13"))
    assert any("not an RFI of this bid" in m for m in _at(report, "X13"))
    assert any("duplicate Item ID" in m for m in _at(report, "A14"))
    assert any("not a Takeoff Detail line" in m for m in _at(report, "A15"))
    assert any("Measurement Method must be one of" in m for m in _at(report, "N15"))
    assert any("Confidence is required" in m for m in _at(report, "W15"))
    assert any("Package is required" in m for m in _at(report, "D16"))
    assert any("overwritten" in m for m in _at(report, f"V{second}"))
    assert not _at(report, "O16")  # Unknown with an RFI of the bid is accepted


def test_file_checks(team: Team) -> None:  # noqa: F811
    bid, _run, _hidden = _bid(team)
    report = _check(bid, team, b"SAMPLE not a workbook")
    assert [p.message for p in report.errors()] == ["not an .xlsx file"]
    estimate = io.BytesIO()
    book = load_workbook(io.BytesIO(workbook.blank_workbook()))
    book["_bidsuite"]["B1"] = "estimate-workbook"
    book.save(estimate)
    report = _check(bid, team, estimate.getvalue())
    assert "not a takeoff workbook" in report.errors()[0].message
    blank = workbook.blank_workbook()
    assert "names no bid" in _check(bid, team, blank).errors()[0].message
    assert _check(bid, team, blank, confirm_bid=True).ok

    def drop_unit(ws: Any) -> None:
        ws.cell(row=1, column=COL["Unit"], value="Units")

    report = _check(bid, team, _edit(blank, drop_unit), confirm_bid=True)
    assert "missing columns Unit" in report.errors()[0].message
    with pytest.raises(ValueError, match="not a current .xlsx file"):
        validate(bid, 999999)


def test_columns_matched_by_header_not_position(team: Team) -> None:  # noqa: F811
    bid, run, _hidden = _bid(team)

    def swap(ws: Any) -> None:
        for r in range(1, ws.max_row + 1):  # swap Description (F) and System (G)
            f, g = ws.cell(row=r, column=6), ws.cell(row=r, column=7)
            f.value, g.value = g.value, f.value

    report = _check(bid, team, _edit(workbook.export_workbook(bid, "sample"), swap))
    row = next(r for r in report.rows if r.item_id == run.item_id)
    assert row.texts["description"] == run.description and row.texts["system"] == run.system


def test_upload_page_and_logged_reports(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    bid, _run, _hidden = _bid(team)
    data = _edit(workbook.export_workbook(bid, "sample"), lambda ws: _put(ws, 10, Unit="FT"))
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("takeoff_workbook_upload", args=[bid.bid_id])
    qa = client.get(reverse("takeoff_page", args=[bid.bid_id])).content.decode()
    assert url in qa
    stored: list[BidFile] = []

    def fake_store(user: Any, bid_ref: str, f: Any, categories: Any, attested: bool) -> BidFile:
        assert attested and bid_ref == str(bid.bid_id)
        stored.append(_file(bid, team, f.read(), f.name))
        return stored[-1]

    monkeypatch.setattr(uploadpages, "store_upload", fake_store)
    sent = io.BytesIO(data)
    sent.name = "SAMPLE_takeoff.xlsx"
    r = client.post(url, {"file": sent, "attest_unclassified": "yes"})
    html = r.content.decode()
    assert r.status_code == 422 and 'data-ok="no"' in html and "Unit must be one of" in html
    report_url = reverse("takeoff_workbook_upload_report",
                         args=[bid.bid_id, stored[0].file_id, "highlighted"])  # fmt: skip
    assert report_url in html
    r = client.get(report_url)
    assert r.status_code == 200 and r["Content-Type"].startswith("application/vnd.openxml")
    assert load_workbook(io.BytesIO(r.content))[workbook.DETAIL]["P10"].comment
    r = client.get(report_url.replace("highlighted", "errors"))
    assert r.status_code == 200
    logs = DownloadLog.objects.filter(bid_id=str(bid.bid_id), outcome="Allowed",
                                      file_ref__startswith="workbook:takeoff-upload-")  # fmt: skip
    assert logs.count() == 2 and all(log.detail["sha256"] for log in logs)
    r = client.post(url, {"file_id": stored[0].file_id})
    assert r.status_code == 422
    assert client.get(report_url.replace("highlighted", "other")).status_code == 404
    assert DetailLine.objects.filter(bid=bid).count() == 2  # nothing imported (B40 accepts)


def test_reports_refused_to_others(team: Team) -> None:  # noqa: F811
    bid, _run, _hidden = _bid(team)
    row = _file(bid, team, workbook.export_workbook(bid, "sample"))
    url = reverse("takeoff_workbook_upload_report", args=[bid.bid_id, row.file_id, "errors"])
    assert _client(team.admin, team.admin_secret).get(url).status_code == 403
    assert _client(team.admin, team.admin_secret).get(
        reverse("takeoff_workbook_upload", args=[bid.bid_id])).status_code == 403  # fmt: skip
    assert DownloadLog.objects.filter(file_ref__startswith="workbook:takeoff-upload-errors",
                                      outcome="Refused").count() == 1  # fmt: skip
    assert upload.ERROR == "Error"
