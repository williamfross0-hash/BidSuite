"""B64a: takeoff "easy to miss" checklist, legend dispositions and the revision reset
(design 8.4a; AT-T6, AT-T7, AT-T8). SAMPLE data only."""

from collections.abc import Iterator

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _pts, _save, _sheet
from test_b37_qa import _rfi
from test_b38a_workbook import _bid

from app.estimating.models import Bid
from app.rules.status import TakeoffStatus
from app.takeoff import checklist, legends, qa
from app.takeoff.aids import mark_revision
from app.takeoff.models import (
    DetailLine,
    EasyAnswer,
    EasyCategory,
    EasyCategoryDeleteRefused,
    LegendRow,
    TakeoffAssumption,
)

CODES = tuple(f"EM-0{n}" for n in range(1, 10))


@pytest.fixture
def legend_stand_in() -> Iterator[None]:
    """A SAMPLE Pass stand-in for the legend check only, so the easy-to-miss row decides."""
    qa.register_check(qa.LEGEND, lambda bid: qa.Outcome(qa.Result.PASS, ("SAMPLE stand-in",)))
    yield
    qa.register_check(qa.LEGEND, None)


def _row(report: qa.QaReport, name: str) -> qa.CheckRow:
    return next(r for r in report.rows if r.name == name)


def _answer_rest(bid: Bid, people: Team, line: DetailLine, skip: str = "") -> None:
    """Answer EM-01 to EM-09 for MECH with each kind of answer and its evidence."""
    rfi = _rfi(bid, people, "RFI-SAMPLE-64")
    evidence: dict[str, tuple[str, dict[str, object]]] = {
        "EM-01": ("TakenOff", {"item_ids": [line.item_id]}),
        "EM-02": ("NotShown", {"sheets_reviewed": "SAMPLE M-101"}),
        "EM-03": ("OutOfScope", {"reason": "SAMPLE firestopping by others (intake answer)"}),
        "EM-04": ("RFIRaised", {"rfi_id": rfi.rfi_id}),
        "EM-05": ("NotApplicable", {"reason": "SAMPLE no trim on process piping"}),
    }
    for code in CODES:
        if code == skip:
            continue
        value, kw = evidence.get(code, ("NotApplicable", {"reason": f"SAMPLE {code} none"}))
        checklist.answer(bid, "MECH", code, value, by=people.estimator, **kw)  # type: ignore[arg-type]


@pytest.mark.django_db
def test_seeded_categories() -> None:
    """8.4a.2: fifteen seeded categories, EM-01 to EM-09 at takeoff; core rows stay (and
    added rows too: records are never deleted)."""
    assert [c.code for c in checklist.categories()] == list(CODES)
    scope = EasyCategory.objects.filter(applies_at="ScopeMap").order_by("code")
    assert [c.label for c in scope] == ["Mobilization", "Phasing", "Access restrictions",
                                        "Shutdowns", "Commissioning", "Closeout"]  # fmt: skip
    assert EasyCategory.objects.get(code="EM-09").source_cite == "Takeoff §2, §3"
    with pytest.raises(EasyCategoryDeleteRefused):
        EasyCategory.objects.get(code="EM-01").delete()
    added = EasyCategory.objects.create(
        code="EM-90", label="SAMPLE added", is_core=False, applies_at="TakeoffPackage",
        source_cite="SAMPLE",
    )  # fmt: skip
    with pytest.raises(EasyCategoryDeleteRefused):  # records are never deleted
        added.delete()


@pytest.mark.django_db
def test_at_t6_easy_to_miss_gate(team: Team, legend_stand_in: None) -> None:  # noqa: F811
    bid, run, hidden = _bid(team)
    _answer_rest(bid, team, run, skip="EM-08")
    report = qa.run(bid)
    easy = _row(report, qa.EASY)
    assert easy.result is qa.Result.FAIL
    assert easy.details == ("Easy-to-miss checklist incomplete: MECH, Testing",)
    assert report.label is TakeoffStatus.DRAFT
    assert any("Easy-to-miss checklist incomplete: MECH, Testing" in b for b in report.blockers)
    assert qa.label(bid)[0] == "DRAFT, NOT READY FOR QUOTING"

    refused = {
        "TakenOff": ({"item_ids": []}, "at least one Item ID"),
        "NotShown": ({"sheets_reviewed": " "}, "list the sheets reviewed"),
        "OutOfScope": ({}, "give a reason"),
        "NotApplicable": ({"reason": ""}, "give a reason"),
        "RFIRaised": ({"rfi_id": "RFI-SAMPLE-NONE"}, "not an RFI of this bid"),
        "ReReview": ({}, "the answer must be one of"),
    }
    for value, (kw, message) in refused.items():
        with pytest.raises(checklist.ChecklistRefused, match=message):
            checklist.answer(bid, "MECH", "EM-08", value, by=team.estimator, **kw)  # type: ignore[arg-type]
    with pytest.raises(checklist.ChecklistRefused, match="not a takeoff line"):
        checklist.answer(bid, "MECH", "EM-08", "TakenOff", by=team.estimator,
                         item_ids=["SAMPLE-NOT-AN-ID"])  # fmt: skip
    with pytest.raises(checklist.ChecklistRefused, match="not a package"):
        checklist.answer(bid, "ELEC", "EM-08", "NotApplicable", by=team.estimator, reason="x")
    with pytest.raises(checklist.ChecklistRefused, match="not a takeoff checklist category"):
        checklist.answer(bid, "MECH", "EM-10", "NotApplicable", by=team.estimator, reason="x")
    assert not EasyAnswer.objects.filter(bid=bid, category_id="EM-08").exists()  # still Unknown

    checklist.answer(bid, "MECH", "EM-08", "TakenOff", by=team.estimator,
                     item_ids=[run.item_id, hidden.item_id])  # fmt: skip
    report = qa.run(bid)
    assert _row(report, qa.EASY).result is qa.Result.PASS
    assert report.label is TakeoffStatus.READY
    saved = EasyAnswer.objects.get(bid=bid, package="MECH", category_id="EM-08")
    assert saved.checked_by == team.estimator and saved.checked_at is not None
    assert sorted(saved.items.values_list("item_id", flat=True)) == sorted(
        [run.item_id, hidden.item_id]
    )


@pytest.mark.django_db
def test_answer_rules_hold_in_the_database(team: Team) -> None:  # noqa: F811
    """8.4a.4 CHECKs: Out of scope / Not applicable need a reason, Not shown the sheets."""
    bid, _run, _hidden = _bid(team)
    for value in ("OutOfScope", "NotApplicable", "NotShown", "RFIRaised", "Blank"):
        with pytest.raises(IntegrityError), transaction.atomic():
            EasyAnswer.objects.create(bid=bid, package="MECH", category_id="EM-01",
                                      answer=value, created_by=team.estimator)  # fmt: skip


@pytest.mark.django_db
def test_at_t7_keynote_disposition(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    bid = sheet.bid
    keynote = legends.add_row(sheet, kind="Keynote", tag="7", by=team.manager,
                              description="SAMPLE provide test connection at each riser",
                              source="TKO-02 accepted (SAMPLE review row 1)")  # fmt: skip
    symbol = legends.add_row(sheet, kind="Legend", tag="V1", description="SAMPLE ball valve",
                             source="SAMPLE typed", by=team.manager)  # fmt: skip
    row = _row(qa.run(bid), qa.LEGEND)
    assert row.result is qa.Result.FAIL
    assert row.details == (f"Keynote 7 on {sheet}: no disposition",
                           f"Legend V1 on {sheet}: no disposition")  # fmt: skip

    _save(sheet, team, "Count", {"marks": _pts((10, 10))}, tag="V1", description="SAMPLE V1")
    assert _row(qa.run(bid), qa.LEGEND).details == (f"Keynote 7 on {sheet}: no disposition",)

    with pytest.raises(checklist.ChecklistRefused, match="link an RFI or write the assumption"):
        checklist.dispose(keynote, "ScopeChange", by=team.estimator)
    with pytest.raises(checklist.ChecklistRefused, match="give a reason"):
        checklist.dispose(keynote, "NoQuantity", by=team.estimator)
    text = "SAMPLE one test connection per riser, 4 risers"
    found = checklist.dispose(keynote, "ScopeChange", by=team.estimator, assumption=text)
    assert found.assumption is not None
    written = TakeoffAssumption.objects.get(pk=found.assumption.pk)
    assert written.text == text
    assert written.source == "Legend row: TKO-02 accepted (SAMPLE review row 1)"
    assert _row(qa.run(bid), qa.LEGEND).result is qa.Result.PASS

    rfi = _rfi(bid, team, "RFI-SAMPLE-64K")
    again = checklist.dispose(keynote, "ScopeChange", by=team.estimator, rfi_id=rfi.rfi_id)
    assert (again.rfi_id, again.assumption) == (rfi.rfi_id, None)
    assert LegendRow.objects.get(pk=symbol.pk).tag == "V1"  # legend rows are never changed


@pytest.mark.django_db
def test_at_t8_revision_reset(team: Team, legend_stand_in: None) -> None:  # noqa: F811
    bid, run, _hidden = _bid(team)
    _answer_rest(bid, team, run)
    assert qa.run(bid).label is TakeoffStatus.READY
    assert run.sheet is not None

    mark_revision(run.sheet, _sheet(team), "SAMPLE-R2", by=team.manager)
    answers = EasyAnswer.objects.filter(bid=bid, package="MECH")
    assert set(answers.values_list("answer", flat=True)) == {"ReReview"}
    report = qa.run(bid)
    easy = _row(report, qa.EASY)
    assert easy.result is qa.Result.FAIL and len(easy.details) == len(CODES)
    assert easy.details[0] == "Easy-to-miss checklist incomplete: MECH, Blocking (Re-review)"
    assert report.label is TakeoffStatus.DRAFT
    assert qa.label(bid)[0] == "DRAFT, NOT READY FOR QUOTING"

    checklist.answer(bid, "MECH", "EM-01", "TakenOff", by=team.estimator, item_ids=[run.item_id])
    still = _row(qa.run(bid), qa.EASY).details
    assert len(still) == len(CODES) - 1 and all("(Re-review)" in d for d in still)
