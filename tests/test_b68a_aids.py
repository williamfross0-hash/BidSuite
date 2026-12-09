"""B68a: takeoff aids: typical copies, sheet revisions, sheet progress (design 8.3, 8.3a, 8.4).

Done when: AT-T18 passes (test_at_t18_deductions_and_typical_copies). SAMPLE drawings are
made by WeasyPrint (B34/B35a helpers); nothing is real bid data.
"""

from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _pts, _register, _save, _sheet
from test_b36_detail import _q, _run

from app.core.models import Item, ItemOrigin
from app.rules.tracked import Tracked
from app.takeoff import qa
from app.takeoff.aids import (
    AidRefused,
    copy_typical,
    mark_revision,
    progress_totals,
    register_sheets,
    remeasure_checked,
    set_progress,
)
from app.takeoff.detail import line_from_measurement
from app.takeoff.models import DetailLine, Sheet


def _text(points: list[list[int]]) -> list[list[str]]:
    return [[str(x), str(y)] for x, y in points]


def _row(report: qa.QaReport, name: str) -> qa.CheckRow:
    return next(r for r in report.rows if r.name == name)


@pytest.mark.django_db
def test_at_t18_deductions_and_typical_copies(team: Team) -> None:  # noqa: F811
    """AT-T18: an area with one opening stores both outlines and the net quantity; three
    typical copies get three new Item IDs marked typical of the original."""
    sheet = _sheet(team)  # 1/4" = 1'-0": 180 pt = 10 ft
    outline = _pts((0, 0), (180, 0), (180, 180), (0, 180))
    opening = _pts((0, 0), (90, 0), (90, 90), (0, 90))
    area = _save(sheet, team, "Area", {"outline": outline, "deductions": [opening]},
                 description="SAMPLE floor finish")  # fmt: skip
    stored = area.geometry  # Decimal geometry kept as text (B35a)
    assert stored["outline"] == _text(outline) and stored["deductions"] == [_text(opening)]
    gross: Tracked = getattr(area, "gross")  # noqa: B009
    deducted: Tracked = getattr(area, "deducted")  # noqa: B009
    net: Tracked = getattr(area, "quantity")  # noqa: B009
    assert (gross.value, deducted.value, net.value) == (Decimal(100), Decimal(25), Decimal(75))
    original = line_from_measurement(area, confidence="High", by=team.manager,
                                     location="Level 2", system="SAMPLE finish")  # fmt: skip

    copies = copy_typical(original, ["Level 3", "Level 4", "Level 5"], by=team.manager)

    ids = {c.item_id for c in copies}
    assert len(ids) == 3 and original.item_id not in ids
    for copy, level in zip(copies, ("Level 3", "Level 4", "Level 5"), strict=True):
        saved = DetailLine.objects.get(pk=copy.pk)
        assert saved.typical_of == original.item_id and saved.location == level
        assert (saved.description, saved.unit, saved.system) == (
            "SAMPLE floor finish", "SF", "SAMPLE finish")  # fmt: skip
        assert _q(saved).value == Decimal(75) and saved.measurement is None
        item = Item.objects.get(bid=original.bid, item_id=saved.item_id)
        assert item.origin == ItemOrigin.TAKEOFF
    assert DetailLine.objects.get(pk=original.pk).typical_of == ""
    # a copy of a copy is typical of the first original
    again = copy_typical(copies[0], ["Level 6"], by=team.manager)
    assert again[0].typical_of == original.item_id
    for bad in ([], ["Level 7", " "], ["Level 7", "Level 7"]):
        with pytest.raises(AidRefused):
            copy_typical(original, bad, by=team.manager)


@pytest.mark.django_db
def test_revision_moves_lines_and_flags_remeasure(team: Team) -> None:  # noqa: F811
    """8.3 Revisions: the lines move with their Item IDs, carry the tag and a re-measure
    flag that blocks the label until checked; the old sheet leaves the register."""
    run = _run(team)
    old = run.sheet
    assert old is not None
    new = _sheet(team)
    ids_before = set(DetailLine.objects.filter(bid=run.bid).values_list("item_id", flat=True))

    moved = mark_revision(old, new, "SAMPLE-R2", by=team.manager)

    assert [ln.item_id for ln in moved] == [run.item_id]
    line = DetailLine.objects.get(pk=run.pk)
    assert (line.item_id, line.sheet_id, line.revision, line.remeasure) == (
        run.item_id, new.pk, "SAMPLE-R2", True)  # fmt: skip
    assert set(DetailLine.objects.filter(bid=run.bid).values_list("item_id", flat=True)) == (
        ids_before
    )
    assert Sheet.objects.get(pk=old.pk).replaced_by_id == new.pk
    assert old.pk not in set(register_sheets(run.bid_id).values_list("pk", flat=True))
    row = _row(qa.run(run.bid), qa.REMEASURE)
    assert row.result is qa.Result.FAIL and row.details == (f"{run.item_id}: re-measure flag",)
    with pytest.raises(AidRefused, match="already been replaced"):
        mark_revision(old, new, "SAMPLE-R3", by=team.manager)
    with pytest.raises(AidRefused, match="own revision"):
        mark_revision(new, new, "SAMPLE-R3", by=team.manager)

    remeasure_checked(line, by=team.manager)
    assert _row(qa.run(run.bid), qa.REMEASURE).result is qa.Result.PASS
    with pytest.raises(AidRefused, match="not flagged"):
        remeasure_checked(line, by=team.manager)


@pytest.mark.django_db
def test_sheet_progress_and_not_used_in_qa(team: Team) -> None:  # noqa: F811
    """8.3a sheet progress; 8.4 "Every sheet used or unused-with-reason" and the
    information row with the sheets by status."""
    run = _run(team)
    spare = _register(team, "SAMPLE COVER SHEET")
    report = qa.run(run.bid)
    assert _row(report, qa.SHEETS).result is qa.Result.FAIL

    with pytest.raises(AidRefused, match="reason"):
        set_progress(spare, "Not used", by=team.manager)
    with pytest.raises(AidRefused, match="must be one of"):
        set_progress(spare, "Half done", by=team.manager)
    set_progress(spare, "Not used", by=team.manager, reason="SAMPLE cover sheet, no work shown")
    assert run.sheet is not None
    set_progress(run.sheet, "Complete", by=team.manager, reason="ignored")
    assert Sheet.objects.get(pk=run.sheet.pk).not_used_reason == ""

    report = qa.run(run.bid)
    assert _row(report, qa.SHEETS).result is qa.Result.PASS
    progress = _row(report, qa.PROGRESS)
    assert progress.result is qa.Result.INFORMATION
    assert progress.details == (
        "Not started: 0", "In progress: 0", "Complete: 1", "Not used: 1",
        f"{spare.label}: Not used (SAMPLE cover sheet, no work shown)",
    )  # fmt: skip
    assert progress_totals(run.bid_id)["Not used"] == 1

    replacement = _register(team, "SAMPLE COVER SHEET REV 2")
    mark_revision(spare, replacement, "SAMPLE-R2", by=team.manager)
    with pytest.raises(AidRefused, match="replaced"):
        set_progress(spare, "Complete", by=team.manager)
    # the revision is a new register sheet, not yet used or marked
    assert _row(qa.run(run.bid), qa.SHEETS).details == (
        f"{replacement.label}: not used and not marked Not used with a reason",
    )
    count = _save(replacement, team, "Count", {"marks": _pts((10, 10))}, tag="SAMPLE-T1",
                  description="SAMPLE tag")  # fmt: skip
    assert count.sheet_id == replacement.pk
    assert _row(qa.run(run.bid), qa.SHEETS).result is qa.Result.PASS
