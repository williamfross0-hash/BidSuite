"""Block B73c: the 9.4 FASCSA screen in T12 release check 21 and Purchasing's 9.8 check 15
(AT-P22). AT-C13 (thresholds before production, 4D.3) is B15c1's
tests/test_b15c1_thresholds.py::test_at_c13_thresholds_before_production. SAMPLE data, SAMPLE
order names and SAMPLE intervals only; no real FASCSA order or regulation reading is asserted.
"""

from datetime import date, timedelta

import pytest
from django.utils import timezone
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401
from test_b26a_workbook import _req
from test_b52a_award import PKG, _package
from test_b58a_regulatory import _baseline, _verify
from test_b58b_release_inputs import _defense

from app.estimating import evaluation, fascsa, grids, release
from app.estimating.acceptance import Outcome
from app.estimating.models import FASCSA_FOUND, FASCSA_NONE, Bid, ComplianceReq
from app.purchasing.releasechecks import Result, checklist, fascsa_due, record_fascsa_search

pytestmark = pytest.mark.django_db


def today() -> date:
    """The date now, read per call (a run may cross midnight UTC)."""
    return timezone.localdate()


def _line(bid: Bid) -> tuple[Outcome, tuple[str, ...]]:
    result = release.AUTOMATIC[fascsa.CHECK_ID](bid)
    return result.outcome, result.reasons


def _seed_verified(bid: Bid, people: Team, *, applies: str = "Yes", days: str = "90") -> None:
    """The three seeded FASCSA checks, verified against a SAMPLE baseline."""
    _baseline(bid, people)
    for check in fascsa.seed_checks(bid, by=people.lead):
        value = days if check.subject_type == "DayCount" else ""
        _verify(check, people, applies=applies, verified_value=value)


def _representation(bid: Bid, people: Team, *, completed: bool) -> None:
    extra = (
        {"applicability": "Applicable", "reviewer": str(people.lead.pk),
         "review_date": today().isoformat()}
        if completed
        else {}
    )  # fmt: skip
    _req(bid, people, "R-FASCSA", obligation="SAMPLE FASCSA representation (52.204-29)", **extra)


def test_at_p22_fascsa_screen(team: Team) -> None:  # noqa: F811
    """AT-P22: where the provision applies, release check 21 fails without the representation
    and the search record; an open package not re-checked within the interval fails check 15."""
    bid = _defense(team, "SAMPLE-B73C-P22")
    assert release.AUTOMATIC[fascsa.CHECK_ID] == fascsa.check21
    outcome, reasons = _line(bid)
    assert (outcome, reasons) == (Outcome.NOT_VERIFIED, (fascsa.NOT_RECORDED,))

    seeded = fascsa.seed_checks(bid, by=team.lead)
    assert [(c.subject_type, c.citation) for c in seeded] == list(fascsa.SEEDS)
    assert fascsa.seed_checks(bid, by=team.lead) == []  # kept, not added twice
    assert _line(bid)[0] == Outcome.NOT_VERIFIED  # seeded = Not verified

    _baseline(bid, team)
    for check in seeded:
        _verify(check, team, verified_value="90" if check.subject_type == "DayCount" else "")
    outcome, reasons = _line(bid)
    assert outcome == Outcome.FAILED
    assert reasons == (
        "no T1 row for the FASCSA representation (52.204-29)",
        'no SAM.gov search for "FASCSA order" recorded',
    )
    evidence = _file(bid, "SAMPLE-fascsa.pdf", team.estimator)
    with pytest.raises(grids.GridInputError):
        release.record_check(bid, fascsa.CHECK_ID, result="Pass", by=team.estimator,
                             evidence=evidence)  # fmt: skip

    _representation(bid, team, completed=False)
    assert "FASCSA representation not completed (T1 R-FASCSA" in _line(bid)[1][0]
    row = ComplianceReq.objects.get(bid=bid, req_id="R-FASCSA")
    grids.save_row(grids.GRIDS["compliance"], bid, team.estimator,
                   {"obligation": row.obligation, "applicability": "Applicable",
                    "reviewer": str(team.lead.pk),
                    "review_date": today().isoformat()}, row)  # fmt: skip
    assert _line(bid)[1] == ('no SAM.gov search for "FASCSA order" recorded',)

    with pytest.raises(grids.GridInputError) as refused:
        fascsa.record_search(bid, by=team.estimator, searched_on=today(), result=FASCSA_FOUND)
    assert set(refused.value.errors) == {"order_ref"}
    found = fascsa.record_search(bid, by=team.estimator, searched_on=today(),
                                 result=FASCSA_FOUND, order_ref="SAMPLE-ORDER-1")  # fmt: skip
    assert found.search_id == "FS-0001"
    assert _line(bid) == (
        Outcome.FAILED,
        (f"FS-0001 on {today().isoformat()} found FASCSA order SAMPLE-ORDER-1",),
    )
    fascsa.record_search(bid, by=team.estimator, searched_on=today(), result=FASCSA_NONE,
                         evidence_file_id=str(evidence.file_id))  # fmt: skip
    assert _line(bid) == (Outcome.PASSED, ())
    release.record_check(bid, fascsa.CHECK_ID, result="Pass", by=team.estimator,
                         evidence=evidence)  # fmt: skip
    shown = {c.check_id: c for c in evaluation.evaluate(bid).release_checks}[fascsa.CHECK_ID]
    assert shown.outcome == Outcome.PASSED

    # 9.8 check 15: an open package not re-checked within the 90-day interval fails.
    pbid, _item, by = _package(team, "SAMPLE-B73C-P22-PUR")
    _seed_verified(pbid, team)

    def check15() -> tuple[Result, tuple[str, ...]]:
        row = checklist(pbid.bid_id, PKG, today())[14]
        return row.result, row.reasons

    assert check15() == (Result.FAIL, ("no FASCSA search recorded for the package",))
    old = today() - timedelta(days=91)
    record_fascsa_search(pbid.bid_id, PKG, by=by, searched_on=old, result=FASCSA_NONE)
    assert check15() == (
        Result.FAIL,
        (f"FASCSA search {old.isoformat()}, older than the 90-day interval the clause states",),
    )
    assert [p for p, _why in fascsa_due(pbid.bid_id, today())] == [PKG]
    record_fascsa_search(pbid.bid_id, PKG, by=by, searched_on=today() - timedelta(days=5),
                         result=FASCSA_NONE)  # fmt: skip
    assert check15() == (Result.PASS, ())
    assert fascsa_due(pbid.bid_id, today()) == []
    with pytest.raises(Exception, match="not a package of this bid"):
        record_fascsa_search(pbid.bid_id, "PKG-NONE", by=by, searched_on=today(),
                             result=FASCSA_NONE)  # fmt: skip


def test_b73c_fascsa_not_applicable(team: Team) -> None:  # noqa: F811
    """No FASCSA clause applies: check 21 passes and check 15 is Not applicable; a Commercial
    bid with no FASCSA checks passes check 21 (TODO(design)); an unverified interval keeps
    check 15 Not verified."""
    commercial = _bid(team, "SAMPLE-B73C-COM")
    assert commercial.bid_type not in release.FEDERAL_TYPES
    assert _line(commercial) == (Outcome.PASSED, ())

    pbid, _item, _by = _package(team, "SAMPLE-B73C-NA")
    assert checklist(pbid.bid_id, PKG, today())[14].result is Result.NOT_VERIFIED
    _seed_verified(pbid, team, applies="No")
    assert _line(pbid) == (Outcome.PASSED, ())
    row = checklist(pbid.bid_id, PKG, today())[14]
    assert row.result is Result.NOT_APPLICABLE

    other, _item, _by = _package(team, "SAMPLE-B73C-NV")
    _baseline(other, team)
    for check in fascsa.seed_checks(other, by=team.lead):
        if check.subject_type == "Clause":
            _verify(check, team)
    assert fascsa.interval_days(other)[0] is None
    row = checklist(other.bid_id, PKG, today())[14]
    assert row.result is Result.NOT_VERIFIED
    assert row.reasons[0].startswith(f"{fascsa.INTERVAL}: Not verified")
