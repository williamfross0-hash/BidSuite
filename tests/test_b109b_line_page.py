"""B109b: the line page changes any line, makes typical copies and marks superseded
(design 8.2, 8.3a typical copies, 8.7 Mark superseded; ported from the standalone app, 8.8).

Done when: a measured line's 8.2 columns, Confidence, Waste % and Units per Purchase Unit are
saved from the line page while its quantity, method and unit stay as measured
(test_measured_line_columns_saved_quantity_kept); the line page marks a line superseded with
a reason, never deletes it, and takes no more changes; a line with component lines is refused
(test_mark_superseded_from_the_line_page); typical copies are made from the page (AT-T18
page; test_typical_copies_from_the_line_page); a superseded row needs an import or a reason
(test_superseded_needs_import_or_reason).
SAMPLE drawings only; nothing is real bid data.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _save, _sheet
from test_b35b_viewer import _package

from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff.detail import LineRefused, current_lines, save_line
from app.takeoff.lineedit import mark_superseded
from app.takeoff.measuredline import line_for
from app.takeoff.models import DetailLine, LineEntry, SupersededLine


def _measured(people: Team) -> DetailLine:
    sheet = _sheet(people)
    if not DetailLine.objects.filter(bid=sheet.bid).exists():
        _package(people, sheet, "MECH", "SAMPLE mechanical")
    m = _save(sheet, people, "Length", {"points": [[0, 0], [180, 0]]}, description="SAMPLE pipe")
    return line_for(m, confidence="Medium", by=people.manager)


def _url(line: DetailLine) -> str:
    return reverse("takeoff_line", args=[line.bid.bid_id, line.item_id])


def _t(line: DetailLine, name: str) -> Tracked:
    value: Tracked = getattr(DetailLine.objects.get(pk=line.pk), name)
    return value


@pytest.mark.django_db
def test_measured_line_columns_saved_quantity_kept(team: Team) -> None:  # noqa: F811
    line = _measured(team)
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(_url(line)).content.decode()
    assert 'id="made-elsewhere"' in page and 'id="quantity-source" disabled' in page
    post = {"description": "SAMPLE 2in CHW pipe", "system": "SAMPLE CHW", "size": "2in",
            "confidence": "High", "waste": "5", "units_per_purchase": "21",
            "quantity": "999", "method": "Counted", "unit": "EA"}  # fmt: skip
    saved = client.post(_url(line), post)
    assert saved.status_code == 302, saved.content.decode()[:400]
    after = DetailLine.objects.get(pk=line.pk)
    assert (after.description, after.system, after.size, after.confidence) == (
        "SAMPLE 2in CHW pipe", "SAMPLE CHW", "2in", "High")  # fmt: skip
    assert (after.method, after.unit) == ("Scaled", "LF")
    assert _t(line, "raw_quantity").value == Decimal(10)
    assert _t(line, "waste").value == Decimal("0.05")
    assert _t(line, "units_per_purchase").value == Decimal(21)
    assert LineEntry.objects.get(line=line).way == "Measured on screen"
    blank = client.post(_url(line), {**post, "description": " "})
    assert blank.status_code == 400 and "description is required" in blank.content.decode()


@pytest.mark.django_db
def test_mark_superseded_from_the_line_page(team: Team) -> None:  # noqa: F811
    line = _measured(team)
    client = _client(team.estimator, team.estimator_secret)
    refused = client.post(_url(line), {"action": "supersede", "reason": " "})
    assert refused.status_code == 400 and "reason" in refused.content.decode()
    done = client.post(_url(line), {"action": "supersede", "reason": "SAMPLE duplicate run"})
    assert done.status_code == 302 and "marked+superseded" in done["Location"]
    row = SupersededLine.objects.get(line=line)
    assert (row.reason, row.by_import_id) == ("SAMPLE duplicate run", None)
    assert line not in current_lines(line.bid) and DetailLine.objects.filter(pk=line.pk).exists()
    page = client.get(_url(line)).content.decode()
    assert 'id="superseded"' in page and 'id="line-form"' not in page
    again = client.post(_url(line), {"action": "supersede", "reason": "SAMPLE again"})
    assert again.status_code == 400 and "is superseded" in again.content.decode()
    edit = client.post(_url(line), {"description": "SAMPLE", "confidence": "Low"})
    assert edit.status_code == 400 and "is superseded" in edit.content.decode()
    # a run with current component lines (8.6) is refused
    parent = _measured(team)
    save_line(parent.bid, package="MECH", description="SAMPLE elbow", method="Counted",
              unit="EA", raw_quantity=Tracked(Decimal(2), Marker.NONE), confidence="Low",
              by=team.manager, texts={"parent_item_id": parent.item_id})  # fmt: skip
    with pytest.raises(LineRefused, match="component lines"):
        mark_superseded(parent, reason="SAMPLE", by=team.manager)


@pytest.mark.django_db
def test_typical_copies_from_the_line_page(team: Team) -> None:  # noqa: F811
    line = _measured(team)
    client = _client(team.estimator, team.estimator_secret)
    made = client.post(_url(line), {"action": "copy", "locations": "Level 2\r\nLevel 3\r\n"})
    assert made.status_code == 302 and "Typical+copies" in made["Location"]
    copies = DetailLine.objects.filter(bid=line.bid, typical_of=line.item_id).order_by("item_id")
    assert [c.location for c in copies] == ["Level 2", "Level 3"]
    assert all(c.item_id != line.item_id and c.measurement_id is None for c in copies)
    same = client.post(_url(line), {"action": "copy", "locations": "Level 4\nLevel 4"})
    assert same.status_code == 400 and "different location" in same.content.decode()
    page = client.get(made["Location"]).content.decode()
    assert 'id="note"' in page and copies[0].item_id in page


@pytest.mark.django_db
def test_superseded_needs_import_or_reason(team: Team) -> None:  # noqa: F811
    line = _measured(team)
    with pytest.raises(IntegrityError), transaction.atomic():
        SupersededLine.objects.create(line=line, created_by=team.manager)
