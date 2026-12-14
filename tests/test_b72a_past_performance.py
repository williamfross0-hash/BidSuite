"""Block B72a: past performance and proposal review stages (design 7.14; AT-NP1).

SAMPLE data only. Reuses B61a's qualifications-only walk (steps 0–3, the qualifications
review standing in for step 7) to reach step 8.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from test_b18a_steps import Team, _ok
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b20a_estimate import _calc, _item
from test_b61a_qualifications import REQ, _claim, _prequal, _through_step3

from app.estimating import grids, pastperformance, qualifications, reviewstages, steps
from app.estimating.acceptance import Outcome
from app.estimating.estimate import save_line
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, PackageItem, PastPerformance, ProposalReview, Rfi
from app.estimating.pastperformance import RecordRefused
from app.estimating.reviewstages import StageRefused
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _at_step8(team: Team, no: str) -> Bid:
    """B61a's walk up to step 8 started (preparer = team.estimator, who started the bid)."""
    bid = _prequal(team, no)
    evidence = _file(bid, "SAMPLE-qualification-evidence.pdf", team.estimator)
    _through_step3(team, bid)
    _item(bid, team, "MP-EST-0001")
    save_line(bid, "MP-EST-0001", _calc(qty=Tracked.unknown("SAMPLE: later phase")),
              by=team.estimator)  # fmt: skip
    qualifications.add_factor(bid, "F-1", "SAMPLE Factor 1: relevant experience",
                              by=team.estimator, source_req_id=REQ)  # fmt: skip
    _claim(bid, team, "C-1", evidence)
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    qualifications.qualifications_review(bid, _ok(team.reviewer, "Second Reviewer"))
    steps.start_step(bid.bid_id, 8, by=str(team.estimator.pk))
    return bid


def _accept8(team: Team, bid: Bid) -> tuple[Outcome, tuple[str, ...]]:
    result = steps.try_accept(bid.bid_id, 8, _ok(team.coordinator, "Bid Coordinator"))
    return result.outcome, tuple(result.reasons)


def _record(team: Team) -> PastPerformance:
    return pastperformance.record(
        team.manager, customer="SAMPLE Agency", contract_number="SAMPLE-C-0072",
        value=Tracked(Decimal("1250000.00"), Marker.NONE, "SAMPLE award notice"),
        scope="SAMPLE chilled-water plant replacement", poc_name="SAMPLE Contact",
        rating="SAMPLE Very Good", rating_evidence="SAMPLE-CPARS-0072.pdf",
        relevance_tags=["HVAC", "Federal"],
    )  # fmt: skip


def test_at_np1_past_performance_and_review_stages(team: Team) -> None:  # noqa: F811
    # A cited past-performance record appears in T11.
    record = _record(team)
    bid = _at_step8(team, "SAMPLE-B72A-1")
    citation = pastperformance.cite(bid, record.record_id, by=team.estimator)
    t11 = grids.rows(grids.GRIDS["package"], bid, {})
    listed = {r.pkg_item_id: r for r in t11}
    assert citation.pkg_item_id in listed
    row = listed[citation.pkg_item_id]
    assert row.item == "Past performance: SAMPLE Agency, contract SAMPLE-C-0072"
    assert row.volume == "Past performance"
    assert [c.record for c in pastperformance.cited(bid)] == [record]

    # With none set, step 8 needs no added review.
    assert reviewstages.stages() == []
    assert reviewstages.missing(bid, 8) == []
    assert _accept8(team, bid)[0] is not Outcome.FAILED

    # With a review stage set, step 8 cannot be accepted until a reviewer other than the
    # preparer approves it.
    stage = reviewstages.add_stage(team.admin, "SAMPLE Gold team", 8)
    bid2 = _at_step8(team, "SAMPLE-B72A-2")
    outcome, reasons = _accept8(team, bid2)
    assert outcome is Outcome.FAILED
    assert "Review stage: SAMPLE Gold team not approved" in reasons
    with pytest.raises(GridInputError, match="preparer"):
        reviewstages.approve(bid2, stage.stage_id, by=team.estimator)
    assert bid2.created_by_id == team.estimator.pk
    review = reviewstages.approve(bid2, stage.stage_id, by=team.reviewer)
    assert review.reviewer == team.reviewer
    steps.start_step(bid2.bid_id, 8, by=str(team.estimator.pk))  # FAILED → in progress
    assert _accept8(team, bid2)[0] is not Outcome.FAILED


def test_b72a_stage_before_step7_and_findings(team: Team) -> None:  # noqa: F811
    stage = reviewstages.add_stage(team.admin, "SAMPLE Red team", 7)
    bid = _prequal(team, "SAMPLE-B72A-3")
    assert reviewstages.missing(bid, 7) == ["SAMPLE Red team not approved"]
    assert reviewstages.missing(bid, 8) == []
    with pytest.raises(GridInputError, match="T8 or T9"):
        reviewstages.approve(bid, stage.stage_id, by=team.reviewer, findings="SAMPLE gap")
    with pytest.raises(GridInputError, match="not on this bid"):
        reviewstages.approve(bid, stage.stage_id, by=team.reviewer, findings="SAMPLE gap",
                             rfi_ids=["RFI-999"])  # fmt: skip
    finding = {"rfi_id": "RFI-001", "origin": "Estimating", "question": "SAMPLE finding"}
    grids.save_row(grids.GRIDS["rfi"], bid, team.estimator, finding)
    assert Rfi.objects.filter(bid=bid, rfi_id="RFI-001").exists()
    review = reviewstages.approve(bid, stage.stage_id, by=team.reviewer,
                                  findings="SAMPLE gap", rfi_ids=["RFI-001"])  # fmt: skip
    assert review.rfi_ids == ["RFI-001"]
    assert reviewstages.missing(bid, 7) == []
    reviewstages.retire_stage(team.admin, stage.stage_id)
    assert reviewstages.stages() == []
    assert ProposalReview.objects.filter(stage=stage).count() == 1  # kept


def test_b72a_refusals(team: Team) -> None:  # noqa: F811
    with pytest.raises(StageRefused, match="Administrator"):
        reviewstages.add_stage(team.manager, "SAMPLE stage", 8)
    with pytest.raises(StageRefused, match="step 7 or step 8"):
        reviewstages.add_stage(team.admin, "SAMPLE stage", 6)
    with pytest.raises(RecordRefused, match="Bid Manager or an Administrator"):
        pastperformance.record(team.estimator, customer="SAMPLE", contract_number="SAMPLE-1")
    with pytest.raises(RecordRefused, match="evidence"):
        pastperformance.record(team.manager, customer="SAMPLE", contract_number="SAMPLE-1",
                               rating="SAMPLE Exceptional")  # fmt: skip
    first = pastperformance.record(team.manager, customer="SAMPLE", contract_number="SAMPLE-1")
    assert getattr(first, "value").marker is Marker.UNKNOWN  # noqa: B009 (never zero)
    second = pastperformance.record(team.admin, customer="SAMPLE", contract_number="SAMPLE-1",
                                    scope="SAMPLE corrected", replaces=first.record_id)  # fmt: skip
    assert pastperformance.records() == [second]
    bid = _prequal(team, "SAMPLE-B72A-4")
    with pytest.raises(GridInputError, match="current"):
        pastperformance.cite(bid, first.record_id, by=team.estimator)
    pastperformance.cite(bid, second.record_id, by=team.estimator)
    with pytest.raises(GridInputError, match="already cited"):
        pastperformance.cite(bid, second.record_id, by=team.estimator)
    assert PackageItem.objects.filter(bid=bid, pkg_item_id="PP-001").exists()
