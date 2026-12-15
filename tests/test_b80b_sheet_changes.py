"""B80b: sheet change lists for revised sheets: the text-layer comparison and AI task TKO-06
(design 8.3c, 8.3 Revisions, 10.2a). SAMPLE data only: synthetic drawings made by
WeasyPrint and a fake AI service; no real drawing, bid or model.

Done when: AT-T29 passes (test_at_t29_sheet_change_list); the TKO-06 template passes the
harness (test_b80b_template_passes_the_harness).
"""

import json
from collections.abc import Iterator
from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b27a_gateway import Gate, _connector
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _register, _save
from test_b41a_tko import _rows
from test_b65_clients import FakeNet

from app.ai import sheetchangetask, tasks, tkocount, tkotasks, tkotemplates
from app.ai.clients import provider_clients
from app.ai.contracts import Connector
from app.ai.gateway import Gateway
from app.ai.models import AiOffer, AiReviewRow, Decision
from app.ai.prompting import Harness
from app.core.access import DbRoleTable
from app.takeoff import changes
from app.takeoff.aids import mark_revision
from app.takeoff.detail import line_from_measurement
from app.takeoff.models import DetailLine, Sheet, SheetChange
from app.takeoff.register import _stored_path

OLD = "SAMPLE PLAN\nV1 SAMPLE BALL VALVE 2 INCH\nSAMPLE A\nOLD NOTE 9 DEMOLISH\nSAMPLE B"
NEW = "SAMPLE PLAN\nV1 SAMPLE BALL VALVE 3 INCH\nSAMPLE A\nSAMPLE B\nNOTE 5 INSULATION"
ADDED, REMOVED = ("Added", "", "NOTE 5 INSULATION"), ("Removed", "OLD NOTE 9 DEMOLISH", "")


def _gateway(people: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(tkotasks.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(people.compliance.pk), conn, True),
        post_processors={"TKO-03": tkocount.recount},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:  # noqa: F811
    conn, net = _connector(image_input=True).as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _centre(sheet: Sheet, text: str) -> list[str]:
    word = next(w for w in changes.words(_stored_path(sheet.bid_file), sheet.page)
                if w.text == text)  # fmt: skip
    return [str((word.box[0] + word.box[2]) / 2), str((word.box[1] + word.box[3]) / 2)]


def _line(sheet: Sheet, people: Team, mark: list[str], what: str) -> DetailLine:
    found = _save(sheet, people, "Count", {"marks": [mark]}, tag="V1", description=what)
    return line_from_measurement(found, confidence="High", by=people.manager)


def _image_rows(new: Sheet, cited: bool = True) -> str:
    cite = [{"document_id": str(new.bid_file_id), "page": new.page}] if cited else []
    return json.dumps({"changes": [
        {"kind": "Changed", "text_before": "SAMPLE valve, no cloud",
         "text_after": "SAMPLE valve inside a revision cloud", "location": "SAMPLE grid C-4",
         "box": {"x0": 100, "y0": 200, "x1": 160, "y1": 240}, "item_ids": ["NOT-A-LINE"],
         "citations": cite},
        {"kind": "Added", "text_after": "SAMPLE redrawn duct run",
         "location": "SAMPLE grid A-1", "box": {"x0": 440, "y0": 200, "x1": 470, "y1": 230},
         "citations": []},
    ]})  # fmt: skip


def test_b80b_template_passes_the_harness() -> None:
    """10.2a "Testing": TKO-06 fills from SAMPLE fixtures with every slot and rule."""
    six = tkotemplates.TKO_06
    fixtures: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "scaling": [{"sheet_id": 1, "check": {"result": "Pass"}}],
        "specs": {"value": None, "marker": "Unknown"},
        "addenda": {"register": []},
        "intake": {"answers": {"Scope": "SAMPLE mechanical"}},
        "rfis": [],
        "old_sheet": {"sheet_id": 1, "label": "SAMPLE M-101"},
        "new_sheet": {"sheet_id": 2, "label": "SAMPLE M-101 rev B"},
        "revision": "SAMPLE-B",
        "text_changes": {"image_only": False, "rows": []},
        "lines": [{"item_id": "MECH-0001", "description": "SAMPLE valve"}],
        "image": {"width_px": 1190, "height_px": 1684, "origin": "top-left"},
    }
    assert Harness().check(six, fixtures, six.task_rules) == []
    assert (six.template_id, six.version) == ("TPL-TKO-06", "1.0")
    assert "TKO-06" in tasks.TASKS and "TKO-06" in tasks.WRITERS
    assert tasks.TASKS["TKO-06"].rows_field == "changes"
    assert tasks.TASKS["TKO-06"].task.needs_images


@pytest.mark.django_db
def test_at_t29_sheet_change_list(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-T29: on a vector sheet the text comparison lists added, removed and changed text
    without AI; TKO-06 rows cite locations on the new sheet; on a raster sheet the list is
    marked image only; lines on the revised sheet stay flagged for re-measure."""
    old, new = _register(team, OLD), _register(team, NEW)
    near_line = _line(old, team, _centre(old, "2"), "SAMPLE 2 IN BALL VALVE")
    far_line = _line(old, team, ["10", "10"], "SAMPLE far valve")

    mark_revision(old, new, "SAMPLE-B", by=team.manager)

    assert not ai.sent  # the text comparison makes no AI call
    listed = changes.change_list(new)
    assert not listed.image_only and listed.revision == "SAMPLE-B"
    rows = {(r.kind, r.text_before, r.text_after): r for r in listed.rows}
    assert set(rows) == {("Changed", "2", "3"), ADDED, REMOVED}
    changed = rows[("Changed", "2", "3")]
    assert changed.source == "Text" and changed.status == "Proposed"
    assert changed.item_ids == [near_line.item_id]  # within 1/2 inch; far_line is not
    assert changed.ai_call_log_id is None and Decimal(changed.x0) < Decimal(changed.x1)
    # TKO-06 is offered when the revision is recorded (7.8), never run by itself
    offer = AiOffer.objects.get(task_id="TKO-06", source=f"sheet-revision:{old.pk}")

    ai.content = _image_rows(new)
    tasks.accept_offer(offer, team.estimator)
    sent = json.dumps(ai.sent[-1].body, ensure_ascii=False)
    assert "Text changes found" in sent and "NOTE 5 INSULATION" in sent
    assert near_line.item_id in sent  # Lines on the new sheet
    image = [r for r in changes.change_list(new).rows if r.source == "Image"]
    assert [r.status for r in image] == ["Proposed", "Proposed"]
    first = image[0]
    assert first.ai_call_log_id is not None and first.location == "SAMPLE grid C-4"
    assert first.ai_proposal_id == f"ai_review_row:{_rows('TKO-06')[0].pk}"
    # the box is on the new sheet, in PDF points: 100-160 px at 144 px/in = 50-80 pt
    assert (Decimal(first.x0), Decimal(first.x1)) == (Decimal(50), Decimal(80))
    assert first.item_ids == []  # NOT-A-LINE is not a line on the sheet; nothing near
    assert image[1].item_ids == [near_line.item_id]  # its box is at the valve tag "2"

    # the Estimator decides each row; an Image row with no new-sheet citation is refused
    changes.decide(changed, "Accepted", by=team.estimator)
    edited = changes.decide(rows[REMOVED], "Edited", by=team.estimator,
                            values={"kind": "Changed", "text_after": "NOTE 9 MOVED"})  # fmt: skip
    assert edited.edited is not None and edited.edited["kind"] == "Changed"
    assert edited.kind == "Removed" and edited.status == "Edited"  # the proposal is kept
    changes.decide(rows[ADDED], "Dismissed", by=team.estimator)
    changes.decide(first, "Accepted", by=team.estimator)
    assert AiReviewRow.objects.get(pk=_rows("TKO-06")[0].pk).decision == Decision.ACCEPTED
    with pytest.raises(changes.ChangeRefused, match="cite the new sheet"):
        changes.decide(image[1], "Accepted", by=team.estimator)
    changes.decide(image[1], "Dismissed", by=team.estimator)
    assert AiReviewRow.objects.get(pk=_rows("TKO-06")[1].pk).decision == Decision.REJECTED
    with pytest.raises(changes.ChangeRefused, match="already"):
        changes.decide(changed, "Dismissed", by=team.estimator)
    # whatever the list says, the lines on the revised sheet stay flagged for re-measure
    for line in DetailLine.objects.filter(pk__in=[near_line.pk, far_line.pk]):
        assert line.sheet_id == new.pk and line.remeasure

    # a raster sheet: no text comparison, the list is marked image only, TKO-06 only
    scan_old, scan_new = _register(team, ""), _register(team, "")
    mark_revision(scan_old, scan_new, "SAMPLE-C", by=team.manager)
    scanned = changes.change_list(scan_new)
    assert scanned.image_only and scanned.rows == ()
    ai.content = _image_rows(scan_new)
    sheetchangetask.start_on_revision(scan_new, team.estimator)
    assert {r.source for r in changes.change_list(scan_new).rows} == {"Image"}
    assert '\\"image_only\\": true' in json.dumps(ai.sent[-1].body, ensure_ascii=False)


@pytest.mark.django_db
def test_b80b_refusals(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """A sheet that is no revision, a decision outside the change list or by someone who
    is not the Estimator, and a bad edit are refused."""
    old, new = _register(team, OLD), _register(team, NEW)
    with pytest.raises(tasks.StartRefused, match="not the revision"):
        sheetchangetask.start_on_revision(new, team.estimator)
    with pytest.raises(tasks.StartRefused, match="revised sheet"):
        tasks.start_task("TKO-06", new.bid, team.estimator)
    mark_revision(old, new, "SAMPLE-B", by=team.manager)
    text = changes.change_list(new).rows[0]  # 2 -> 3
    with pytest.raises(changes.ChangeRefused, match="Only the Estimator"):
        changes.decide(text, "Accepted", by=team.outsider)
    with pytest.raises(changes.ChangeRefused, match="choose one of"):
        changes.decide(text, "Proposed", by=team.estimator)
    for bad, why in (({"kind": "Moved"}, "kind must be"), ({"item_ids": ["X-1"]}, "Item IDs"),
                     ({"text_after": ""}, "text after"), ({"box": [1]}, "only these")):  # fmt: skip
        with pytest.raises(changes.ChangeRefused, match=why):
            changes.decide(text, "Edited", by=team.estimator, values=bad)
    assert SheetChange.objects.get(pk=text.pk).status == "Proposed"

    ai.content = _image_rows(new)
    sheetchangetask.start_on_revision(new, team.estimator)
    review = _rows("TKO-06")[0]
    with pytest.raises(tasks.DecisionRefused, match="change list"):
        tasks.decide(review, team.estimator, Decision.ACCEPTED)  # not around the list
    sheetchangetask.decide_row(review, team.estimator, Decision.EDITED,
                               {"location": "SAMPLE grid C-5", "box": {"x0": 1}})  # fmt: skip
    change = SheetChange.objects.get(ai_proposal_id=f"ai_review_row:{review.pk}")
    assert change.status == "Edited" and change.edited is not None
    assert change.edited["location"] == "SAMPLE grid C-5"
    decided = AiReviewRow.objects.get(pk=review.pk)
    assert decided.edited is not None and decided.edited["location"] == "SAMPLE grid C-5"
