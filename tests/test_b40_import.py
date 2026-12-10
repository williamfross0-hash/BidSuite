"""B40: Accept a takeoff workbook upload: review, edit conflicts, Item IDs, change log, fresh
download (design 8.7 "Review before anything changes" and "After import").

Done when: AT-T3 (test_at_t3_hand_takeoff_round_trip) and AT-T5 (test_at_t5_edit_conflict).
Also AT-T24 (test_at_t24_cross_bid_import). Workbooks are made by B38a's export_workbook on
SAMPLE bids and edited with openpyxl; nothing is real bid data.
"""

import io
from decimal import Decimal
from typing import Any

import pytest
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import _bid as _other_bid
from test_b34_takeoff import team  # noqa: F401
from test_b38a_workbook import _bid
from test_b39a_upload import COL, _edit, _file, _put, _row_of

from app.core.models import ChangeLog
from app.takeoff import workbook
from app.takeoff.detail import change_line
from app.takeoff.importreview import (
    KEEP,
    PROGRAM,
    SUPERSEDE,
    UPLOAD,
    ImportRefused,
    accept,
    compare,
)
from app.takeoff.models import DetailLine, LineEntry, SupersededLine, WorkbookImport

pytestmark = pytest.mark.django_db


def _clear(ws: Any, row: int) -> None:
    """Delete a row's entries in Excel (the formula cells stay, as in the template)."""
    for header, column in COL.items():
        if header not in ("Quantity with Waste", "Rounded Purchase Quantity"):
            ws.cell(row=row, column=column).value = None


def _set(ws: Any, item_id: str, **values: object) -> None:
    r = _row_of(ws, item_id)
    for header, value in values.items():
        ws.cell(row=r, column=COL[header.replace("_", " ")]).value = value


def test_at_t3_hand_takeoff_round_trip(team: Team) -> None:  # noqa: F811
    """AT-T3: download, add rows, edit rows and delete a row in Excel, upload: new rows get
    permanent IDs, edits show in review, the deleted row is offered Keep or Mark
    superseded, change log records the file hash."""
    bid, run, hidden = _bid(team)
    data = workbook.export_workbook(bid, "sample")

    def change(ws: Any) -> None:
        _set(ws, run.item_id, Description="SAMPLE run edited in Excel", Raw_Quantity=18)
        _clear(ws, _row_of(ws, hidden.item_id))
        _put(ws, 10, Description="SAMPLE new hanger A")
        _put(ws, 11, Description="SAMPLE new hanger B", Raw_Quantity=6)

    upload = _file(bid, team, _edit(data, change))
    review = compare(bid, upload.file_id)
    assert review.report.ok, review.report.errors()
    assert [r.texts["description"] for r in review.added] == [
        "SAMPLE new hanger A", "SAMPLE new hanger B"]  # fmt: skip
    assert [c.line.item_id for c in review.changed] == [run.item_id] and not review.conflicts
    edits = {ch.field: (ch.old, ch.new) for ch in review.changed[0].changes}
    assert edits == {"description": (run.description, "SAMPLE run edited in Excel"),
                     "raw_quantity": ("15", "18")}  # fmt: skip
    assert review.missing == [hidden]

    # The deleted row needs Keep or Mark superseded; nothing changes until then.
    with pytest.raises(ImportRefused, match=f"choose Keep or Mark superseded for {hidden.item_id}"):
        accept(bid, upload.file_id, by=team.estimator, decisions={})
    assert DetailLine.objects.filter(bid=bid).count() == 2

    record = accept(bid, upload.file_id, by=team.estimator,
                    decisions={hidden.item_id: SUPERSEDE})  # fmt: skip
    new_ids = record.new_item_ids
    assert len(new_ids) == 2 and all(i.startswith("MECH-") for i in new_ids)
    assert not {run.item_id, hidden.item_id} & set(new_ids)
    added = {ln.item_id: ln for ln in DetailLine.objects.filter(bid=bid, item_id__in=new_ids)}
    assert getattr(added[new_ids[1]], "raw_quantity").value == Decimal(6)  # noqa: B009
    ways = {e.way for e in LineEntry.objects.filter(line__item_id__in=new_ids)}
    assert ways == {"Workbook upload"}
    edited = DetailLine.objects.get(pk=run.pk)
    assert edited.description == "SAMPLE run edited in Excel"
    assert getattr(edited, "raw_quantity").value == Decimal(18)  # noqa: B009
    assert DetailLine.objects.filter(pk=hidden.pk).exists()  # never deleted
    assert SupersededLine.objects.get(line=hidden).by_import == record

    # Every change is in the change log: source Workbook upload, the user, the file hash.
    logged = ChangeLog.objects.filter(source="Workbook upload", reason__contains=upload.sha256)
    line_rows = logged.filter(record_type="takeoff.DetailLine")
    assert line_rows.filter(record_id=str(run.pk), field="description",
                            new="SAMPLE run edited in Excel").exists()  # fmt: skip
    assert line_rows.filter(field="item_id", new__in=new_ids).count() == 2
    assert logged.filter(record_type="takeoff.SupersededLine").exists()
    assert all(r.person == str(team.estimator.pk) for r in logged)

    # The fresh download carries the new IDs and leaves the superseded row out; uploaded
    # again unchanged, nothing is added, changed or missing (the IDs are permanent).
    fresh = workbook.export_workbook(bid, "sample")
    ids = [str(r[0]) for r in load_workbook(io.BytesIO(fresh))[workbook.DETAIL].iter_rows(
        min_row=2, values_only=True) if r[0]]  # fmt: skip
    assert sorted(ids) == sorted([run.item_id, *new_ids])
    again = compare(bid, _file(bid, team, fresh).file_id)
    assert (again.added, again.changed, again.conflicts, again.missing) == ([], [], [], [])
    assert len(again.unchanged) == 3

    with pytest.raises(ImportRefused, match="already accepted"):
        accept(bid, upload.file_id, by=team.estimator, decisions={hidden.item_id: KEEP})


def test_at_t5_edit_conflict(team: Team) -> None:  # noqa: F811
    """AT-T5: a line changed in the program after download is shown beside the uploaded
    value and is not overwritten without the user's choice."""
    bid, run, hidden = _bid(team)
    data = workbook.export_workbook(bid, "sample")
    change_line(run, by=team.manager, values={"description": "SAMPLE changed in the program"})
    change_line(hidden, by=team.manager, values={"notes": "SAMPLE program note"})
    edited = _edit(data, lambda ws: _set(ws, run.item_id, Description="SAMPLE changed in Excel"))

    review = compare(bid, _file(bid, team, edited).file_id)
    assert not review.changed and [c.line.item_id for c in review.conflicts] == [run.item_id]
    shown = {ch.field: (ch.old, ch.new) for ch in review.conflicts[0].changes}
    assert shown == {"description": ("SAMPLE changed in the program", "SAMPLE changed in Excel")}
    assert hidden.item_id in [r.item_id for r in review.unchanged]  # upload left it as it was

    first = _file(bid, team, edited)
    with pytest.raises(ImportRefused, match=f"Keep program or Use upload for {run.item_id}"):
        accept(bid, first.file_id, by=team.estimator, decisions={})
    accept(bid, first.file_id, by=team.estimator, decisions={run.item_id: PROGRAM})
    assert DetailLine.objects.get(pk=run.pk).description == "SAMPLE changed in the program"
    assert DetailLine.objects.get(pk=hidden.pk).notes == "SAMPLE program note"  # not overwritten

    second = _file(bid, team, edited)
    record = accept(bid, second.file_id, by=team.estimator, decisions={run.item_id: UPLOAD})
    assert DetailLine.objects.get(pk=run.pk).description == "SAMPLE changed in Excel"
    assert record.decisions == {run.item_id: UPLOAD}


def test_at_t24_cross_bid_import(team: Team) -> None:  # noqa: F811
    """AT-T24: a workbook naming another bid needs the target bid confirmed; every row gets a
    new BidSuite Item ID and keeps its original ID as the source reference."""
    bid, run, hidden = _bid(team)

    def portable(ws: Any) -> None:  # the other bid has no sheets or RFIs of this one
        _clear(ws, _row_of(ws, hidden.item_id))
        _set(ws, run.item_id, Measurement_Method="Counted", Sheet=None)

    data = _edit(workbook.export_workbook(bid, "sample"), portable)
    other = _other_bid(team, "SAMPLE-B40-OTHER")
    upload = _file(other, team, data)
    with pytest.raises(ImportRefused, match="has errors"):
        accept(other, upload.file_id, by=team.estimator, decisions={})
    review = compare(other, upload.file_id, confirm_bid=True)
    assert [r.item_id for r in review.added] == [run.item_id] and not review.missing
    record = accept(other, upload.file_id, by=team.estimator, decisions={}, confirm_bid=True)
    assert record.cross_bid and len(record.new_item_ids) == 1
    line = DetailLine.objects.get(bid=other, item_id=record.new_item_ids[0])
    entry = LineEntry.objects.get(line=line)
    assert f"{bid.bid_no} Item ID {run.item_id}" in entry.source_document
    assert entry.way == "Workbook upload" and "cross-bid" in entry.source_reason


def test_review_page_accepts_and_offers_fresh_download(team: Team) -> None:  # noqa: F811
    bid, run, hidden = _bid(team)
    data = workbook.export_workbook(bid, "sample")
    upload = _file(bid, team, _edit(data, lambda ws: _clear(ws, _row_of(ws, hidden.item_id))))
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("takeoff_workbook_review", args=[bid.bid_id, upload.file_id])
    page = client.post(reverse("takeoff_workbook_upload", args=[bid.bid_id]),
                       {"file_id": upload.file_id}).content.decode()  # fmt: skip
    assert url in page  # Review changes, from the upload page
    html = client.get(url).content.decode()
    assert f'data-item="{hidden.item_id}"' in html and "Mark superseded" in html
    assert client.post(url, {}).status_code == 400
    assert not WorkbookImport.objects.filter(bid=bid).exists()
    r = client.post(url, {f"decide-{hidden.item_id}": KEEP})
    html = r.content.decode()
    assert r.status_code == 200 and "Import accepted" in html
    assert reverse("takeoff_workbook_download", args=[bid.bid_id]) in html
    assert 'id="label"' in html and upload.sha256 in html
    assert not SupersededLine.objects.exists()  # Keep leaves the line as it is
    assert WorkbookImport.objects.get(bid=bid).decisions == {hidden.item_id: KEEP}
    assert "already accepted" in client.get(url).content.decode()
    assert _client(team.admin, team.admin_secret).get(url).status_code == 403
    assert DetailLine.objects.get(pk=run.pk).description == run.description
