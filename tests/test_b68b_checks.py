"""B68b: schedule cross-check, text-layer tag count, double-count check (design 8.3, 8.3a,
8.4).

Done when: AT-T15 (test_at_t15_schedule_cross_check) and AT-T22
(test_at_t22_text_layer_tag_count) pass; AT-T19 is passed in B80 (the double-count warning
is tested here too). SAMPLE drawings are made by WeasyPrint (B34/B35a helpers); nothing is
real bid data.
"""

from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import PLAN, _pts, _register, _save, _sheet
from test_b36_detail import _n
from test_b37_qa import _rfi

from app.rules.tracked import Tracked
from app.takeoff import qa, schedule
from app.takeoff.detail import line_from_measurement
from app.takeoff.models import Measurement, Sheet, TagMatch
from app.takeoff.schedule import ScheduleRefused, add_row, set_disposition
from app.takeoff.tagcount import TagCountRefused, apply, decide, search

SCHEDULE_SHEET = "MECHANICAL EQUIPMENT SCHEDULE\nSAMPLE PIPE SCHEDULE 40 NOTE"
TAGGED = "V1 SAMPLE BALL VALVE\nV10 SAMPLE GATE VALVE\nSEE V1 NOTE 3\nSV1 V1-2"


def _row(report: qa.QaReport, name: str) -> qa.CheckRow:
    return next(r for r in report.rows if r.name == name)


def _count(sheet: Sheet, people: Team, tag: str, *marks: tuple[int, int]) -> Measurement:
    return _save(sheet, people, "Count", {"marks": _pts(*marks)}, tag=tag, description="SAMPLE")


@pytest.mark.django_db
def test_at_t15_schedule_cross_check(team: Team) -> None:  # noqa: F811
    """AT-T15: a schedule title with no rows read fails; a count difference fails until an
    RFI names the tag, then warns; an Out of scope row with a reason is listed as not
    counted."""
    sched = _register(team, SCHEDULE_SHEET)
    plan = _sheet(team)
    assert schedule.schedule_titles(sched) == ["MECHANICAL EQUIPMENT SCHEDULE"]
    assert schedule.schedule_titles(plan) == []
    bid = sched.bid

    report = qa.run(bid)
    row = _row(report, qa.SCHEDULE)
    assert row.result is qa.Result.FAIL and not report.ready
    assert any("MECHANICAL EQUIPMENT SCHEDULE has no schedule rows read" in d for d in row.details)

    add_row(sched, title="MECHANICAL EQUIPMENT SCHEDULE", tag="P-1", quantity=_n("2"),
            by=team.manager)  # fmt: skip
    _count(plan, team, "P-1", (10, 10), (100, 10), (100, 100))  # plan count 3, schedule 2
    row = _row(qa.run(bid), qa.SCHEDULE)
    assert row.result is qa.Result.FAIL
    assert row.details == ("P-1: schedule 2, plan count 3: no RFI names the tag",)

    rfi = _rfi(bid, team, "RFI-001")  # its question does not name P-1
    assert _row(qa.run(bid), qa.SCHEDULE).result is qa.Result.FAIL
    rfi.question = "SAMPLE: schedule shows two P-1 pumps, plan shows three; confirm count"
    rfi.save()
    row = _row(qa.run(bid), qa.SCHEDULE)
    assert row.result is qa.Result.WARNING and not row.blocks
    assert row.details == ("P-1: schedule 2, plan count 3 (RFI RFI-001)",)

    # Out of scope with a reason: left out and listed as not counted
    out = add_row(sched, title="MECHANICAL EQUIPMENT SCHEDULE", tag="AHU-1",
                  quantity=_n("1"), by=team.manager)  # fmt: skip
    assert _row(qa.run(bid), qa.SCHEDULE).result is qa.Result.FAIL  # AHU-1 has no marks
    with pytest.raises(ScheduleRefused):
        set_disposition(out, "Out of scope", by=team.manager)
    set_disposition(out, "Out of scope", by=team.manager, reason="SAMPLE existing to remain")
    row = _row(qa.run(bid), qa.SCHEDULE)
    assert row.result is qa.Result.WARNING
    assert (
        "AHU-1 (MECHANICAL EQUIPMENT SCHEDULE): not counted, SAMPLE existing to remain"
        in row.details
    )
    # an Unknown schedule quantity is never taken as 0
    add_row(sched, title="MECHANICAL EQUIPMENT SCHEDULE", tag="EF-1",
            quantity=Tracked.unknown("SAMPLE unreadable"), by=team.manager)  # fmt: skip
    row = _row(qa.run(bid), qa.SCHEDULE)
    assert row.result is qa.Result.FAIL
    assert "EF-1: schedule Unknown, plan count 0: no RFI names the tag" in row.details


@pytest.mark.django_db
def test_at_t22_text_layer_tag_count(team: Team) -> None:  # noqa: F811
    """AT-T22: searching V1 finds V1 but not V10; the result enters review as a proposal
    and changes nothing until accepted."""
    sheet = _sheet(team, f"{PLAN}\n{TAGGED}")
    before = Measurement.objects.count()

    found = search(sheet, "V1", by=team.manager)

    matches = list(found.matches.order_by("row_no"))
    assert len(matches) == 2  # V1 twice; not V10, SV1 or V1-2
    assert "V1 SAMPLE BALL VALVE" in matches[0].context  # the text around each match
    assert "SEE V1 NOTE 3" in matches[1].context
    assert all(m.decision == "Pending" for m in matches)
    assert Measurement.objects.count() == before  # nothing changes before review
    with pytest.raises(TagCountRefused, match="pending: 1, 2"):
        apply(found, package="MECH", description="SAMPLE valves", by=team.manager)
    decide(matches[0], True, by=team.manager)
    decide(matches[1], False, by=team.manager)  # the note mention is unticked
    with pytest.raises(TagCountRefused, match="already Accepted"):
        decide(matches[0], False, by=team.manager)
    assert Measurement.objects.count() == before

    saved = apply(found, package="MECH", description="SAMPLE valves", by=team.manager)

    assert saved is not None and saved.tag == "V1" and saved.tool == "Count"
    assert getattr(saved, "quantity").value == Decimal(1)  # noqa: B009
    first = TagMatch.objects.get(pk=matches[0].pk)
    assert saved.geometry == {"marks": [[first.x, first.y]]}
    assert first.decided_by == team.manager and first.decided_at is not None
    with pytest.raises(TagCountRefused, match="already applied"):
        apply(found, package="MECH", description="SAMPLE valves", by=team.manager)
    with pytest.raises(TagCountRefused, match="raster"):
        search(_register(team, ""), "V1", by=team.manager)


@pytest.mark.django_db
def test_double_count_warning(team: Team) -> None:  # noqa: F811
    """8.3a double-count check (AT-T19 is passed in B80): a QA Warning, never a Fail."""
    sheet = _sheet(team)
    bid = sheet.bid
    assert _row(qa.run(bid), qa.DOUBLE).result is qa.Result.PASS
    a = _count(sheet, team, "V1", (10, 10), (300, 300))
    b = _count(sheet, team, "V2", (10, 10))  # same spot, other tag
    _count(sheet, team, "V1", (310, 310))  # 14 pt from a V1 mark: within 1/4 inch
    _count(sheet, team, "V1", (400, 300))  # far away
    run = _pts((0, 0), (180, 0))
    first = _save(sheet, team, "Length", {"points": run}, description="SAMPLE pipe")
    second = _save(sheet, team, "Length", {"points": run}, description="SAMPLE pipe")
    line_from_measurement(first, confidence="High", by=team.manager, system="SAMPLE PG")
    line_from_measurement(second, confidence="High", by=team.manager, system="SAMPLE PG")

    row = _row(qa.run(bid), qa.DOUBLE)

    assert row.result is qa.Result.WARNING and not row.blocks
    text = "\n".join(row.details)
    assert f"{a.item_id} and {b.item_id}: two count marks on the same spot" in text
    assert text.count("marks within 1/4 inch") == 1
    assert f"{first.item_id} and {second.item_id}: same shape measured twice" in text
    assert f"{first.item_id} and {second.item_id}: identical lines (same package)" in text
