"""B64c: easy-to-miss answer forms on the QA page, the answers on the workbook's QA Checks
sheet, and the upload check of hand-filled answers (design 8.4a.3 rules 1, 3, 4 and 7).

Done when: AT-T9 (test_at_t9_hand_workbook): an uploaded QA Checks row "OutOfScope" with no
reason is rejected with a cell-level error; the workbook still has seven sheets. Workbooks are
made by B38a's export_workbook on SAMPLE bids and edited with openpyxl; nothing is real data.
"""

import io
from typing import Any

import pytest
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b37_qa import _rfi
from test_b38a_workbook import SHEETS, _bid
from test_b39a_upload import _at, _check, _file
from test_b64a_checklist import CODES, _answer_rest

from app.exports.xlsx import read_workbook
from app.takeoff import checklist, legends, workbook
from app.takeoff.importreview import accept
from app.takeoff.models import EasyAnswer
from app.takeoff.workbooksheets import EASY_HEADERS

pytestmark = pytest.mark.django_db

QA = "QA Checks"
SEVEN = {"Summary", "Sheet Register", "Takeoff Detail", "Quote Packages", "Assumptions",
         "RFIs and Clarifications", "QA Checks"}  # fmt: skip


def _answer_row(ws: Any, package: str, code: str) -> int:
    return next(
        r for r in range(1, ws.max_row + 1)
        if ws.cell(row=r, column=1).value == code and ws.cell(row=r, column=3).value == package
    )  # fmt: skip


def _edit_qa(data: bytes, rows: dict[tuple[str, str], tuple[str | None, str | None]]) -> bytes:
    """Type an Answer (D) and Item IDs / RFI ID / Reason (E) on the QA Checks answer rows."""
    book = load_workbook(io.BytesIO(data))
    ws = book[QA]
    for (package, code), (value, proof) in rows.items():
        r = _answer_row(ws, package, code)
        ws.cell(row=r, column=4).value, ws.cell(row=r, column=5).value = value, proof
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_at_t9_hand_workbook(team: Team) -> None:  # noqa: F811
    """AT-T9: an uploaded QA Checks row "OutOfScope" with no reason is rejected with a
    cell-level error. The workbook still has seven sheets."""
    bid, _run, _hidden = _bid(team)
    data = workbook.export_workbook(bid, "sample")
    raw = load_workbook(io.BytesIO(data))
    assert raw.sheetnames == SHEETS  # no eighth sheet for the answers
    keyed = {k.removeprefix("sheet:") for k in read_workbook(data).meta if k.startswith("sheet:")}
    assert keyed == SEVEN
    r = _answer_row(raw[QA], "MECH", "EM-03")

    report = _check(bid, team, _edit_qa(data, {("MECH", "EM-03"): ("OutOfScope", None)}))
    assert not report.ok
    assert _at(report, f"E{r}") == [
        "OutOfScope: a reason is required in Item IDs / RFI ID / Reason"
    ]
    assert all(p.sheet == QA for p in report.errors())
    assert not EasyAnswer.objects.filter(bid=bid).exists()  # nothing saved


def test_qa_checks_rows_written(team: Team) -> None:  # noqa: F811
    """8.4a.3 rule 7: one row per package x category with Code, Category, Package, Answer,
    Item IDs / RFI ID / Reason, Checked By and Date; check rows locked, answers open."""
    bid, run, _hidden = _bid(team)
    _answer_rest(bid, team, run, skip="EM-09")
    book = load_workbook(io.BytesIO(workbook.export_workbook(bid, "sample")))
    ws = book[QA]
    header = next(r for r in range(1, ws.max_row + 1) if ws.cell(row=r, column=1).value == "Code")
    assert header == 17  # header row, 14 checks, a blank row
    assert tuple(c.value for c in ws[header][:7]) == EASY_HEADERS
    rows = {ws.cell(row=r, column=1).value: [c.value for c in ws[r][:7]]
            for r in range(header + 1, header + 10)}  # fmt: skip
    assert list(rows) == list(CODES)
    assert rows["EM-01"][2:5] == ["MECH", "TakenOff", run.item_id]
    assert rows["EM-02"][3:5] == ["NotShown", "SAMPLE M-101"]
    assert rows["EM-03"][3:5] == ["OutOfScope", "SAMPLE firestopping by others (intake answer)"]
    assert rows["EM-04"][3:5] == ["RFIRaised", "RFI-SAMPLE-64"]
    assert rows["EM-01"][5] == team.estimator.username and rows["EM-01"][6]
    assert rows["EM-09"][1:] == ["Items called out only in notes or keynotes", "MECH", None,
                                 None, None, None]  # fmt: skip
    assert ws["C2"].protection.locked and ws[f"A{header}"].protection.locked
    assert not ws[f"D{header + 1}"].protection.locked and not ws[f"E{header + 9}"].protection.locked
    assert ws[f"F{header + 1}"].protection.locked and ws[f"G{header + 1}"].protection.locked
    assert not ws[f"A{header + 20}"].protection.locked  # rows typed by hand
    lists = {str(dv.sqref).split(":")[0] for dv in ws.data_validations.dataValidation}
    assert lists == {"C2", "D2"}

    blank = load_workbook(io.BytesIO(workbook.blank_workbook()))[QA]
    assert tuple(c.value for c in blank[17][:7]) == EASY_HEADERS
    assert all(c.value is None for c in blank[18]) and not blank["D18"].protection.locked


def test_hand_answers_validated_and_recorded(team: Team) -> None:  # noqa: F811
    """Hand-filled answers are checked like other rows; a clean file's answers are recorded
    on accept by the accepting person."""
    bid, run, _hidden = _bid(team)
    data = workbook.export_workbook(bid, "sample")
    ws = load_workbook(io.BytesIO(data))[QA]
    at = {code: _answer_row(ws, "MECH", code) for code in CODES}
    bad = _check(bid, team, _edit_qa(data, {
        ("MECH", "EM-01"): ("TakenOff", "MECH-9999"),
        ("MECH", "EM-02"): ("NotShown", None),
        ("MECH", "EM-04"): ("RFIRaised", "RFI-SAMPLE-NONE"),
        ("MECH", "EM-05"): ("ReReview", None),
        ("MECH", "EM-06"): ("Maybe", None),
    }))  # fmt: skip
    assert _at(bad, f"E{at['EM-01']}") == ["not a takeoff line of this bid: MECH-9999"]
    assert _at(bad, f"E{at['EM-02']}") == [
        "NotShown: the sheets reviewed is required in Item IDs / RFI ID / Reason"
    ]
    assert _at(bad, f"E{at['EM-04']}")[0].startswith("RFIRaised: RFI-SAMPLE-NONE is not")
    assert _at(bad, f"D{at['EM-05']}")[0].startswith("Re-review is set by BidSuite")
    assert _at(bad, f"D{at['EM-06']}")[0].startswith("Answer must be one of")
    assert len(bad.errors()) == 5

    rfi = _rfi(bid, team, "RFI-SAMPLE-64C")
    good = _edit_qa(data, {
        ("MECH", "EM-01"): ("TakenOff", f"{run.item_id}"),
        ("MECH", "EM-02"): ("NotShown", "SAMPLE M-101; M-102"),
        ("MECH", "EM-04"): ("RFIRaised", rfi.rfi_id),
    })  # fmt: skip
    upload = _file(bid, team, good)
    accept(bid, upload.file_id, by=team.manager, decisions={})
    held = {a.category_id: a for a in EasyAnswer.objects.filter(bid=bid)}
    assert set(held) == {"EM-01", "EM-02", "EM-04"}  # blank answers stay Unknown
    assert [i.item_id for i in held["EM-01"].items.all()] == [run.item_id]
    assert held["EM-02"].sheets_reviewed == "SAMPLE M-101; M-102"
    assert held["EM-04"].rfi_id == rfi.rfi_id and held["EM-04"].checked_by == team.manager

    again = workbook.export_workbook(bid, "sample")  # written back as recorded: unchanged
    assert all(a.unchanged for a in _check(bid, team, again).answers)


def test_qa_page_forms(team: Team) -> None:  # noqa: F811
    """8.4a.3 rules 1, 3, 4: answer and disposition forms through app.takeoff.checklist."""
    bid, run, _hidden = _bid(team)
    url = reverse("takeoff_qa", args=[bid.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    html = client.get(url).content.decode()
    assert 'data-package="MECH"' in html and html.count('data-code="EM-0') == 9
    assert reverse("bid_ai", args=[bid.bid_id]) in html and "(TKO-04) for MECH" in html

    form = {"action": "answer", "package": "MECH", "code": "EM-03", "answer": "OutOfScope"}
    refused = client.post(url, form)
    assert refused.status_code == 400 and "Out of scope: give a reason" in refused.content.decode()
    assert client.post(url, {**form, "reason": "SAMPLE by others"}).status_code == 302
    client.post(url, {**form, "code": "EM-01", "answer": "TakenOff", "item_ids": run.item_id})
    answers = {a.category_id: a for a in EasyAnswer.objects.filter(bid=bid)}
    assert answers["EM-03"].reason == "SAMPLE by others"
    assert answers["EM-03"].checked_by == team.estimator
    assert [i.item_id for i in answers["EM-01"].items.all()] == [run.item_id]

    answers["EM-03"].answer = checklist.RE_REVIEW
    answers["EM-03"].save()
    shown = client.get(url).content.decode()
    assert 'data-code="EM-03" data-answer="ReReview"' in shown and "Re-review" in shown

    sheet = run.sheet
    assert sheet is not None
    keynote = legends.add_row(sheet, kind="Keynote", tag="7", by=team.manager,
                              description="SAMPLE test connection at each riser",
                              source="SAMPLE typed")  # fmt: skip
    assert f'data-legend="{keynote.pk}" data-disposition=""' in client.get(url).content.decode()
    done = client.post(url, {"action": "dispose", "row": keynote.pk, "disposition": "NoQuantity",
                             "reason": "SAMPLE no quantity"})  # fmt: skip
    assert done.status_code == 302
    keynote.refresh_from_db()
    assert keynote.disposition.disposition == "NoQuantity"
    assert client.post(url, {"action": "nothing"}).status_code == 400
