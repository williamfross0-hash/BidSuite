"""B70a: gate G-17 and T12 checks 19 and 20 (design 4D.4 A, 4D.5 G-17, 7.4c, Appendix A;
AT-SB1 bid side, AT-SB2). SAMPLE data only."""

from __future__ import annotations

import io
from dataclasses import replace
from datetime import timedelta

import pytest
from django.utils import timezone
from openpyxl import load_workbook
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401
from test_b25b_package_withdraw import _save
from test_b53a_release_plan import _pct, _real_started

from app.core import certifications as certs
from app.core import sizestatus as ss
from app.estimating import evaluation, release, reports, setaside
from app.estimating.acceptance import Outcome
from app.estimating.bids import set_routing_fact
from app.estimating.contracts import FundingSource, RoutingAnswers, SetAside, SubcontractingPlan
from app.estimating.grids import GridInputError
from app.estimating.models import Bid
from app.purchasing import subplan
from app.purchasing.models import GoalBasis

pytestmark = pytest.mark.django_db

NAICS = "SAMPLE-70A"
ROUTING = RoutingAnswers(FundingSource.DIRECT_FEDERAL, defense_buyer=False, dfars_clauses=False,
                         naics_code=NAICS, set_aside_type=SetAside.EIGHT_A,
                         subcontracting_plan_required=SubcontractingPlan.NO)  # fmt: skip


def _line(bid: Bid, kind: str, check_id: str) -> evaluation.CheckLine:
    found = evaluation.evaluate(bid)
    lines = found.gates if kind == "gate" else found.release_checks
    return next(c for c in lines if c.check_id == check_id)


def _held(bid: Bid, prefix: str) -> bool:
    return any(h.text.startswith(prefix) for h in evaluation.evaluate(bid).hold_reasons)


def _size(team: Team, status: str = "Small", applies: str = "Yes") -> None:  # noqa: F811
    today = timezone.localdate()
    ss.save_size_status(team.admin, naics_code=NAICS, effective_from=today, status=status,
                        as_of_text=today.isoformat(), size_standard="SAMPLE standard text",
                        citation="SAMPLE citation", reason="SAMPLE representation",
                        applies=applies)  # fmt: skip


def _cert(team: Team, expires: str, certification_id: str | None = None) -> str:  # noqa: F811
    v = certs.save_certification(team.admin, certification_id=certification_id,
                                 effective_from=timezone.localdate(), cert_type="8(a)",
                                 type_name="", certifying_body="SAMPLE certifying body",
                                 number="SAMPLE-8A-1", issued_text="", expires_text=expires,
                                 reason="SAMPLE certificate")  # fmt: skip
    return str(v.certification_id)


def test_at_sb1_set_aside_eligibility(team: Team) -> None:  # noqa: F811
    """AT-SB1: a set-aside bid with the company's size status for its NAICS Unknown, or a
    needed certification expired, cannot reach READY; recording a current status and
    certification clears release check 19."""
    bid = _bid(team, "SAMPLE-B70A-SB1", routing=ROUTING)
    evidence = _file(bid, "SAMPLE eligibility evidence.pdf", team.estimator)
    g17 = _line(bid, "gate", "G-17")
    assert g17.outcome == Outcome.NOT_VERIFIED.value
    assert g17.reasons == (
        f"company size status for NAICS {NAICS} is Unknown: check the SAM.gov size "
        f"representation for NAICS {NAICS}",
        "no 8(a) certification recorded: check the 8(a) certificate",
    )
    assert _held(bid, "G-17 Set-aside and size eligibility")
    with pytest.raises(GridInputError, match="size status"):
        release.record_check(bid, "19", result="Pass", by=team.estimator, evidence=evidence)

    # A current size status, but the 8(a) certificate expired yesterday: still held.
    _size(team)
    yesterday = (timezone.localdate() - timedelta(days=1)).isoformat()
    cert_id = _cert(team, yesterday)
    g17 = _line(bid, "gate", "G-17")
    assert g17.outcome == Outcome.FAILED.value
    assert g17.reasons[0].startswith("8(a) certification expired")
    assert _held(bid, "G-17 ")

    # A current certification clears G-17 and lets check 19 pass.
    _cert(team, (timezone.localdate() + timedelta(days=400)).isoformat(), cert_id)
    assert _line(bid, "gate", "G-17").outcome == Outcome.PASSED.value
    release.record_check(bid, "19", result="Pass", by=team.estimator, evidence=evidence)
    assert _line(bid, "release", "19").outcome == Outcome.PASSED.value
    assert not _held(bid, "G-17 ") and not _held(bid, "Release check 19 ")

    # An N/A on check 19 hides nothing: the certification lapses and check 19 fails again.
    release.record_check(bid, "19", result="N/A", by=team.lead, na_reason="SAMPLE")
    _cert(team, yesterday, cert_id)
    line = _line(bid, "release", "19")
    assert line.outcome == Outcome.FAILED.value
    assert line.reasons[0].startswith("8(a) certification expired")


def test_b70a_size_status_rules(team: Team) -> None:  # noqa: F811
    """G-17: no set-aside passes; Unknown set-aside and an unverified size standard stay
    Not verified; Other than small fails; Other names no certification."""
    bid = _bid(team, "SAMPLE-B70A-2", routing=replace(ROUTING, set_aside_type=SetAside.NONE))
    assert setaside.gate(bid).outcome is Outcome.PASSED
    lead = str(team.lead.pk)
    set_routing_fact(bid, "set_aside_type", "Unknown", by=lead, source_ref="SAMPLE")
    assert setaside.gate(bid).reasons == (
        "set-aside type is Unknown: the Contracts Lead sets it (4D.4 A)",
    )
    set_routing_fact(bid, "set_aside_type", "Total small business", by=lead, source_ref="SAMPLE")
    _size(team, applies="Not verified")
    result = setaside.gate(bid)
    assert result.outcome is Outcome.NOT_VERIFIED
    assert result.reasons == (f"size standard for NAICS {NAICS} (SAMPLE citation) is Not verified",)
    _size(team)
    assert setaside.gate(bid).outcome is Outcome.PASSED  # no certification needed
    _size(team, status="Other than small")
    assert setaside.gate(bid).reasons == (
        f"company is Other than small for NAICS {NAICS}: not eligible for the Total small "
        "business set-aside",
    )
    assert setaside.gate(bid).outcome is Outcome.FAILED
    _size(team)
    set_routing_fact(bid, "set_aside_type", "Other", by=lead, source_ref="SAMPLE")
    assert setaside.gate(bid).outcome is Outcome.NOT_VERIFIED
    _cert(team, "")  # expiry Unknown
    set_routing_fact(bid, "set_aside_type", "8(a)", by=lead, source_ref="SAMPLE")
    assert setaside.gate(bid).reasons == (
        "8(a) certification expiry is Unknown: check the 8(a) certificate",
    )


def test_at_sb2_subcontracting_plan(team: Team) -> None:  # noqa: F811
    """AT-SB2: with subcontracting_plan_required = Yes and no plan in T11, release check 20
    fails; at award the plan's goals appear in the subcontracting-plan report."""
    bid = _bid(team, "SAMPLE-B70A-SB2", routing=ROUTING)
    evidence = _file(bid, "SAMPLE plan evidence.pdf", team.estimator)
    assert setaside.check20(bid).outcome is Outcome.PASSED  # No: nothing to list
    lead = str(team.lead.pk)
    set_routing_fact(bid, "subcontracting_plan_required", "Not verified", by=lead,
                     source_ref="SAMPLE")  # fmt: skip
    assert setaside.check20(bid).outcome is Outcome.NOT_VERIFIED
    set_routing_fact(bid, "subcontracting_plan_required", "Yes", by=lead, source_ref="SAMPLE")
    reason = "a subcontracting plan is required and the package index (T11) does not list it"
    assert setaside.check20(bid).reasons == (reason,)
    with pytest.raises(GridInputError, match="does not list it"):
        release.record_check(bid, "20", result="Pass", by=team.estimator, evidence=evidence)
    release.record_check(bid, "20", result="N/A", by=team.lead, na_reason="SAMPLE")
    line = _line(bid, "release", "20")
    assert (line.outcome, line.reasons) == (Outcome.FAILED.value, (reason,))  # N/A hides nothing
    assert _held(bid, "Release check 20 ")

    _save(bid, team.estimator, {"pkg_item_id": "PI-SP", "item": "SAMPLE Subcontracting Plan"})
    assert setaside.plan_rows(bid) == ["PI-SP"]
    release.record_check(bid, "20", result="Pass", by=team.estimator, evidence=evidence)
    assert _line(bid, "release", "20").outcome == Outcome.PASSED.value
    assert not _held(bid, "Release check 20 ")

    # At award: the plan's goals, entered from the plan (B53a plan_goal), are in SP1.
    awarded, _item, by = _real_started(team, "SAMPLE-B70A-SB2-AW")
    subplan.set_goal(awarded.bid_id, "Small business", _pct("35"), basis=GoalBasis.PERCENT,
                     plan_ref="SAMPLE plan p.3", by=by)  # fmt: skip
    _row, data, _name = reports.run_bid(team.estimator, awarded, "SP1", "xlsx", {})
    cells = [c for r in load_workbook(io.BytesIO(data)).worksheets[0].iter_rows(values_only=True)
             for c in r if c is not None]  # fmt: skip
    assert "Small business" in cells
