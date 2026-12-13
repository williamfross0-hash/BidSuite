"""B61a: qualifications-only bid versions and gate G-3 (design 7.3a, 4D.5 G-3). SAMPLE
data only: invented factors, claims, files and people.

Done when (B61 "AT-Q1 to AT-Q6 and AT-C3 pass"; B61b builds AT-Q5 and AT-Q6):
test_at_q1_qualifications_only_ready, test_at_q2_no_price_item,
test_at_q3_unsupported_claim_holds, test_at_q4_phase_not_confirmed,
test_at_c3_qualifications_only_phase.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import cast

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team, _accept, _bid, _ok
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b20a_estimate import _calc, _item

from app.core.models import BidFile
from app.estimating import evaluation, grids, qualifications, release, releaseterms, steps
from app.estimating.acceptance import Outcome
from app.estimating.bids import set_routing_fact
from app.estimating.contracts import ProcurementPhase
from app.estimating.estimate import save_line
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, EstimateLine, PackageItem
from app.estimating.qualifications import QualificationRefused
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
REQ = "R-PH1"
TERMS: dict[str, object] = {
    "security_required": "No",
    "bid_validity_days": Tracked(Decimal(60), Marker.NONE, source_ref="SAMPLE section L.7"),
    "delivery_method": "SAMPLE portal",
    "delivery_address": "https://portal.sample.invalid/SAMPLE",
    "deadline": datetime(2027, 4, 1, 18, 0, tzinfo=UTC),
    "deadline_tz": "America/New_York",
}
PASSED_CHECKS = ("01", "02", "03", "04", "10", "11", "12", "13", "14")
LEAD_NA = ("07", "08", "09", "15", "16", "17", "18", "19", "20", "21")


def _prequal(team: Team, bid_no: str) -> Bid:
    """A SAMPLE Prequalification bid with a reviewed T1 row naming what the phase asks."""
    bid = _bid(team, bid_no, procurement_phase=ProcurementPhase.PREQUALIFICATION)
    data = {
        "req_id": REQ,
        "obligation": "SAMPLE: Phase requests qualifications only, no price (section L.2)",
        "applicability": "Applicable",
        "reviewer": str(team.lead.pk),
        "review_date": "2026-11-20",
    }
    grids.save_row(grids.GRIDS["compliance"], bid, team.estimator, data)
    return bid


def _claim(bid: Bid, team: Team, claim_id: str, evidence: BidFile | None) -> None:
    qualifications.add_claim(
        bid, claim_id, "F-1", f"SAMPLE past performance {claim_id}", "PastPerformance",
        by=team.estimator, project_ref="SAMPLE-PRJ-1",
    )  # fmt: skip
    if evidence is not None:
        qualifications.attach_evidence(bid, claim_id, str(evidence.file_id), by=team.estimator)


def _through_step3(team: Team, bid: Bid) -> None:
    for number in (0, 1):
        assert _accept(team, bid, number).ok
    qualifications.confirm_price_required(bid, required=False, req_id=REQ, by=team.coordinator)
    for number in (2, 3):
        assert _accept(team, bid, number).ok


def no_set_aside(bid: Bid, team: Team) -> None:
    """B70a: no set-aside and no subcontracting plan (gate G-17, T12 checks 19 and 20)."""
    for name, value in (("set_aside_type", "None"), ("subcontracting_plan_required", "No")):
        set_routing_fact(bid, name, value, by=str(team.lead.pk), source_ref="SAMPLE routing")


def _ready_bid(team: Team, bid_no: str) -> tuple[Bid, BidFile]:
    """AT-Q1's walk: steps 0–3, the qualifications review, step 8 and T12 (5 and 6 N/A)."""
    bid = _prequal(team, bid_no)
    no_set_aside(bid, team)
    evidence = _file(bid, "SAMPLE-qualification-evidence.pdf", team.estimator)
    _through_step3(team, bid)
    _item(bid, team, "MP-EST-0001")  # a draft estimate line with an Unknown quantity
    save_line(bid, "MP-EST-0001", _calc(qty=Tracked.unknown("SAMPLE: later phase")),
              by=team.estimator)  # fmt: skip
    qualifications.add_factor(bid, "F-1", "SAMPLE Factor 1: relevant experience",
                              by=team.estimator, source_req_id=REQ)  # fmt: skip
    _claim(bid, team, "C-1", evidence)
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    qualifications.qualifications_review(bid, _ok(team.reviewer, "Second Reviewer"))
    steps.start_step(bid.bid_id, 8, by=str(team.estimator.pk))
    assert steps.try_accept(bid.bid_id, 8, _ok(team.coordinator, "Bid Coordinator")).ok
    releaseterms.record_terms(bid, by=team.estimator, **TERMS)
    for check_id in PASSED_CHECKS:
        release.record_check(bid, check_id, result="Pass", by=team.estimator, evidence=evidence)
    release.record_check(bid, "06", result="N/A", by=team.estimator,
                         na_reason="SAMPLE: this phase requires no bid security")  # fmt: skip
    for check_id in LEAD_NA:
        release.record_check(bid, check_id, result="N/A", by=team.lead,
                             na_reason="SAMPLE: not evaluated in this phase")  # fmt: skip
    return bid, evidence


def _price_item(bid: Bid, team: Team, pkg_item_id: str) -> PackageItem:
    row = PackageItem(bid=bid, version=bid.versions.get(seq=1), pkg_item_id=pkg_item_id,
                      item="SAMPLE price schedule", is_price_item=True,
                      created_by=team.estimator)  # fmt: skip
    for name in ("page_limit", "copies"):
        setattr(row, f"{name}_m", Marker.UNKNOWN.value)
    row.save()
    return row


def test_at_q1_qualifications_only_ready(team: Team) -> None:
    """AT-Q1: a Prequalification version with steps 0–3, 8, the qualifications review and
    T12 (5 and 6 N/A) complete reaches READY while its estimate lines are Unknown."""
    bid, _ = _ready_bid(team, "SAMPLE-B61A-Q1")
    found = evaluation.evaluate(bid)
    assert found.hold_reasons == ()
    assert found.status == BidStatus.READY.value
    qty = cast(Tracked, EstimateLine.objects.get(bid=bid).qty)
    assert qty.marker is Marker.UNKNOWN
    states = steps.states(bid)
    assert all(states[n] == "accepted" for n in (0, 1, 2, 3, 7, 8))
    assert all(states[n] == "not_started" for n in (4, 5, 6, 9))
    t12 = {r.check_id: (r.result, r.na_reason) for r in release.rows(bid)}
    assert t12["05"] == ("N/A", release.NO_PRICE_REASON)  # seeded, never recorded
    assert t12["06"][0] == "N/A"
    gate = {g.check_id: g for g in found.gates}
    assert gate["G-3"].outcome == Outcome.PASSED.value
    assert gate["G-4"].outcome == Outcome.PASSED.value  # draft pricing does not hold READY
    with pytest.raises(GridInputError, match="check 5 is N/A"):
        release.record_check(bid, "05", result="", by=team.estimator)


def test_at_q2_no_price_item(team: Team) -> None:
    """AT-Q2: adding a price item to a version with price_required = false is rejected,
    by the database trigger and by the T11 grid; a priced version accepts one."""
    bid = _prequal(team, "SAMPLE-B61A-Q2")
    qualifications.confirm_price_required(bid, required=False, req_id=REQ, by=team.coordinator)
    with pytest.raises(IntegrityError, match="does not require a price"), transaction.atomic():
        _price_item(bid, team, "P-1")
    data = {"pkg_item_id": "P-2", "item": "SAMPLE price schedule", "is_price_item": "Y"}
    with pytest.raises(GridInputError) as refused:
        grids.save_row(grids.GRIDS["package"], bid, team.estimator, data)
    assert "does not require a price" in refused.value.errors["is_price_item"]
    assert not PackageItem.objects.filter(bid=bid, is_price_item=True).exists()

    qualifications.confirm_price_required(bid, required=True, req_id=REQ, by=team.coordinator)
    _price_item(bid, team, "P-3")
    with pytest.raises(QualificationRefused, match="holds a price item"):
        qualifications.confirm_price_required(bid, required=False, req_id=REQ, by=team.coordinator)


def test_at_q3_unsupported_claim_holds(team: Team) -> None:
    """AT-Q3: one qualification claim with no evidence keeps the version on HOLD (T12
    check 14 fails), as in WT-2; the qualifications review is refused meanwhile."""
    bid, evidence = _ready_bid(team, "SAMPLE-B61A-Q3")
    _claim(bid, team, "C-2", None)
    found = evaluation.evaluate(bid)
    assert found.status == BidStatus.HOLD.value
    held = " | ".join(f"{h.text} {h.clears}" for h in found.hold_reasons)
    assert "Release check 14" in held and "claim C-2 has no supporting evidence" in held
    check14 = next(line for line in found.release_checks if line.check_id == "14")
    assert check14.outcome == Outcome.FAILED.value
    with pytest.raises(GridInputError, match="C-2 has no supporting evidence"):
        release.record_check(bid, "14", result="Pass", by=team.estimator, evidence=evidence)

    bid2 = _prequal(team, "SAMPLE-B61A-Q3B")
    qualifications.add_factor(bid2, "F-1", "SAMPLE Factor 1", by=team.estimator)
    _claim(bid2, team, "C-1", None)
    steps.start_step(bid2.bid_id, 7, by=str(team.estimator.pk))
    with pytest.raises(QualificationRefused, match="C-1 has no supporting evidence"):
        qualifications.qualifications_review(bid2, _ok(team.reviewer, "Second Reviewer"))
    other = _file(bid2, "SAMPLE-evidence-2.pdf", team.estimator)
    qualifications.attach_evidence(bid2, "C-1", str(other.file_id), by=team.reviewer)
    with pytest.raises(QualificationRefused, match="cannot be the preparer"):
        qualifications.qualifications_review(bid2, _ok(team.reviewer, "Second Reviewer"))


def test_at_q4_phase_not_confirmed(team: Team) -> None:
    """AT-Q4: with price_required not confirmed by a T1 row, step 2 cannot be accepted;
    only the Bid Coordinator confirms, citing a T1 row of the bid."""
    bid = _prequal(team, "SAMPLE-B61A-Q4")
    for number in (0, 1):
        assert _accept(team, bid, number).ok
    result = _accept(team, bid, 2)
    assert result.outcome is Outcome.FAILED
    assert any(qualifications.NOT_CONFIRMED in reason for reason in result.reasons)
    assert steps.states(bid)[2] == "failed"

    with pytest.raises(QualificationRefused, match="Bid Coordinator"):
        qualifications.confirm_price_required(bid, required=False, req_id=REQ, by=team.lead)
    with pytest.raises(QualificationRefused, match="no T1 row"):
        qualifications.confirm_price_required(
            bid, required=False, req_id="R-NONE", by=team.coordinator
        )
    version = qualifications.confirm_price_required(
        bid, required=False, req_id=REQ, by=team.coordinator
    )
    assert (version.price_required, version.price_required_confirmed_req_id) == (False, REQ)
    assert _accept(team, bid, 2).ok


def test_at_c3_qualifications_only_phase(team: Team) -> None:
    """AT-C3 (4D.5 G-3): a qualifications-only version reaches READY with no price, and
    adding a price item fails. A priced bid's step 2 and steps 5–7 are unchanged."""
    bid, _ = _ready_bid(team, "SAMPLE-B61A-C3")
    assert evaluation.evaluate(bid).status == BidStatus.READY.value
    assert not PackageItem.objects.filter(bid=bid, is_price_item=True).exists()
    assert release.latest_version(bid).price_required is False  # type: ignore[union-attr]
    with pytest.raises(IntegrityError, match="does not require a price"), transaction.atomic():
        _price_item(bid, team, "P-1")

    priced = _bid(team, "SAMPLE-B61A-C3P")  # SealedBid: G-3 passes, steps 5–7 required
    assert evaluation.qualifications_only(priced) is False
    found = evaluation.evaluate(priced)
    assert {g.check_id: g.outcome for g in found.gates}["G-3"] == Outcome.PASSED.value
    held = " | ".join(h.text for h in found.hold_reasons)
    assert "Step 6" in held and "Step 7" in held
    assert qualifications.step2_guard(priced) == []
    with pytest.raises(QualificationRefused, match="only on a qualifications-only"):
        qualifications.qualifications_review(priced, _ok(team.reviewer, "Second Reviewer"))
