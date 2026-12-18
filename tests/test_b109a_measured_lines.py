"""B109a: viewer measurements become Takeoff Detail lines (design 8.1 step 6, 8.2, 8.3, 8.3a).

Done when: a measurement saved from the viewer is saved with its line (same Item ID), with the
columns and confidence the person chose and a formula text, and nothing is kept when either is
refused (test_viewer_measurement_saves_its_line); a measurement saved before B109a gets its
line from the viewer (test_line_for_a_measurement_without_one); the register sets sheet
progress (Not used needs a reason) and clears a re-measure flag, so QA check 1 and the
re-measure check can pass (test_progress_and_remeasure_from_the_register); a superseded line
is left out of QA, the Takeoff page and estimate quantities (test_superseded_line_left_out).
SAMPLE drawings only; nothing is real bid data.
"""

import json
from collections.abc import Mapping
from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _save, _sheet
from test_b35b_viewer import _config, _package, _url

from app.rules.tracked import Tracked
from app.takeoff import estimatelinks, qa, takeoffpage
from app.takeoff.aids import mark_revision
from app.takeoff.detail import current_lines, unknown_without_rfi
from app.takeoff.measuredline import SOURCE, line_for
from app.takeoff.models import (
    DetailLine,
    LineEntry,
    Measurement,
    SupersededLine,
    WorkbookImport,
)

LENGTH = {"tool": "Length", "geometry": {"points": [[0, 0], [180, 0]]}, "package": "MECH",
          "description": "SAMPLE 2in CHW pipe"}  # fmt: skip


def _row(report: qa.QaReport, name: str) -> qa.CheckRow:
    return next(r for r in report.rows if r.name == name)


def _post(client, url: str, body: Mapping[str, object]):  # type: ignore[no-untyped-def]
    return client.post(url, json.dumps(body), content_type="application/json")


@pytest.mark.django_db
def test_viewer_measurement_saves_its_line(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    _package(team, sheet, "MECH", "SAMPLE mechanical")
    client = _client(team.estimator, team.estimator_secret)
    endpoint = _config(client.get(_url(sheet)).content.decode())["measurements_url"]
    fields = {"system": "SAMPLE CHW", "size": "2in", "location": "Level 1",
              "units_per_purchase": "21"}  # fmt: skip
    saved = _post(client, endpoint, {**LENGTH, "confidence": "High", "fields": fields})
    assert saved.status_code == 201, saved.content
    assert saved.json()["has_line"] is True
    line = DetailLine.objects.get(item_id=saved.json()["item_id"], bid=sheet.bid)
    assert (line.method, line.unit, line.confidence, line.measurement_id) == (
        "Scaled", "LF", "High", Measurement.objects.get(item_id=line.item_id).pk)  # fmt: skip
    assert (line.system, line.size, line.location) == ("SAMPLE CHW", "2in", "Level 1")
    raw: Tracked = getattr(line, "raw_quantity")  # noqa: B009
    per: Tracked = getattr(line, "units_per_purchase")  # noqa: B009
    assert raw.value == Decimal(10) and per.value == Decimal(21)
    assert line.formula.startswith("Scaled polyline, 2 points at")
    assert LineEntry.objects.get(line=line).way == "Measured on screen"
    valve = {"tool": "Count", "geometry": {"marks": [[5, 5]]}, "package": "MECH", "tag": "V1",
             "description": "SAMPLE valve", "confidence": "Medium"}  # fmt: skip
    counted = _post(client, endpoint, valve)
    count_line = DetailLine.objects.get(item_id=counted.json()["item_id"], bid=sheet.bid)
    assert count_line.method == "Counted" and count_line.formula.startswith("1 counted on")
    # refused: nothing is kept, not even the measurement
    before = Measurement.objects.filter(sheet=sheet).count()
    for bad, says in (
        ({**LENGTH, "confidence": "Sure"}, "confidence"),
        ({**LENGTH, "confidence": "High", "fields": {"colour": "red"}}, "not a takeoff line"),
        ({**LENGTH, "confidence": "High", "fields": {"units_per_purchase": "-2"}}, "per"),
        ({**LENGTH, "confidence": "High", "fields": "system"}, "fields"),
    ):
        answer = _post(client, endpoint, bad)
        assert answer.status_code == 400 and says in answer.json()["error"], answer.content
    assert Measurement.objects.filter(sheet=sheet).count() == before
    html = client.get(_url(sheet)).content.decode()
    assert f'<tr data-item="{line.item_id}">' in html
    assert f'class="highlight" data-item="{line.item_id}"' in html
    assert 'id="unlined"' not in html


@pytest.mark.django_db
def test_line_for_a_measurement_without_one(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    _package(team, sheet, "MECH", "SAMPLE mechanical")
    old = _save(sheet, team, "Length", {"points": [[0, 0], [90, 0]]}, description="SAMPLE duct")
    client = _client(team.estimator, team.estimator_secret)
    html = client.get(_url(sheet)).content.decode()
    assert f"Make the line for {old.item_id}" in html
    endpoint = _config(html)["measurements_url"]
    made = _post(client, endpoint, {"line_for": old.item_id, "confidence": "Low"})
    assert made.status_code == 201, made.content
    line = DetailLine.objects.get(item_id=old.item_id, bid=sheet.bid)
    assert line.confidence == "Low" and line.measurement_id == old.pk
    again = _post(client, endpoint, {"line_for": old.item_id, "confidence": "Low"})
    assert again.status_code == 400 and "already has" in again.json()["error"]
    assert _post(client, endpoint, {"line_for": "SAMPLE-0", "confidence": "Low"}).status_code == 404
    assert "Make the line for" not in client.get(_url(sheet)).content.decode()
    assert SOURCE == "Measured on screen"


@pytest.mark.django_db
def test_progress_and_remeasure_from_the_register(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    bid = sheet.bid
    url = reverse("takeoff_register", args=[bid.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    assert _row(qa.run(bid), qa.SHEETS).result is qa.Result.FAIL
    page = client.get(url).content.decode()
    assert 'id="progress-totals"' in page and "Not started 1" in page
    refused = client.post(url, {"action": "progress", "sheet": sheet.pk, "progress": "Not used"})
    assert refused.status_code == 400 and "reason" in refused.content.decode()
    done = client.post(url, {"action": "progress", "sheet": sheet.pk, "progress": "Not used",
                             "reason": "SAMPLE architectural only"})  # fmt: skip
    assert done.status_code == 302
    assert _row(qa.run(bid), qa.SHEETS).result is qa.Result.PASS
    back = client.post(url, {"action": "progress", "sheet": sheet.pk, "progress": "In progress",
                             "back": "viewer"})  # fmt: skip
    assert back.status_code == 302 and back["Location"].startswith(_url(sheet))
    # re-measure: a revision flags the line; the register clears it once checked
    _package(team, sheet, "MECH", "SAMPLE mechanical")
    m = _save(sheet, team, "Length", {"points": [[0, 0], [180, 0]]}, description="SAMPLE pipe")
    line_for(m, confidence="Medium", by=team.manager)
    new = _sheet(team)
    mark_revision(sheet, new, "SAMPLE-R2", by=team.manager)
    assert _row(qa.run(bid), qa.REMEASURE).result is qa.Result.FAIL
    assert "Checked: clear the flag" in client.get(url).content.decode()
    cleared = client.post(url, {"action": "remeasure", "sheet": new.pk, "item": m.item_id})
    assert cleared.status_code == 302
    assert _row(qa.run(bid), qa.REMEASURE).result is qa.Result.PASS
    wrong = client.post(url, {"action": "remeasure", "sheet": new.pk, "item": m.item_id})
    assert wrong.status_code == 400 and "not flagged" in wrong.content.decode()


@pytest.mark.django_db
def test_superseded_line_left_out(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    _package(team, sheet, "MECH", "SAMPLE mechanical")
    first = _save(sheet, team, "Length", {"points": [[0, 0], [180, 0]]}, description="SAMPLE kept")
    second = _save(sheet, team, "Count", {"marks": [[1, 1]]}, tag="V9", description="SAMPLE gone")
    kept = line_for(first, confidence="Low", by=team.manager)
    gone = line_for(second, confidence="Low", by=team.manager)
    gone.remeasure = True
    gone.save()
    accepted = WorkbookImport.objects.create(bid=sheet.bid, file_id=1, sha256="SAMPLE",
                                             created_by=team.manager)  # fmt: skip
    SupersededLine.objects.create(line=gone, by_import=accepted, created_by=team.manager)
    bid = sheet.bid
    assert list(current_lines(bid)) == [kept]
    assert [r.line.item_id for r in takeoffpage.listed(bid.bid_id)] == [kept.item_id]
    assert estimatelinks.quantity(bid, gone.item_id) is None
    assert estimatelinks.quantity(bid, kept.item_id) is not None
    assert _row(qa.run(bid), qa.REMEASURE).result is qa.Result.PASS
    low = _row(qa.run(bid), qa.LOW)
    assert all(gone.item_id not in d for d in low.details)
    assert gone not in unknown_without_rfi(bid)
    assert DetailLine.objects.filter(pk=gone.pk).exists()  # never deleted (8.7)
