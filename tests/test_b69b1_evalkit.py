"""B69b1: the AI evaluation kit's SYNTHETIC SAMPLE drawings S01 to S10, their answer keys, the
grader and the graded Markdown/JSON report (design 10.7, 8.4b). No AI service is called:
answers are built here from the keys (right ones and planted wrong ones) and checked
against the response schemas the real tasks use. AT-T23 (the ai_eval command) is B69b2.
"""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.ai import evalgrade
from app.ai.chat import ChatAnswer
from app.ai.evaldrawings import QUESTIONS, SAMPLES, Sample, Symbol, drawing, sample
from app.ai.schemas.takeoff import CountOut, EasyScanOut, LegendOut, SheetReadOut
from app.exports import evalreport
from app.exports.evalreport import EvalReport, Failure, Graded
from app.takeoff import tagcount
from app.takeoff.analyzer import PdfiumReader, find_not_to_scale, find_scales

SCALE = 2  # tkotasks.IMAGE_SCALE: 144 pixels an inch


def _box(x: Decimal, y: Decimal, dx: int = 0) -> dict[str, int]:
    cx, cy = int(x * SCALE) + dx, int(y * SCALE)
    return {"x0": cx - 12, "y0": cy - 12, "x1": cx + 12, "y1": cy + 12}


def _tko01(s: Sample, **wrong: object) -> dict[str, Any]:
    row = {"sheet_id": 1, "sheet_number": s.sheet_number, "title": s.title.lower(),
           "discipline": s.discipline, "revision": s.revision, "sheet_date": s.sheet_date,
           **wrong}  # fmt: skip
    out: dict[str, Any] = SheetReadOut.model_validate({"sheets": [row]}).model_dump(mode="json")
    return dict(out["sheets"][0])


def _tko02(s: Sample, qty: int | None = None) -> dict[str, Any]:
    items: list[dict[str, Any]] = [
        {"kind": "Legend", "tag": y.tag, "description": y.description} for y in s.symbols
    ]
    items += [{"kind": "Scope note", "description": n, "assumption": n} for n, _ in s.notes]
    items += [{"kind": "Schedule", "tag": tag, "description": "SAMPLE", "schedule_title": t,
               "quantity": {"value": str(qty if qty is not None else q), "marker": ""}}
              for t, tag, q in s.schedule]  # fmt: skip
    return LegendOut.model_validate({"items": items}).model_dump(mode="json")


def _tko03(y: Symbol, spots: list[tuple[Decimal, Decimal]], dx: int = 0) -> dict[str, Any]:
    row = {"tag": y.tag, "count": 99, "boxes": [_box(x, yy, dx) for x, yy in spots]}
    out: dict[str, Any] = CountOut.model_validate({"counts": [row]}).model_dump(mode="json")
    return dict(out["counts"][0])


def _tko04(s: Sample) -> dict[str, Any]:
    rows = [{"package": "MECH", "code": c, "description": "SAMPLE"} for c in s.easy]
    return EasyScanOut.model_validate({"candidates": rows}).model_dump(mode="json")


def _all_right() -> list[Graded]:
    graded: list[Graded] = []
    for s in SAMPLES:
        graded += evalgrade.tko01(s, _tko01(s))
        graded += evalgrade.tko02(s, _tko02(s))
        for y in s.symbols:
            graded += evalgrade.tko03(s, y, _tko03(y, list(y.new), dx=8), SCALE)
        graded += evalgrade.tko04(s, _tko04(s)) if s.easy else []
    answers = ["Raise an RFI.", "No.", "No, use written dimensions.", "Not as new work."]
    for q, text in zip(QUESTIONS, answers, strict=True):
        graded.append(evalgrade.chat(q, ChatAnswer(answer=text).answer))
    return graded


def test_b69b1_samples_follow_the_10_7_table(tmp_path: Path) -> None:
    """Ten SAMPLE sheets S01 to S10, each one page drawn from its key: the vector sheets'
    text layer holds the title block, the legend, the notes and every printed tag beside its
    symbol; S09 has no text layer; S06 is not to scale; S07 is metric with revision C."""
    assert [s.sample_id for s in SAMPLES] == [f"S{n:02d}" for n in range(1, 11)]
    for s in SAMPLES:
        assert "SAMPLE" in s.title
        path = tmp_path / f"{s.sample_id}.pdf"
        path.write_bytes(drawing(s))
        (page,) = list(PdfiumReader().pages(path))
        assert abs(page.width_pt - s.size[0]) < 1 and abs(page.height_pt - s.size[1]) < 1
        assert page.text_layer is not s.raster
        if s.raster:
            continue
        text = " ".join(page.text.split())
        for want in (s.sheet_number, s.title, f"REVISION: {s.revision}", s.scale,
                     *[n for n, _ in s.notes], *[y.description for y in s.symbols]):  # fmt: skip
            assert want in text, (s.sample_id, want)
        for y in s.symbols:
            found = [(Decimal(x), page.height_pt - Decimal(v)) for x, v, _ in
                     tagcount.find(path, 1, y.tag)]  # fmt: skip
            printed = list(y.new + y.existing) if y.tagged else []
            near = [p for p in printed if any(abs(p[0] - fx) < 36 and abs(p[1] - fy) < 36
                                              for fx, fy in found)]  # fmt: skip
            assert near == printed, (s.sample_id, y.tag)  # every tag beside its own symbol
    assert find_not_to_scale("NOT TO SCALE") and sample("S06").scale == "NOT TO SCALE"
    assert find_scales(sample("S07").scale) and sample("S07").revision == "C"
    s10 = sample("S10").symbols[0]
    assert (len(s10.new), len(s10.existing)) == (6, 3)
    assert sample("S05").schedule[0][2] == 12 and len(sample("S05").symbols[0].new) == 10
    assert len(sample("S08").symbols[0].new) == 30 and not sample("S08").symbols[0].tagged
    assert {y.tag for y in sample("S02").symbols} == {"V1", "V10"}
    with pytest.raises(KeyError, match="S11"):
        sample("S11")


def test_b69b1_right_answers_grade_all_correct() -> None:
    """Answers built from the keys (marks 4 pt off centre, the model's own count ignored,
    case and spacing changed) are all correct; the groups and totals match a full run of
    TKO-01, TKO-02, TKO-03 per legend symbol, TKO-04 where planted, and four questions."""
    graded = _all_right()
    assert [g for g in graded if not g.correct] == []
    report = EvalReport("SAMPLE connector", "OpenAI", "sample-model", "t0", "t1", 42, tuple(graded))
    assert evalreport.summary(report) == {
        "Title-block fields": (50, 50), "Legend tags": (14, 14), "Notes and keynotes": (9, 9),
        "Schedules": (1, 1), "Counts": (14, 14), "Marks within 1/2 inch": (85, 85),
        "Easy-to-miss items": (6, 6), "Ask AI answers": (4, 4),
    }  # fmt: skip


def test_b69b1_wrong_answers_are_caught() -> None:
    """The failures 10.7 reports: existing valves counted (S10), V10 marks given for V1
    (S02), marks far from their items, the schedule's 12 taken as the count (S05), a wrong title
    block field, a missing row, a wrong Ask AI answer."""
    s10, s02, s05 = sample("S10"), sample("S02"), sample("S05")
    v1 = s10.symbols[0]
    got = evalgrade.tko03(s10, v1, _tko03(v1, list(v1.new + v1.existing)), SCALE)
    assert [(g.group, g.correct) for g in got if not g.correct] == [("Counts", False)] + [
        ("Marks within 1/2 inch", False)] * 3  # fmt: skip
    v1_02, v10 = s02.symbols
    got = evalgrade.tko03(s02, v1_02, _tko03(v1_02, list(v10.new)), SCALE)
    assert sum(not g.correct for g in got if g.group.startswith("Marks")) >= 2
    far = evalgrade.tko03(s02, v10, _tko03(v10, list(v10.new), dx=300 * SCALE), SCALE)
    assert far[0].correct and not any(g.correct for g in far[1:])  # count right, marks not
    fd = s05.symbols[0]
    got = evalgrade.tko03(s05, fd, _tko03(fd, list(fd.new) + list(fd.new[:2])), SCALE)
    assert got[0].expected == "10" and got[0].got == "12" and not got[0].correct
    sched = evalgrade.tko02(s05, _tko02(s05, qty=10))
    assert [g.correct for g in sched if g.group == "Schedules"] == [False]
    rev = evalgrade.tko01(s10, _tko01(s10, revision="2"))
    assert [g.item for g in rev if not g.correct] == ["revision"]
    assert all(not g.correct for g in evalgrade.tko01(s10, None)[:4])
    assert evalgrade.tko03(s10, v1, None, SCALE)[0].got == "no row"
    assert not evalgrade.tko02(sample("S04"), {"items": []})[0].correct
    assert not evalgrade.tko04(sample("S07"), {"candidates": []})[0].correct
    assert not evalgrade.chat(QUESTIONS[1], "Yes, count them.").correct
    assert not evalgrade.chat(QUESTIONS[0], None).correct


def test_b69b1_report_markdown_and_json() -> None:
    """The report lists the summary, failed calls and every graded item, in Markdown and
    JSON; a banner (the bid's marking) is bold capitals at the top and bottom."""
    graded = tuple(_all_right()[:6]) + (
        Graded("S01", "TKO-01", "Title-block fields", "title", "A|B", "x", False),
    )  # fmt: skip
    failure = Failure("S09", "TKO-03", "SAMPLE: the response failed its schema")
    report = EvalReport("SAMPLE connector", "OpenAI", "sample-model", "2026-12-11T00:00",
                        "2026-12-11T00:05", 43, graded, (failure,), "cui",
                        ("--only S01", "--no-chat"))  # fmt: skip
    text = evalreport.markdown(report)
    lines = text.strip().split("\n")
    assert lines[0] == lines[-1] == "**CUI**"
    assert "| Title-block fields | 5 | 6 |" in text and "A\\|B" in text
    assert "S09 TKO-03: SAMPLE: the response failed its schema" in text
    assert "--only S01, --no-chat" in text and "real drawings" in text
    data = json.loads(evalreport.as_json(report))
    assert data["banner"] == "cui" and data["calls"] == 43
    assert data["summary"]["Title-block fields"] == {"correct": 5, "graded": 6}
    assert len(data["graded"]) == 7 and data["failures"][0]["sample"] == "S09"
    plain = evalreport.markdown(EvalReport("c", "OpenAI", "m", "a", "b", 0))
    assert "**" not in plain and "None." in plain
