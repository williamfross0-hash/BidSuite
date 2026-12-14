"""Block B73b: release check 9 against the business unit's CMMC detail (AT-CY1) and release
check 6 against the bid-guarantee rule and the final offer (AT-F2). Design 4D.4 E, 7.10,
Appendix A checks 6 and 9. SAMPLE data, SAMPLE citations and SAMPLE amounts only; no real
CMMC identifier, regulation reading or bid-guarantee percentage is asserted."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b26a_workbook import _req
from test_b49c_handoff import _t10
from test_b58a_regulatory import _baseline, _verify
from test_b58b_release_inputs import COMPLETE, LEVEL, _cmmc_check, _defense

from app.core import cmmc
from app.estimating import bidguarantee, evaluation, grids, rawdataforms, regulatory, release
from app.estimating import releaseterms as rt
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
SRC = "SAMPLE solicitation section L.9"


def _amount(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE, source_ref=SRC)


def unit_cmmc(team: Team, bid: Bid, level: str = LEVEL, affirmed_days_ago: int = 10) -> None:
    """A SAMPLE CMMC version for the bid's business unit (Administrator, B15c5b)."""
    today = timezone.localdate()
    cmmc.save_cmmc(
        team.admin, bid.business_unit_id, today, "Final", level, "SAMPLE-CMMC-UID-1",
        (today - timedelta(days=30)).isoformat(), (today + timedelta(days=300)).isoformat(),
        (today - timedelta(days=affirmed_days_ago)).isoformat(), "", "SAMPLE setup",
        interval="365", interval_citation="SAMPLE affirmation citation", applies="Yes",
    )  # fmt: skip


def guarantee(bid: Bid, team: Team, **values: object) -> None:
    """A T1 row R-BG naming the bid guarantee and a SAMPLE rule on the release inputs."""
    _req(bid, team, "R-BG", obligation="SAMPLE bid guarantee (SF 24)")
    rule: dict[str, object] = {"guarantee_req_id": "R-BG", "guarantee_rule": "Fixed sum",
                               "guarantee_sum": _amount("100000")}  # fmt: skip
    rt.record_terms(bid, by=team.estimator, **(rule | values))


def _threshold(bid: Bid, team: Team, value: str) -> None:
    check = regulatory.add_check(bid, "Threshold", "SAMPLE FAR 28.000", by=team.lead,
                                 req_id="R-BG")  # fmt: skip
    _verify(check, team, verified_value=value)


def _line(bid: Bid, check_id: str) -> TestResult:
    """The automatic part of a T12 check as registered (check 6: bidguarantee)."""
    return release.AUTOMATIC[check_id](bid)


def _holds(bid: Bid) -> str:
    return " | ".join(str(h) for h in evaluation.evaluate(bid).hold_reasons)


def test_at_cy1_cmmc_level_type(team: Team) -> None:
    """AT-CY1: a solicitation requiring Level 2 (C3PAO) fails check 9 against a recorded
    Level 2 (Self); a lapsed affirmation fails; nothing recorded fails (Unknown). The
    subcontractor half is Purchasing's 9.8 check 6 (app/purchasing; TODO(design))."""
    bid = _defense(team, "SAMPLE-B73B-CY1")
    _cmmc_check(bid, team)
    rt.record_terms(bid, by=team.estimator, **COMPLETE)
    unit = bid.business_unit_id

    line = _line(bid, rt.CMMC)
    assert line.outcome == Outcome.FAILED
    assert f"business unit {unit} CMMC: Unknown" in " ".join(line.reasons)
    assert release.AUTOMATIC[rt.SECURITY] == bidguarantee.check  # check 6 is B73b's

    unit_cmmc(team, bid, level="Level 2 (Self)")
    line = _line(bid, rt.CMMC)
    assert line.reasons == (
        f"business unit {unit} CMMC: recorded Level 2 (Self) does not meet the required {LEVEL}",
    )
    evidence = _file(bid, "SAMPLE-cmmc-evidence.pdf", team.estimator)
    with pytest.raises(grids.GridInputError):
        release.record_check(bid, rt.CMMC, result="Pass", by=team.estimator, evidence=evidence)

    unit_cmmc(team, bid)  # Level 2 (C3PAO), affirmed 10 days ago, interval 365 days
    assert _line(bid, rt.CMMC).reasons == ()
    release.record_check(bid, rt.CMMC, result="Pass", by=team.estimator, evidence=evidence)
    assert _line(bid, rt.CMMC).outcome == Outcome.PASSED
    shown = {c.check_id: c for c in evaluation.evaluate(bid).release_checks}[rt.CMMC]
    assert shown.outcome == Outcome.PASSED

    unit_cmmc(team, bid, affirmed_days_ago=400)  # the affirmation has lapsed
    line = _line(bid, rt.CMMC)
    assert line.outcome == Outcome.FAILED
    assert line.reasons == (f"business unit {unit} CMMC: the affirmation has lapsed",)
    shown = {c.check_id: c for c in evaluation.evaluate(bid).release_checks}[rt.CMMC]
    assert shown.outcome == Outcome.FAILED  # a recorded Pass fails again

    # "None" required: the unit's detail is not read; G-7 (inputs) is unchanged by the unit.
    rt.record_terms(bid, by=team.estimator, cmmc_required="None")
    assert rt.unit_cmmc_problems(bid, rt.terms(bid)) == []


def test_at_f2_bid_bond_check(team: Team) -> None:
    """AT-F2: a guarantee below the amount the solicitation's rule computes on the final
    offer, or a rule left Unknown, fails check 6 and holds READY FOR AUTHORIZED SUBMISSION;
    the SF 24 data shows the final offer and the penal sum it is checked with."""
    bid = _defense(team, "SAMPLE-B73B-F2")
    rt.record_terms(bid, by=team.estimator, **COMPLETE)  # penal % 20, security Yes
    line = _line(bid, rt.SECURITY)
    assert line.reasons == ("bid guarantee rule Unknown (Appendix A check 6)",)
    evidence = _file(bid, "SAMPLE-bid-bond.pdf", team.estimator)
    with pytest.raises(grids.GridInputError) as refused:
        release.record_check(bid, rt.SECURITY, result="Pass", by=team.estimator,
                             evidence=evidence)  # fmt: skip
    assert "rule Unknown" in refused.value.errors["result"]
    assert f"Release check {rt.SECURITY} " in _holds(bid)

    with pytest.raises(grids.GridInputError) as refused:
        rt.record_terms(bid, by=team.estimator, guarantee_req_id="R-NONE",
                        guarantee_rule="Half the price")  # fmt: skip
    assert set(refused.value.errors) == {"guarantee_req_id", "guarantee_rule"}

    # A percentage rule: Not verified until a Threshold check on its T1 row says 20 %.
    _baseline(bid, team)
    guarantee(bid, team, guarantee_rule="Percentage", guarantee_pct=_amount("0.2"))
    assert "final offer Unknown" in " ".join(_line(bid, rt.SECURITY).reasons)
    version = rt.latest_version(bid)
    assert version is not None
    _t10(version, "0001", _amount("1000000.00"), team.estimator)
    assert bidguarantee.final_offer(bid).value == Decimal("1000000.00")
    assert "Not verified: no verified Threshold" in " ".join(_line(bid, rt.SECURITY).reasons)
    _threshold(bid, team, "20%")
    assert _line(bid, rt.SECURITY).outcome == Outcome.PASSED  # 20 % of the offer = 200,000

    # A fixed penal sum below the computed amount fails, then the final offer grows.
    rt.record_terms(bid, by=team.estimator, penal_sum=_amount("200000"))
    assert _line(bid, rt.SECURITY).outcome == Outcome.PASSED
    release.record_check(bid, rt.SECURITY, result="Pass", by=team.estimator, evidence=evidence)
    assert f"Release check {rt.SECURITY} " not in _holds(bid)
    _t10(version, "0002", _amount("10.00"), team.estimator)
    below = _line(bid, rt.SECURITY)
    assert below.outcome == Outcome.FAILED
    assert below.reasons == (
        "bid guarantee $200,000.00 is below the $200,002.00 the percentage rule (T1 R-BG) "
        "requires on the final offer $1,000,010.00 (AT-F2)",
    )
    assert "below the $200,002.00" in _holds(bid)

    # A capped percentage: the cap is a regulatory_check too, then it caps the amount.
    rt.record_terms(bid, by=team.estimator, guarantee_rule="Capped percentage",
                    guarantee_cap=_amount("150000"))  # fmt: skip
    assert "cap Not verified" in " ".join(_line(bid, rt.SECURITY).reasons)
    _threshold(bid, team, "$150,000")
    assert _line(bid, rt.SECURITY).outcome == Outcome.PASSED  # 200,000 ≥ the 150,000 cap
    rt.record_terms(bid, by=team.estimator, penal_sum=_amount("149999.99"))
    assert "below the $150,000.00" in " ".join(_line(bid, rt.SECURITY).reasons)

    # A fixed sum needs no regulatory check; equal passes.
    rt.record_terms(bid, by=team.estimator, guarantee_rule="Fixed sum",
                    guarantee_sum=_amount("149999.99"))  # fmt: skip
    assert _line(bid, rt.SECURITY).outcome == Outcome.PASSED

    # SF 24 principal and bid data: the amount of bid is the final offer; the penal sum shown
    # is the one check 6 compares (7.10; signature and bond execution stay blank).
    lines = {ln[0]: ln for ln in rawdataforms._sf24(bid)}
    assert lines["Amount of bid (final offer, T10)"][1] == "1000010"
    assert lines["Penal sum"][1] == "149999.99"
    assert lines["Bid guarantee the rule requires"][1] == "$149,999.99"
    assert lines["Surety"][1] == COMPLETE["surety"]
    assert lines["Principal signature and seal"][1] == ""


def test_b73b_check6_not_required_and_offer_unknown(team: Team) -> None:
    """Security not required: check 6 passes with no rule. A Not verified offer line leaves
    the computed amount Unknown, so the check fails (Unknown never passes)."""
    bid = _bid(team, "SAMPLE-B73B-NO")
    rt.record_terms(bid, by=team.estimator, security_required="No")
    assert _line(bid, rt.SECURITY).outcome == Outcome.PASSED
    sf24 = {ln[0]: ln for ln in rawdataforms._guarantee(bid)}
    assert "requirement is No" in sf24["Penal sum"][3]

    rt.record_terms(bid, by=team.estimator, **(COMPLETE | {"cmmc_required": ""}))
    guarantee(bid, team, guarantee_rule="Percentage", guarantee_pct=_amount("0.1"))
    version = rt.latest_version(bid)
    assert version is not None
    _t10(version, "0001", replace(_amount("500.00"), marker=Marker.NOT_VERIFIED), team.estimator)
    _baseline(bid, team)
    _threshold(bid, team, "10")
    reasons = " ".join(_line(bid, rt.SECURITY).reasons)
    assert "final offer Not verified" in reasons
