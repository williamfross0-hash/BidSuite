"""B25a: the T12 release checklist and the bid status transitions (design 7.4c T12, 5.3).
SAMPLE data only.

Done when: test_b25a_submitted_needs_receipt_file (SUBMITTED needs a receipt file of the
bid, 5.3), with the T12 seed, rules, HOLD reasons, grid and status page tests.
"""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b19a_grids import _csv, _file
from test_b21a_markups import team as team  # noqa: PLC0414

from app.core.models import DownloadLog
from app.estimating import evaluation, release, transitions
from app.estimating.contracts import FundingSource, RoutingAnswers
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, ReleaseCheck
from app.rules.status import BidStatus, TransitionRefused

pytestmark = pytest.mark.django_db
type Commit = Callable[..., AbstractContextManager[Any]]

T12_HEADERS = ["Check ID", "Check", "Evidence Required", "Result (Pass/Fail/N/A)",
               "Evidence Reference", "Checked By", "Date", "Reopened By (Change ID)"]  # fmt: skip


@pytest.fixture
def ready(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A stand-in for a bid worked out READY (every step, gate and release check passed);
    those parts are tested in B18a, B18b and below."""
    monkeypatch.setattr(transitions, "compute_status", lambda bid: BidStatus.READY)
    yield


def _row(bid: Bid, check_id: str) -> ReleaseCheck:
    return ReleaseCheck.objects.get(bid=bid, check_id=check_id)


def _federal(team: Team, bid_no: str) -> Bid:
    routing = RoutingAnswers(FundingSource.DIRECT_FEDERAL, defense_buyer=False, dfars_clauses=False)
    return _bid(team, bid_no, routing=routing)


def test_b25a_submitted_needs_receipt_file(team: Team, ready: None) -> None:
    """5.3: SUBMITTED only with a receipt-evidence attachment; AT-X2 for the bid."""
    bid = _bid(team, "SAMPLE-B25A-1")
    other = _bid(team, "SAMPLE-B25A-2")
    receipt = _file(bid, "SAMPLE-receipt.pdf", team.estimator)
    elsewhere = _file(other, "SAMPLE-other-receipt.pdf", team.estimator)

    for file_id in ("", "x", str(elsewhere.file_id)):  # none, not an ID, another bid's file
        with pytest.raises(TransitionRefused, match="needs an uploaded receipt evidence file"):
            transitions.submit(bid, file_id, by=team.official)
    with pytest.raises(TransitionRefused, match="Authorized Official submits"):
        transitions.submit(bid, str(receipt.file_id), by=team.estimator)
    bid.refresh_from_db()
    assert bid.status == BidStatus.HOLD

    version = transitions.submit(bid, str(receipt.file_id), by=team.official)
    bid.refresh_from_db()
    version.refresh_from_db()
    assert bid.status == version.status == BidStatus.SUBMITTED
    assert version.receipt_attachment_id == str(receipt.file_id)
    with pytest.raises(TransitionRefused, match="not a Bid transition"):  # never again
        transitions.submit(bid, str(receipt.file_id), by=team.official)


def test_b25a_a_held_bid_is_not_submitted(team: Team) -> None:
    """Without the stand-in the bid is worked out HOLD (steps, T12), so even a receipt
    does not submit it."""
    bid = _bid(team, "SAMPLE-B25A-3")
    receipt = _file(bid, "SAMPLE-receipt.pdf", team.estimator)
    assert evaluation.compute_status(bid) is BidStatus.HOLD
    with pytest.raises(TransitionRefused, match="HOLD → SUBMITTED is not a Bid transition"):
        transitions.submit(bid, str(receipt.file_id), by=team.official)


def test_b25a_award_result_needs_notice_file(team: Team, ready: None) -> None:
    """5.3: AWARDED / NOT AWARDED only with an attached notice or tabulation."""
    bid = _bid(team, "SAMPLE-B25A-4")
    receipt = _file(bid, "SAMPLE-receipt.pdf", team.estimator)
    with pytest.raises(TransitionRefused, match="not a Bid transition"):  # not submitted yet
        transitions.record_outcome(bid, awarded=True, notice_file_id=str(receipt.file_id),
                                   by=team.manager)  # fmt: skip
    transitions.submit(bid, str(receipt.file_id), by=team.official)
    with pytest.raises(TransitionRefused, match="notice or tabulation"):
        transitions.record_outcome(bid, awarded=False, notice_file_id="", by=team.manager)
    notice = _file(bid, "SAMPLE-tabulation.pdf", team.estimator)
    version = transitions.record_outcome(
        bid, awarded=False, notice_file_id=str(notice.file_id), by=team.manager
    )
    bid.refresh_from_db()
    assert bid.status == version.status == BidStatus.NOT_AWARDED
    assert version.outcome_attachment_id == str(notice.file_id)


def test_b25a_release_checklist_seed_rules_and_holds(team: Team) -> None:
    """7.4c: 21 seeded checks; checks 7 to 9 N/A on a non-federal bid until the Contracts
    Lead confirms; Pass needs evidence; N/A needs a reason; every check not passed holds."""
    bid = _bid(team, "SAMPLE-B25A-5")  # private funding: Commercial
    rows = release.rows(bid)
    assert [r.check_id for r in rows] == list(release.CHECK_IDS)
    assert [r.check_text for r in rows] == list(release.CHECKS) and len(rows) == 21
    assert {r.check_id for r in rows if r.result == "N/A"} == {"07", "08", "09"}
    assert all(r.na_reason and r.checked_by is None for r in rows if r.result == "N/A")

    holds = [h.text for h in evaluation.evaluate(bid).hold_reasons]
    assert not any("not built yet" in h for h in holds if h.startswith("Release checklist"))
    assert sum(h.startswith("Release check ") for h in holds) == 21  # seeded N/A not confirmed

    with pytest.raises(GridInputError) as refused:
        release.record_check(bid, "01", result="Pass", by=team.estimator)
    assert "evidence" in refused.value.errors
    with pytest.raises(GridInputError) as refused:
        release.record_check(bid, "02", result="N/A", by=team.estimator)
    assert "na_reason" in refused.value.errors
    with pytest.raises(GridInputError, match="Contracts Lead"):
        release.record_check(bid, "07", result="N/A", na_reason="SAMPLE", by=team.estimator)

    proof = _file(bid, "SAMPLE-proof.pdf", team.estimator)
    row = release.record_check(bid, "01", result="Pass", evidence=proof, by=team.estimator)
    assert row.checked_by == team.estimator and row.check_date is not None
    release.record_check(bid, "07", result="N/A", na_reason=_row(bid, "07").na_reason,
                         by=team.lead)  # fmt: skip
    lines = {c.check_id: c for c in evaluation.evaluate(bid).release_checks}
    assert lines["01"].outcome == lines["07"].outcome == "Passed"
    assert lines["08"].outcome == "Not verified" and lines["02"].outcome == "Not verified"
    release.record_check(bid, "02", result="Fail", by=team.estimator)
    assert {c.check_id: c for c in evaluation.evaluate(bid).release_checks}["02"].outcome == (
        "Failed"
    )


def test_b25a_federal_bid_checks_7_to_9_apply(team: Team) -> None:
    """7.4c: checks 7 to 9 apply to Federal and Defense bids: not seeded N/A, never N/A."""
    bid = _federal(team, "SAMPLE-B25A-6")
    assert bid.bid_type == "Federal"
    assert not [r for r in release.rows(bid) if r.result]
    with pytest.raises(GridInputError, match="apply to Federal and Defense"):
        release.record_check(bid, "09", result="N/A", na_reason="SAMPLE", by=team.lead)


def test_b25a_release_grid_and_status_page(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """The T12 grid: Word headers in order, results recorded through record_check, no new
    rows, export download-logged; the status page refuses with its reasons."""
    bid = _bid(team, "SAMPLE-B25A-7")
    proof = _file(bid, "SAMPLE-proof.pdf", team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert reverse("bid_grid", args=[bid.bid_id, "release"]) in page
    assert reverse("bid_status", args=[bid.bid_id]) in page

    page = client.get(reverse("bid_grid", args=[bid.bid_id, "release"])).content.decode()
    places = [page.find(f">{h}</a>") for h in T12_HEADERS]
    assert -1 not in places and places == sorted(places)
    edit = reverse("bid_grid_row", args=[bid.bid_id, "release", "03"])
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(edit, {"result": "Pass", "evidence": ""}).status_code == 400
        r = client.post(edit, {"result": "Pass", "evidence": str(proof.file_id),
                               "evidence_required": "SAMPLE matrix review"})  # fmt: skip
        assert r.status_code == 302
    row = _row(bid, "03")
    assert row.result == "Pass" and row.checked_by == team.estimator
    assert row.evidence_required == "SAMPLE matrix review"
    new = reverse("bid_grid_new", args=[bid.bid_id, "release"])
    r = client.post(new, {"check_id": "22", "result": "Fail"})
    assert r.status_code == 400 and ReleaseCheck.objects.filter(bid=bid).count() == 21

    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(reverse("bid_grid_export", args=[bid.bid_id, "release"]))
    lines = _csv(r)
    assert lines[0] == T12_HEADERS and len(lines) == 22
    assert DownloadLog.objects.get(file_ref=f"grid:T12:{bid.bid_id}").outcome == "Allowed"

    status = reverse("bid_status", args=[bid.bid_id])
    r = client.post(status, {"action": "submit", "file": str(proof.file_id)})
    assert r.status_code == 400 and "Authorized Official submits" in r.content.decode()
    bid.refresh_from_db()
    assert bid.status == BidStatus.HOLD
