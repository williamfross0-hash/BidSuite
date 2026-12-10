"""B69a: checks on takeoff AI results (design 8.4b) and the standalone workbook import (8.7
note). SAMPLE data only: synthetic drawings with known text, a fake AI service and SAMPLE
workbooks; no real drawing, bid or model.

Done when: AT-T20 (test_at_t20_citation_and_repeat_flags), AT-T21
(test_at_t21_count_position_check) and AT-T24 (B40's test_at_t24_cross_bid_import, plus
test_at_t24_standalone_workbook_import here) pass.
"""

import io
import json
from decimal import Decimal
from typing import Any

import pytest
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _register
from test_b38a_workbook import _bid as _workbook_bid
from test_b39a_upload import _file
from test_b39b_manual import _rfi
from test_b41a_tko import LEGEND_SHEET, _cite, _rows
from test_b41b_tko03 import _plan, _top, ai  # noqa: F401
from test_b65_clients import FakeNet

from app.ai import tasks, tkochecks, tkocount, tkotasks, tkotemplates
from app.ai.models import AiReviewRow, Decision
from app.ai.tkochecks import RASTER, check
from app.exports.xlsx import META_SHEET
from app.takeoff import legends, workbook
from app.takeoff.importreview import ImportRefused, accept, compare
from app.takeoff.models import DetailLine, LegendRow, LineEntry, Measurement, Sheet
from app.takeoff.register import _stored_path
from app.takeoff.tagcount import find

pytestmark = pytest.mark.django_db
STANDALONE = "SAMPLE-TKO-V1-0042"  # a bid number in the standalone app (another system)


def _tko02(
    sheet: Sheet, net: FakeNet, people: Team, items: list[dict[str, Any]]
) -> list[AiReviewRow]:
    net.content = json.dumps({"items": items})
    tkotasks.start_on_sheet("TKO-02", sheet, people.estimator)
    return _rows("TKO-02")[-len(items) :]


def test_cited_text_split_into_pieces() -> None:
    """8.4b: quotes joined with ";", "|", "." or "," are checked separately."""
    page = "SAMPLE   MECHANICAL LEGEND\nV1 BALL VALVE V2 GATE VALVE"
    row = {"description": "ball valve; GATE VALVE | butterfly valve. V2, Check valve"}
    assert tkochecks.missing_pieces(row, ("description",), page) == [
        "butterfly valve", "Check valve"]  # fmt: skip


def test_at_t20_citation_and_repeat_flags(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-T20: cited text that is not on a vector page is flagged; a TKO-02 row repeating a
    recorded RFI is flagged; neither is accepted automatically."""
    legend = _register(team, LEGEND_SHEET, "SAMPLE_Legend.pdf")
    bid = legend.bid
    _rfi(bid, team, "RFI-SAMPLE-69")  # recorded RFI: "SAMPLE length?"
    legends.add_row(legend, kind="Legend", tag="V2", description="GATE VALVE",
                    source="SAMPLE legend", by=team.estimator)  # fmt: skip
    rows = _tko02(legend, ai, team, [
        {"kind": "Legend", "tag": "V1", "description": "BALL VALVE", "citations": _cite(legend)},
        {"kind": "Legend", "tag": "V2", "description": "BUTTERFLY VALVE; SEE SPEC 23 05 23",
         "citations": _cite(legend)},
        {"kind": "Scope note", "description": "MECHANICAL LEGEND",
         "rfi": {"rfi_id": "RFI-SAMPLE-70", "question": "sample  LENGTH?"},
         "citations": _cite(legend)},
        {"kind": "Legend", "tag": "V2", "description": "gate valve", "citations": _cite(legend)},
        {"kind": "Keynote", "tag": "4", "description": "BALL VALVE", "citations": []},
    ])  # fmt: skip
    found = [check(r) for r in rows]
    assert found[0] == tkochecks.Checked()  # every cited piece is on the page, no repeat
    assert found[1].flags == (
        f'Cited text "BUTTERFLY VALVE" is not on {legend}',
        f'Cited text "SEE SPEC 23 05 23" is not on {legend}',
    )
    assert found[2].flags == ("Repeats recorded RFI RFI-SAMPLE-69",)
    assert found[3].flags == (f"Repeats the recorded legend row V2 on {legend}",)
    assert found[4].flags == ("No citation on a drawing page of this bid's sheet register",)
    # Flags never decide a row: every row waits for a person, nothing was written.
    assert {r.decision for r in rows} == {Decision.PENDING}
    assert LegendRow.objects.filter(bid=bid).count() == 1

    # TKO-01: a title-block value the page does not carry is flagged too.
    ai.content = json.dumps({"sheets": [
        {"sheet_id": legend.pk, "sheet_number": "M-001", "title": "SAMPLE MECHANICAL LEGEND",
         "revision": "", "citations": _cite(legend)}]})  # fmt: skip
    tasks.start_task("TKO-01", bid, team.estimator)
    assert check(_rows("TKO-01")[-1]).flags == (f'Cited text "M-001" is not on {legend}',)

    # The AI review page shows the flags next to the row, which can still be decided.
    html = _client(team.estimator, team.estimator_secret).get(
        reverse("bid_ai", args=[bid.bid_id])).content.decode()  # fmt: skip
    assert "Repeats recorded RFI RFI-SAMPLE-69" in html and 'class="flags"' in html
    assert "SEE SPEC 23 05 23" in html and f'value="{rows[2].pk}"' in html
    tasks.decide(rows[1], team.estimator, Decision.REJECTED)
    assert AiReviewRow.objects.get(pk=rows[1].pk).decision == Decision.REJECTED


def _boxes(sheet: Sheet, points: list[tuple[Decimal, Decimal]]) -> list[dict[str, int]]:
    """20 px boxes centred on PDF points (page image at 144 px an inch, top-left origin)."""
    top, scale = _top(sheet), tkotasks.IMAGE_SCALE
    out = []
    for x, y in points:
        cx, cy = int(x * scale), int((top - y) * scale)
        out.append({"x0": cx - 10, "y0": cy - 10, "x1": cx + 10, "y1": cy + 10})
    return out


def _count(sheet: Sheet, net: FakeNet, people: Team, tag: str, boxes: list[Any]) -> AiReviewRow:
    net.content = json.dumps({"counts": [
        {"tag": tag, "description": "SAMPLE", "count": len(boxes), "boxes": boxes,
         "notes": "1 left out: marked (E)", "citations": _cite(sheet)}]})  # fmt: skip
    tkocount.start_count(sheet, tag, people.estimator)
    return _rows("TKO-03")[-1]


def test_at_t21_count_position_check(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-T21: a TKO-03 mark more than 1/2 inch from its tag is flagged; the check is skipped
    when tags are not printed beside every symbol and on raster sheets; items marked (E)
    are left out by template 1.1."""
    plan = _plan(team, "MECH")  # PLAN_SHEET prints V1 twice
    tags = [(Decimal(x), Decimal(y)) for x, y, _ in find(_stored_path(plan.bid_file), 1, "V1")]
    assert len(tags) == 2
    (x1, y1), (x2, y2) = tags
    near = [(x1 + 8, y1 - 10), (x2 + 8, y2 - 10)]  # under 1/2 inch (36 pt) from each tag
    assert check(_count(plan, ai, team, "V1", _boxes(plan, near))) == tkochecks.Checked()

    far = [near[0], (x2, y2 - 120)]  # 120 pt away, as in the 10.7 live results
    row = _count(plan, ai, team, "V1", _boxes(plan, far))
    assert check(row).flags == ("Mark 2 is more than 1/2 inch on paper from any V1 tag",)

    three = [*near, (x1 + 4, y1 - 40)]
    assert check(_count(plan, ai, team, "V1", _boxes(plan, three))).flags == (
        "The sheet's text shows V1 2 times; the AI proposes 3",
        "Mark 3 is more than 1/2 inch on paper from any V1 tag",
    )

    # Tags not printed beside the symbols: skipped, with the reason.
    legends.add_row(plan, kind="Legend", tag="FD9", description="SAMPLE FLOOR DRAIN",
                    source="SAMPLE legend", by=team.estimator)  # fmt: skip
    skipped = check(_count(plan, ai, team, "FD9", _boxes(plan, near)))
    assert skipped.flags == () and "FD9 is not printed" in skipped.notes[0]

    # Raster sheet: no text layer, none of the checks can run; the note says so.
    raster = _register(team, "", "SAMPLE_Scan.pdf")
    assert raster.kind == "Raster"
    legends.add_row(raster, kind="Legend", tag="V1", description="SAMPLE BALL VALVE",
                    source="SAMPLE legend", by=team.estimator)  # fmt: skip
    scanned = check(_count(raster, ai, team, "V1", [{"x0": 1, "y0": 1, "x1": 9, "y1": 9}]))
    assert scanned == tkochecks.Checked((), (RASTER,))
    assert "confidence stays at Medium" in RASTER and tkocount.CONFIDENCE == "Medium"

    # (E) items are left out by TKO-03 template 1.1 (8.4b New work only).
    three_template = tkotemplates.TKO_03
    assert three_template.version == "1.1"
    assert any("(E)" in r and "demolish" in r.lower() for r in three_template.task_rules)

    # The review page shows the flag and the notes; the row still waits for a person.
    html = _client(team.estimator, team.estimator_secret).get(
        reverse("bid_ai", args=[plan.bid.bid_id])).content.decode()  # fmt: skip
    assert "Mark 2 is more than 1/2 inch" in html and "Raster sheet" in html
    assert row.decision == Decision.PENDING and not Measurement.objects.exists()


def _standalone(data: bytes) -> bytes:
    """The workbook as the standalone app would give it: _bidsuite names a bid in another
    system (8.7 note). Only the bid reference and number change."""
    book = load_workbook(io.BytesIO(data))
    meta = book[META_SHEET]
    for key, cell in ((r[0].value, r[1]) for r in meta.iter_rows(min_row=1, max_col=2)):
        if key == "bid_ref":
            cell.value = "standalone-sample-7f3a"
        elif key == "bid_no":
            cell.value = STANDALONE
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_at_t24_standalone_workbook_import(team: Team) -> None:  # noqa: F811
    """AT-T24 (8.7 note): a standalone workbook needs the target bid confirmed; every row,
    even one whose Item ID clashes with a line of this bid, is new and gets a BidSuite Item
    ID; the app's original Item ID is kept in the source reference."""
    bid, run, hidden = _workbook_bid(team)
    upload = _file(bid, team, _standalone(workbook.export_workbook(bid, "sample")))
    unconfirmed = compare(bid, upload.file_id)
    assert any(STANDALONE in p.message and "confirm" in p.message
               for p in unconfirmed.report.errors())  # fmt: skip
    with pytest.raises(ImportRefused):
        accept(bid, upload.file_id, by=team.estimator, decisions={})

    review = compare(bid, upload.file_id, confirm_bid=True)
    assert sorted(r.item_id for r in review.added) == sorted([run.item_id, hidden.item_id])
    assert not (review.changed or review.missing or review.conflicts)
    record = accept(bid, upload.file_id, by=team.estimator, decisions={}, confirm_bid=True)
    assert record.cross_bid and len(record.new_item_ids) == 2
    assert not {run.item_id, hidden.item_id} & set(record.new_item_ids)
    for new_id in record.new_item_ids:
        entry = LineEntry.objects.get(line=DetailLine.objects.get(bid=bid, item_id=new_id))
        assert f"{STANDALONE} Item ID " in entry.source_document
    entries = LineEntry.objects.filter(line__bid=bid, way="Workbook upload")
    originals = {e.source_document.rsplit("Item ID ", 1)[1] for e in entries}
    assert originals == {run.item_id, hidden.item_id}
    assert DetailLine.objects.get(pk=run.pk).description == run.description  # untouched
