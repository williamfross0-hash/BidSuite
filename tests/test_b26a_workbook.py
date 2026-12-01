"""B26a: the estimate workbook export and import, T1–T12 (design 7.9, 7.4b, 7.4c, 6.2).
SAMPLE data only; no real bids, quantities or prices.

Done when: test_b26a_round_trip_keeps_item_ids (a round trip keeps Item IDs and row IDs;
edits are applied by header name and ID, never by position).

The SAMPLE bid is B24a's _bid_with_estimate (T5 line MP-EST-0001, T6 MK-001 and MK-002,
the 21 seeded T12 checks) plus two items and two T1 rows linked to them.
"""

import hashlib
import io
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from django.urls import reverse
from openpyxl import load_workbook
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b19b_grids import _items, _links
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b24_reconcile import _bid_with_estimate

from app.core.models import BidFile, ChangeLog, DownloadLog, Item
from app.estimating import grids, workbook
from app.estimating.models import Bid, ComplianceReq, ComplianceReqItem, EstimateLine
from app.estimating.workbook import ImportRefused, apply_book, export_workbook
from app.exports.contracts import ReadBook, ReadSheet
from app.exports.xlsx import read_workbook

pytestmark = pytest.mark.django_db
APPLICABILITY = "Applicability (Applicable/Inapplicable/Not verified)"
Commit = Callable[..., AbstractContextManager[Any]]


def _req(bid: Bid, team: Team, req_id: str, **extra: str) -> None:
    data = {"req_id": req_id, "obligation": f"SAMPLE obligation {req_id}",
            "applicability": "Not verified", **extra}  # fmt: skip
    grids.save_row(grids.GRIDS["compliance"], bid, team.estimator, data)


def _sample(team: Team, bid_no: str) -> Bid:
    bid = _bid_with_estimate(team, bid_no)
    _items(bid, team, "MP-0001", "MP-0002")
    _req(bid, team, "R-001", item_links="MP-0001;MP-0002", responsible_person=str(team.lead.pk))
    _req(bid, team, "R-002")
    return bid


def _items_of(bid: Bid) -> list[tuple[str, str]]:
    return sorted(Item.objects.filter(bid=bid).values_list("item_id", "description"))


def _sheet(book: ReadBook, key: str) -> ReadSheet:
    return next(s for s in book.sheets if s.key == key)


def _edit(data: bytes, change: Callable[[Any], None]) -> bytes:
    wb = load_workbook(io.BytesIO(data))
    change(wb)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _cell(ws: Any, header: str, row_id: str) -> Any:
    headers = [c.value for c in ws[1]]
    for row in ws.iter_rows(min_row=2):
        if row[0].value == row_id:
            return row[headers.index(header)]
    raise AssertionError(f"{row_id} not on {ws.title}")


def test_b26a_round_trip_keeps_item_ids(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """B26 Done when: export, then import unchanged, changes nothing; an edited cell, a new
    row and a reordered sheet are applied by header and ID; Item IDs and row IDs are kept,
    no item is added, renumbered or removed, and markers stay words (5.1)."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _sample(team, "SAMPLE-B26A-1")
    items = _items_of(bid)
    t5_ids = list(EstimateLine.objects.filter(bid=bid).values_list("item_id", flat=True))
    data = export_workbook(bid, team.estimator.username)
    book = read_workbook(data)
    keys = [s.key for s in book.sheets]
    assert keys[:2] == ["compliance", "documents"] and keys[-1] == "release"
    assert "invitations" not in keys  # B3, not a T1–T12 template
    t5 = _sheet(book, "estimate")
    assert t5.headers[0] == "Item ID" and [r[0] for r in t5.rows] == t5_ids == ["MP-EST-0001"]
    line = dict(zip(t5.headers, t5.rows[0], strict=True))
    assert line["Item ID"] == "MP-EST-0001" and line["Takeoff Revision"] == ""
    assert line["Subcontract Cost"].startswith("Known zero: SAMPLE")
    assert not any(v == "0" for v in line.values())
    t6 = _sheet(book, "markups")
    mk1 = dict(zip(t6.headers, t6.rows[0], strict=True))
    assert mk1["Base Amount (for % of Cost)"] == "Unknown"  # the marker in words, never 0
    t1 = _sheet(book, "compliance")
    r1 = dict(zip(t1.headers, t1.rows[0], strict=True))
    assert r1["Req ID"] == "R-001" and r1["Linked Item IDs"] == "MP-0001; MP-0002"
    assert r1["Responsible Person"] == team.lead.username
    assert len(_sheet(book, "release").rows) == 21

    # Unchanged: nothing is saved, nothing is logged.
    before = ChangeLog.objects.count()
    report = apply_book(bid, book, team.estimator)
    assert not any(s.added or s.changed for s in report.sheets)
    assert sum(s.unchanged for s in report.sheets) == sum(len(s.rows) for s in book.sheets)
    assert ChangeLog.objects.count() == before and _items_of(bid) == items

    # Edited: one cell changed, a row added, R-001's row left out (kept, not deleted).
    def change(wb: Any) -> None:
        ws = wb["T1 Compliance matrix"]
        _cell(ws, "Obligation Text", "R-002").value = "SAMPLE obligation R-002, edited"
        headers = [c.value for c in ws[1]]
        new = ["" for _ in headers]
        new[0], new[headers.index("Obligation Text")] = "R-003", "SAMPLE new requirement"
        new[headers.index(APPLICABILITY)] = "Not verified"
        new[headers.index("Linked Item IDs")] = "MP-0002"
        ws.append(new)
        ws.delete_rows(2)  # R-001 is no longer in the file

    edited = read_workbook(_edit(data, change))
    with django_capture_on_commit_callbacks(execute=True):
        report = apply_book(bid, edited, team.estimator)
    t1_report = next(s for s in report.sheets if s.key == "compliance")
    assert (t1_report.added, t1_report.changed) == (["R-003"], ["R-002"])
    assert ComplianceReq.objects.get(bid=bid, req_id="R-002").obligation.endswith("edited")
    assert ComplianceReq.objects.get(bid=bid, req_id="R-003").obligation == "SAMPLE new requirement"
    assert _links(ComplianceReqItem, bid, req_id="R-001") == ["MP-0001", "MP-0002"]
    assert _links(ComplianceReqItem, bid, req_id="R-003") == ["MP-0002"]
    logged = ChangeLog.objects.filter(bid_id=str(bid.bid_id), field="obligation")
    assert logged.filter(record_type="estimating.ComplianceReq", new__endswith="edited").exists()
    assert _items_of(bid) == items
    assert list(EstimateLine.objects.filter(bid=bid).values_list("item_id", flat=True)) == t5_ids

    # Columns and rows in another order: matched by header name and ID (6.2).
    sheet = _sheet(read_workbook(export_workbook(bid, "sample")), "compliance")
    order = list(reversed(range(len(sheet.headers))))
    shuffled = replace(
        sheet,
        headers=tuple(sheet.headers[i] for i in order),
        rows=tuple(tuple(r[i] for i in order) for r in reversed(sheet.rows)),
    )
    meta = read_workbook(data).meta
    report = apply_book(bid, ReadBook(meta=meta, sheets=(shuffled,)), team.estimator)
    assert report.sheets[0].unchanged == 3 and not report.sheets[0].changed


def test_b26a_text_cells_are_never_formulas(team: Team) -> None:
    """A cell that starts with = is written as text (no formula injection) and read back
    as the same text; BidSuite's worked-out columns are shaded, the bid is named in the
    hidden _bidsuite sheet."""
    bid = _sample(team, "SAMPLE-B26A-2")
    _req(bid, team, "R-009", obligation='=HYPERLINK("http://sample.invalid")')
    data = export_workbook(bid, "sample")
    wb = load_workbook(io.BytesIO(data))
    cell = _cell(wb["T1 Compliance matrix"], "Obligation Text", "R-009")
    assert cell.data_type == "s" and cell.value.startswith("=HYPERLINK")
    assert wb["_bidsuite"].sheet_state == "hidden" and wb["_bidsuite"]["B2"].value == str(
        bid.bid_id
    )
    assert "Lists" in wb.sheetnames


def test_b26a_import_refusals_save_nothing(team: Team) -> None:
    """Another bid's workbook, an old version, an unknown column, a repeated ID or one
    refused row: the whole file is refused, every error is listed, nothing is saved."""
    bid = _sample(team, "SAMPLE-B26A-3")
    other = _sample(team, "SAMPLE-B26A-4")
    data = export_workbook(bid, "sample")
    with pytest.raises(ImportRefused, match="for bid SAMPLE-B26A-3, not this bid"):
        apply_book(other, read_workbook(data), team.estimator)
    book = read_workbook(data)
    with pytest.raises(ImportRefused, match="exported from version 5"):
        apply_book(bid, replace(book, meta={**book.meta, "version": "5"}), team.estimator)
    with pytest.raises(ImportRefused, match="not a BidSuite estimate workbook"):
        apply_book(bid, replace(book, meta={**book.meta, "kind": "other"}), team.estimator)

    def change(wb: Any) -> None:
        ws = wb["T1 Compliance matrix"]
        _cell(ws, "Obligation Text", "R-001").value = "SAMPLE changed but refused"
        _cell(ws, APPLICABILITY, "R-002").value = "Perhaps"  # not a listed value
        ws.append(["R-001"] + ["x"] * (ws.max_column - 1))  # R-001 twice
        wb["T6 Indirects and Markups"].cell(row=1, column=40, value="SAMPLE extra column")

    edited = read_workbook(_edit(data, change))
    logged = ChangeLog.objects.count()
    with pytest.raises(ImportRefused) as refused:
        apply_book(bid, edited, team.estimator)
    errors = refused.value.report.errors()
    assert f"T1 Compliance matrix: R-002 {APPLICABILITY}: not one of the listed values" in errors
    assert any("R-001 appears twice" in e for e in errors)
    assert "T6 Indirects and Markups: columns not in T6: SAMPLE extra column" in errors
    assert (
        ComplianceReq.objects.get(bid=bid, req_id="R-001").obligation == "SAMPLE obligation R-001"
    )
    assert ChangeLog.objects.count() == logged


def test_b26a_workbook_pages(
    team: Team,
    settings: SettingsWrapper,
    tmp_path: Path,
    django_capture_on_commit_callbacks: Commit,
) -> None:
    """The bid page links the workbook page; the download is an .xlsx and is logged; an
    import reads a workbook uploaded to the bid's files and reports what changed."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    bid = _sample(team, "SAMPLE-B26A-5")
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert reverse("bid_workbook", args=[bid.bid_id]) in page
    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(reverse("bid_workbook_download", args=[bid.bid_id]))
    assert r.status_code == 200 and r["Content-Type"].startswith("application/vnd.openxml")
    assert 'filename="Estimate_Workbook_SAMPLE-B26A-5_' in r["Content-Disposition"]
    assert DownloadLog.objects.filter(file_ref=f"workbook:estimate:{bid.bid_id}",
                                      outcome="Allowed").exists()  # fmt: skip

    def change(wb: Any) -> None:
        _cell(wb["T1 Compliance matrix"], "Obligation Text", "R-002").value = "SAMPLE via page"

    data = _edit(r.content, change)
    digest = hashlib.sha256(data).hexdigest()
    (tmp_path / str(bid.bid_id)).mkdir()
    (tmp_path / str(bid.bid_id) / digest).write_bytes(data)
    stored = BidFile.objects.create(bid_ref=str(bid.bid_id), name="SAMPLE-workbook.xlsx",
                                    revision=1, sha256=digest, size=len(data),
                                    uploaded_by=str(team.estimator.pk),
                                    path=f"{bid.bid_id}/{digest}")  # fmt: skip
    url = reverse("bid_workbook", args=[bid.bid_id])
    assert "SAMPLE-workbook.xlsx" in client.get(url).content.decode()
    r = client.post(url, {"file": stored.file_id})
    assert r.status_code == 200 and 'id="imported"' in r.content.decode()
    assert ComplianceReq.objects.get(bid=bid, req_id="R-002").obligation == "SAMPLE via page"
    r = client.post(url, {"file": "999999"})
    assert r.status_code == 400 and "not a current .xlsx file of this bid" in r.content.decode()
    assert workbook.workbook_files(bid) == [stored]
