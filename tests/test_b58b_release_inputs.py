"""Block B58b: release inputs (release_terms) and gate G-7 (design 4D.4 E, 4D.5 G-7, 4D.6,
7.4c T12 checks 6, 8, 9, 10 and 12). SAMPLE data only."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b26a_workbook import _req
from test_b58a_regulatory import _baseline, _verify

from app.core import cmmc
from app.estimating import evaluation, grids, regulatory, release, releaseterms
from app.estimating.acceptance import Outcome
from app.estimating.contracts import BidType, FundingSource, RoutingAnswers
from app.estimating.models import Bid, ReleaseTerms
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

DEFENSE = RoutingAnswers(FundingSource.DIRECT_FEDERAL, defense_buyer=True, dfars_clauses=True)
LEVEL = "Level 2 (C3PAO)"
COMPLETE: dict[str, object] = {
    "security_required": "Yes",
    "bid_security_type": "SAMPLE SF 24 bid bond",
    "surety": "SAMPLE Surety Co",
    "penal_pct": Tracked(Decimal("0.2"), Marker.NONE, source_ref="SAMPLE solicitation L.9"),
    "bid_validity_days": Tracked(Decimal(90), Marker.NONE, source_ref="SAMPLE section L.7"),
    "delivery_method": "SAMPLE portal",
    "delivery_address": "https://portal.sample.invalid/SAMPLE",
    "deadline": datetime(2027, 4, 1, 18, 0, tzinfo=UTC),
    "deadline_tz": "America/New_York",
    "reps_certs_current": "Yes",
    "reps_certs_checked_date": date.today(),
    "cmmc_required": LEVEL,
    "flowdowns_confirmed": "SAMPLE DFARS 252.204-7012 flowdown confirmed",
}
PRE_LOADED = ("06", "08", "09", "12")


def _defense(team: Team, bid_no: str) -> Bid:
    bid = _bid(team, bid_no, routing=DEFENSE)
    assert bid.bid_type == BidType.DEFENSE.value
    return bid


def _cmmc_check(bid: Bid, team: Team) -> None:
    _baseline(bid, team)
    check = regulatory.add_check(bid, "CMMCLevel", "SAMPLE DFARS 252.204-7021", by=team.lead)
    _verify(check, team, verified_value=LEVEL)


def _gate(bid: Bid) -> evaluation.CheckLine:
    return {g.check_id: g for g in evaluation.evaluate(bid).gates}[releaseterms.GATE_ID]


def _line(bid: Bid, check_id: str) -> evaluation.CheckLine:
    return {c.check_id: c for c in evaluation.evaluate(bid).release_checks}[check_id]


@pytest.mark.django_db
def test_at_c7_release_inputs(team: Team) -> None:
    """AT-C7: each T12 pre-loaded check fails when its input is missing (a Pass is refused,
    and a recorded Pass fails again when the input goes), and G-7 holds READY meanwhile."""
    bid = _defense(team, "SAMPLE-B58B-1")
    gate = _gate(bid)
    assert gate.outcome == Outcome.NOT_VERIFIED
    held = " | ".join(gate.reasons)
    for part in ("bid security", "validity", "delivery", "reps and certs", "CMMC", "flowdowns"):
        assert part in held
    assert any(releaseterms.GATE_ID in h.text for h in evaluation.evaluate(bid).hold_reasons)

    evidence = _file(bid, "SAMPLE-release-evidence.pdf", team.estimator)
    for check_id in PRE_LOADED:
        with pytest.raises(grids.GridInputError) as refused:
            release.record_check(bid, check_id, result="Pass", by=team.estimator,
                                 evidence=evidence)  # fmt: skip
        assert "Unknown" in refused.value.errors["result"]

    # Every input recorded, the CMMC level verified by a regulatory check: all pass.
    releaseterms.record_terms(bid, by=team.estimator, **COMPLETE)
    assert "CMMC required level Level 2 (C3PAO) Not verified" in " ".join(_gate(bid).reasons)
    _cmmc_check(bid, team)
    assert _gate(bid).outcome == Outcome.PASSED
    # B73b: check 6 also compares the guarantee with the solicitation's rule (AT-F2) and
    # check 9 the business unit's CMMC detail (AT-CY1).
    _req(bid, team, "R-BG", obligation="SAMPLE bid guarantee (SF 24)")
    money = Tracked(Decimal(100000), Marker.NONE, source_ref="SAMPLE solicitation L.9")
    releaseterms.record_terms(bid, by=team.estimator, guarantee_req_id="R-BG",
                              guarantee_rule="Fixed sum", guarantee_sum=money,
                              penal_sum=money)  # fmt: skip
    today = date.today()
    cmmc.save_cmmc(
        team.admin, bid.business_unit_id, today, "Final", LEVEL, "SAMPLE-CMMC-UID-1",
        (today - timedelta(days=30)).isoformat(), (today + timedelta(days=300)).isoformat(),
        (today - timedelta(days=10)).isoformat(), "", "SAMPLE setup",
        interval="365", interval_citation="SAMPLE affirmation citation", applies="Yes",
    )  # fmt: skip
    for check_id in PRE_LOADED:
        release.record_check(bid, check_id, result="Pass", by=team.estimator, evidence=evidence)
        assert _line(bid, check_id).outcome == Outcome.PASSED

    # Each input taken away again fails its own check.
    missing = {
        "06": {"surety": ""},
        "08": {"reps_certs_current": "Unknown"},
        "09": {"flowdowns_confirmed": ""},
        "12": {"delivery_method": ""},
    }
    for check_id, change in missing.items():
        releaseterms.record_terms(bid, by=team.estimator, **change)
        line = _line(bid, check_id)
        assert line.outcome == Outcome.FAILED and "Unknown" in " ".join(line.reasons)
        assert _gate(bid).outcome == Outcome.NOT_VERIFIED
        releaseterms.record_terms(bid, by=team.estimator, **{k: COMPLETE[k] for k in change})
        assert _line(bid, check_id).outcome == Outcome.PASSED

    # Validity has no T12 check: G-7 alone holds it until it is cited.
    releaseterms.record_terms(bid, by=team.estimator,
                              bid_validity_days=Tracked(Decimal(90), Marker.NONE))  # fmt: skip
    assert _gate(bid).reasons == ("bid validity days Not verified: no citation",)


@pytest.mark.django_db
def test_b58b_editions_and_applicability(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    """G-7 carries the check 10 edition problems; on a Commercial bid reps/certs and CMMC are
    not required, and security not required needs no security inputs."""
    bid = _bid(team, "SAMPLE-B58B-2")
    assert bid.bid_type == BidType.COMMERCIAL.value
    values = {k: v for k, v in COMPLETE.items() if not k.startswith(("reps", "cmmc", "flow"))}
    releaseterms.record_terms(bid, by=team.estimator, **(values | {"security_required": "No",
                              "surety": "", "bid_security_type": ""}))  # fmt: skip
    assert _gate(bid).outcome == Outcome.PASSED
    assert releaseterms.AUTOMATIC["08"](bid).outcome == Outcome.PASSED
    assert releaseterms.AUTOMATIC["09"](bid).outcome == Outcome.PASSED
    monkeypatch.setattr(release, "edition_problems", lambda _bid: ["T11 PI-1: SAMPLE edition"])
    assert _gate(bid).reasons == ("T11 PI-1: SAMPLE edition",)

    # A Commercial bid whose solicitation names a CMMC level gets check 9's input rule.
    releaseterms.record_terms(bid, by=team.estimator, cmmc_required="Level 1 (Self)")
    assert releaseterms.AUTOMATIC["09"](bid).outcome == Outcome.FAILED


@pytest.mark.django_db
def test_b58b_refusals_and_reps_date(team: Team) -> None:
    """record_terms refuses bad choices, a deadline without a valid time zone, a future
    checked date and anyone outside the bid team; reps/certs checked before the
    release-minus-1-day date fail check 8."""
    bid = _defense(team, "SAMPLE-B58B-3")
    with pytest.raises(grids.GridInputError) as refused:
        releaseterms.record_terms(
            bid, by=team.estimator, security_required="Maybe", cmmc_required="Level 9",
            deadline_tz="Mars/Olympus", reps_certs_checked_date=date.today() + timedelta(days=1),
            bid_validity_days="90", deadline=datetime(2027, 4, 1, 18, 0),  # noqa: DTZ001
        )  # fmt: skip
    assert set(refused.value.errors) == {
        "security_required", "cmmc_required", "deadline_tz", "reps_certs_checked_date",
        "bid_validity_days", "deadline",
    }  # fmt: skip
    with pytest.raises(grids.GridInputError) as refused:
        releaseterms.record_terms(bid, by=team.estimator, deadline=COMPLETE["deadline"])
    assert refused.value.errors == {"deadline_tz": "Time zone mandatory (4D.4 E)"}
    with pytest.raises(grids.GridInputError, match="only the bid team"):
        releaseterms.record_terms(bid, by=team.outsider, surety="SAMPLE")
    with pytest.raises(grids.GridInputError) as refused:
        releaseterms.record_terms(bid, by=team.estimator, price="1")
    assert refused.value.errors == {"price": "not a release input"}
    assert not ReleaseTerms.objects.filter(bid=bid).exists()

    two_days_ago = date.today() - timedelta(days=2)
    row = releaseterms.record_terms(bid, by=team.estimator, reps_certs_current="Yes",
                                    reps_certs_checked_date=two_days_ago)  # fmt: skip
    assert getattr(row, "penal_sum").marker is Marker.UNKNOWN  # noqa: B009
    reasons = releaseterms.AUTOMATIC["08"](bid).reasons
    assert reasons and "before the release-minus-1-day date" in reasons[0]
    releaseterms.record_terms(bid, by=team.estimator,
                              reps_certs_checked_date=date.today() - timedelta(days=1))  # fmt: skip
    assert releaseterms.AUTOMATIC["08"](bid).outcome == Outcome.PASSED
