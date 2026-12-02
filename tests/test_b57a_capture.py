"""Block B57a: capture registry, resolution order and gates G-1 and G-2 (design 4D.2,
4D.4 A and G, 4D.5, 4D.6). SAMPLE data only. Done when: AT-C1 and AT-C2 pass."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from test_b17c1_parties import _start
from test_b18a_steps import Team, _accept, _bid, _through
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b55b_plug import _tiers

from app.core.contracts import Designation
from app.estimating import capture, capturegates, evaluation, steps
from app.estimating.contracts import BidRole, TeamAssignment
from app.estimating.models import Bid, BidVersion, CaptureField, ChangeTrigger, VersionReason
from app.estimating.parties import start_parties
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _amount(value: str) -> Tracked:
    return Tracked(Decimal(value), Marker.NONE, source_ref="SAMPLE")


def _gate(bid: Bid, gate_id: str) -> evaluation.CheckLine:
    return next(g for g in evaluation.evaluate(bid).gates if g.check_id == gate_id)


def _bid_without_lead(team: Team, bid_no: str) -> Bid:
    """A SAMPLE bid whose team has nobody holding Contracts Lead."""
    members = (
        TeamAssignment(str(team.reviewer.pk), Designation.SECOND_REVIEWER),
        TeamAssignment(str(team.pricing.pk), Designation.PRICING_APPROVER),
        TeamAssignment(str(team.official.pk), Designation.AUTHORIZED_OFFICIAL),
        TeamAssignment(str(team.manager.pk)),
        TeamAssignment(str(team.compliance.pk)),
        TeamAssignment(str(team.coordinator.pk)),
    )
    start = replace(_start(team, BidRole.PRIME, bid_no), team=members)
    return Bid.objects.get(bid_id=start_parties(start, by=str(team.estimator.pk)))


def test_at_c1_thresholds_absent(team: Team) -> None:
    """4D.5 G-1: with no thresholds, a cost change gives "materiality Unknown" and the bid
    stays HOLD; with the bid's own tiers the material test names the tier."""
    bid = _bid(team, "SAMPLE-B57A-C1")
    steps.record_change(
        bid.bid_id, ChangeTrigger.PRICE_CHANGE, by=str(team.estimator.pk),
        detail="SAMPLE cost change of 5000",
    )  # fmt: skip
    found = capturegates.material(bid, _amount("5000"))
    assert not found.known
    assert "materiality Unknown" in found.reason
    line = _gate(bid, "G-1")
    assert line.outcome == "Failed"
    assert any("materiality Unknown" in r for r in line.reasons)
    result = evaluation.evaluate(bid)
    assert result.status == BidStatus.HOLD.value
    assert any(h.text.startswith("G-1") and "materiality Unknown" in h.clears
               for h in result.hold_reasons)  # fmt: skip

    _tiers(team)  # company tiers approved after the first bid started: it keeps none
    assert _gate(bid, "G-1").outcome == "Failed"
    tiered = _bid(team, "SAMPLE-B57A-C1T")
    assert _gate(tiered, "G-1").outcome == "Passed"
    low, high = (
        capturegates.material(tiered, _amount("5000")),
        capturegates.material(tiered, _amount("20000")),
    )
    assert (low.tier_no, low.approver) == (1, "Pricing Approver")
    assert (high.tier_no, high.approver) == (2, "Authorized Official")
    unknown = capturegates.material(tiered, Tracked.unknown("SAMPLE not priced"))
    assert not unknown.known and "amount is Unknown" in unknown.reason


def test_at_c2_role_not_assigned(team: Team) -> None:
    """4D.5 G-2: step 3 cannot be accepted with no Contracts Lead assigned to the bid."""
    bid = _bid_without_lead(team, "SAMPLE-B57A-C2")
    line = _gate(bid, "G-2")
    assert line.outcome == "Failed"
    assert any("step 3" in r and "Contracts Lead" in r for r in line.reasons)
    assert evaluation.evaluate(bid).status == BidStatus.HOLD.value
    _through(team, bid, 2)
    with pytest.raises(steps.StepRefused, match="G-2 Role not assigned: no Contracts Lead"):
        _accept(team, bid, 3)  # team.lead holds Contracts Lead, but not on this bid
    assert not capturegates.unassigned_steps(_bid(team, "SAMPLE-B57A-C2F"))


def test_b57a_registry_seeds_the_4d4_a_and_g_fields() -> None:
    rows = {f.field_key: f for f in CaptureField.objects.all()}
    for key in ("procurement_phase", "price_required_this_phase", "funding_source", "bid_type",
                "host_country", "host_country_verifier", "evaluated_price_rule",
                "responsiveness_criteria", "material_threshold_override",
                "bid_team_designations", "naics_code", "size_standard", "set_aside_type",
                "subcontracting_plan_required", "redaction_authorization", "customer_spec",
                "cleanliness_requirement", "test_pressure", "test_medium"):  # fmt: skip
        assert key in rows, key
        assert rows[key].source_cite
    host = rows["host_country"]
    assert (host.needed_by_step, host.gate, host.storage) == (
        3,
        "Blocks",
        "bid_capture_value.value_json",
    )
    assert (rows["bid_type"].owner_designation, rows["bid_type"].ai_task_id) == (
        "Contracts Lead",
        "EST-04",
    )
    assert rows["material_threshold_override"].gate == "None"
    assert rows["evaluated_price_rule"].owner_designation == ""  # not stated: Unknown


def test_b57a_resolution_order_and_copied_from_bid(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B57A-RES")
    by = str(team.estimator.pk)
    window = capture.resolve(bid, "company_late_change_window")
    assert (window.level, window.provenance) == ("Company default", "CompanyDefault")
    with pytest.raises(capture.CaptureRefused, match="needs a reason"):
        capture.record(bid, "company_late_change_window", "48", by=by)
    capture.record(bid, "company_late_change_window", "48", by=by,
                   override_reason="SAMPLE buyer asked for 48 hours")  # fmt: skip
    mine = capture.resolve(bid, "company_late_change_window")
    assert (mine.value, mine.level, mine.provenance) == ("48", "Bid version", "UserEntered")
    first = capture.latest_version(bid)
    BidVersion.objects.create(
        bid=bid, seq=2, parent_version=first, reason=VersionReason.BAFO.value,
        created_by=team.estimator,
    )  # fmt: skip
    assert capture.resolve(bid, "company_late_change_window").level == "Bid"

    assert capture.resolve(bid, "host_country").marker is Marker.UNKNOWN
    with pytest.raises(capture.CaptureRefused, match="blank"):
        capture.record(bid, "host_country", "  ", by=by)
    with pytest.raises(capture.CaptureRefused, match="bid team"):
        capture.record(bid, "host_country", "SAMPLE land", by=str(team.outsider.pk))
    capture.record(bid, "host_country", "SAMPLE land", by=by, provenance="CopiedFromBid",
                   source_ref="SAMPLE past bid")  # fmt: skip
    copied = capture.resolve(bid, "host_country")
    assert (copied.marker, copied.known) == (Marker.NOT_VERIFIED, False)
    capture.confirm(bid, "host_country", by=str(team.lead.pk))
    confirmed = capture.resolve(bid, "host_country")
    assert (confirmed.known, confirmed.provenance) == (True, "CopiedFromBid")
    with pytest.raises(capture.CaptureRefused, match="waits for confirmation"):
        capture.confirm(bid, "host_country", by=by)

    phase = capture.resolve(bid, "procurement_phase")
    assert (phase.value, phase.level) == (bid.procurement_phase, "Bid record")
    with pytest.raises(capture.CaptureRefused, match="regulatory_check"):
        capture.resolve(bid, "size_standard")
    with pytest.raises(capture.CaptureRefused, match="not in the capture registry"):
        capture.resolve(bid, "SAMPLE-no-such-field")


def test_b57a_gates_use_a_fixed_number_of_queries(team: Team) -> None:
    small, full = _bid_without_lead(team, "SAMPLE-B57A-Q1"), _bid(team, "SAMPLE-B57A-Q2")
    counts = []
    for bid in (small, full):
        with CaptureQueriesContext(connection) as ctx:
            capturegates.g1(bid)
            capturegates.g2(bid)
        counts.append(len(ctx.captured_queries))
    assert counts[0] == counts[1]
