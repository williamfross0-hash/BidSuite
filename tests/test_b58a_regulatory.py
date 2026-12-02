"""Block B58a: regulation baseline, regulatory checks and gate G-6 (design 4D.4 D, 4D.5 G-6,
5.4, 7.4c T12 check 3). SAMPLE data only."""

from datetime import date, timedelta

import pytest
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b21a_markups import team as team  # noqa: PLC0414

from app.estimating import evaluation, grids, regulatory, release
from app.estimating.acceptance import Outcome
from app.estimating.models import Bid, ComplianceReq, RegulationBaseline, RegulatoryCheck
from app.estimating.rawdatarecords import wage_and_checks
from app.rules.contracts import Marker
from app.rules.status import BidStatus

ECFR = "https://www.ecfr.gov/current/title-48/SAMPLE"


def _baseline(bid: Bid, team: Team, **changes: object) -> RegulationBaseline:
    values: dict[str, object] = {
        "basis": "Codified FAR and DFARS",
        "source_ref": "SAMPLE solicitation section I",
        "clause_dates": "SAMPLE 52.000-1 (SAMPLE date)",
    }
    return regulatory.record_baseline(bid, by=team.lead, **(values | changes))  # type: ignore[arg-type]


def _verify(check: RegulatoryCheck, team: Team, **changes: object) -> RegulatoryCheck:
    values: dict[str, object] = {
        "official_source": "eCFR",
        "section": "SAMPLE 52.000-1(b)",
        "url": ECFR,
        "applies": "Yes",
        "rationale": "SAMPLE: the solicitation incorporates it",
        "verified_value": "SAMPLE value",
    }
    return regulatory.verify(check, by=team.lead, **(values | changes))  # type: ignore[arg-type]


def _gate(bid: Bid) -> evaluation.CheckLine:
    return {g.check_id: g for g in evaluation.evaluate(bid).gates}[regulatory.GATE_ID]


def _t1(bid: Bid, team: Team, req_id: str, section: str = "") -> None:
    row = {"req_id": req_id, "obligation": "SAMPLE obligation", "applicability": "Not verified",
           "section_page_clause": section}  # fmt: skip
    grids.save_row(grids.GRIDS["compliance"], bid, team.estimator, row)


def _review(bid: Bid, team: Team, req_id: str) -> None:
    row = ComplianceReq.objects.get(bid=bid, req_id=req_id)
    row.applicability, row.reviewer, row.review_date = "Applicable", team.lead, date.today()
    row.save()


@pytest.mark.django_db
def test_at_c12_regulation_baseline(team: Team) -> None:
    """AT-C12: a regulatory check with no baseline stays Not verified; a check made against
    an earlier baseline of the version is Not verified again; check 10's FormEdition check
    needs the baseline too (B25b's open item)."""
    bid = _bid(team, "SAMPLE-B58A-1")
    check = regulatory.add_check(bid, "Threshold", "SAMPLE FAR 0.000", by=team.lead)
    marker, why = regulatory.state(check)
    assert marker is Marker.NOT_VERIFIED and regulatory.NO_BASELINE in why

    # With every part recorded but no baseline: verify() is refused, the state stays.
    with pytest.raises(grids.GridInputError) as refused:
        _verify(check, team)
    assert refused.value.errors["baseline"] == regulatory.NO_BASELINE
    full = RegulatoryCheck.objects.create(
        bid=bid, version=release.latest_version(bid), subject_type="FormEdition",
        citation="SAMPLE SF 24 edition", official_source="SAMPLE", section="SAMPLE",
        url=ECFR, applies="Yes", rationale="SAMPLE", verified_value="SAMPLE-REV",
        checked_by=team.lead.username, checked_date=date.today(), package_item_id="PI-1",
        created_by=team.lead,
    )  # fmt: skip
    assert regulatory.state(full) == (Marker.NOT_VERIFIED, regulatory.NO_BASELINE)  # only that
    version = release.latest_version(bid)
    assert version is not None
    assert release.verified_editions(bid, version, {"PI-1": "SAMPLE-REV"}) == set()

    # A baseline, then the check verified against it.
    first = _baseline(bid, team)
    assert regulatory.current_baseline(bid) == first
    verified = _verify(check, team)
    assert verified.baseline == first and verified.checked_by == team.lead.username
    assert regulatory.state(verified) == regulatory.VERIFIED
    edition = _verify(full, team, verified_value="SAMPLE-REV")
    assert release.verified_editions(bid, version, {"PI-1": "SAMPLE-REV"}) == {"PI-1"}

    # A class deviation recorded later supersedes it: both checks are Not verified again.
    second = _baseline(bid, team, basis="Agency class deviation",
                       deviation="SAMPLE class deviation", deviation_date=date.today())  # fmt: skip
    assert regulatory.current_baseline(bid) == second
    check.refresh_from_db()
    assert regulatory.state(check) == (Marker.NOT_VERIFIED, regulatory.OLD_BASELINE)
    edition.refresh_from_db()
    assert release.verified_editions(bid, version, {"PI-1": "SAMPLE-REV"}) == set()
    assert regulatory.state(_verify(check, team)) == regulatory.VERIFIED

    # Bid Raw Data shows the current baseline and each check's state.
    rows = {r[2]: r for r in wage_and_checks(bid).rows if r[0] == "Regulatory check"}
    assert rows["SAMPLE FAR 0.000"][5] == "Verified"
    assert rows["SAMPLE SF 24 edition"][5] == "Not verified"
    assert regulatory.OLD_BASELINE in rows["SAMPLE SF 24 edition"][6]
    base = next(r for r in wage_and_checks(bid).rows if r[0] == "Regulation baseline")
    assert base[1] == "Agency class deviation" and "SAMPLE class deviation" in base[2]


@pytest.mark.django_db
def test_at_c6_regulatory_check(team: Team) -> None:
    """AT-C6: one material Not verified T1 row blocks READY (G-6 holds, T12 check 3 cannot
    pass) with the section to check; it clears once the row and its check are verified."""
    bid = _bid(team, "SAMPLE-B58A-2")
    assert _gate(bid).outcome == Outcome.PASSED
    _t1(bid, team, "R-001", "SAMPLE Section L.4")
    gate = _gate(bid)
    assert gate.outcome == Outcome.NOT_VERIFIED
    assert gate.reasons == (
        "T1 R-001: Not verified (materiality Unknown); section to check: SAMPLE Section L.4",
    )
    check = regulatory.add_check(bid, "Clause", "SAMPLE FAR 52.000-2", by=team.lead,
                                 req_id="R-001", material="Y")  # fmt: skip
    reasons = _gate(bid).reasons
    assert "T1 R-001: Not verified (material); section to check: SAMPLE Section L.4" in reasons
    assert any(r.startswith("Clause SAMPLE FAR 52.000-2: Not verified") for r in reasons)
    held = evaluation.evaluate(bid)
    assert held.status == BidStatus.HOLD.value
    assert any(regulatory.GATE_ID in h.text for h in held.hold_reasons)

    # T12 check 3 cannot be recorded as Pass while G-6 holds.
    evidence = _file(bid, "SAMPLE-matrix.pdf", team.estimator)
    with pytest.raises(grids.GridInputError) as refused:
        release.record_check(bid, "03", result="Pass", by=team.estimator, evidence=evidence)
    assert "R-001" in refused.value.errors["result"]

    _baseline(bid, team)
    _verify(check, team)
    assert _gate(bid).reasons == (
        "T1 R-001: Not verified (material); section to check: SAMPLE Section L.4",
    )
    _review(bid, team, "R-001")
    assert _gate(bid).outcome == Outcome.PASSED
    release.record_check(bid, "03", result="Pass", by=team.estimator, evidence=evidence)
    line = {c.check_id: c for c in evaluation.evaluate(bid).release_checks}["03"]
    assert line.outcome == Outcome.PASSED


@pytest.mark.django_db
def test_b58a_non_material_rows_and_refusals(team: Team) -> None:
    """A Not verified T1 row whose every linked check says material N does not hold G-6;
    the 4D.4 D validation refuses incomplete records."""
    bid = _bid(team, "SAMPLE-B58A-3")
    _t1(bid, team, "R-002")
    regulatory.add_check(bid, "DayCount", "SAMPLE FAR 0.000-3", by=team.lead, req_id="R-002",
                         material="N")  # fmt: skip
    assert _gate(bid).outcome == Outcome.PASSED

    with pytest.raises(grids.GridInputError) as refused:
        regulatory.add_check(bid, "Opinion", "", by=team.lead, req_id="R-404", material="Maybe")
    assert set(refused.value.errors) == {"subject_type", "citation", "req_id", "material"}
    with pytest.raises(grids.GridInputError, match="only the bid team"):
        regulatory.add_check(bid, "Clause", "SAMPLE", by=team.outsider)
    with pytest.raises(grids.GridInputError) as refused:
        _baseline(bid, team, basis="Agency class deviation", deviation="SAMPLE")
    assert "deviation" in refused.value.errors
    with pytest.raises(grids.GridInputError) as refused:
        _baseline(bid, team, basis="Codified FAR only", source_ref=" ")
    assert set(refused.value.errors) == {"basis", "source_ref"}

    _baseline(bid, team)
    check = regulatory.add_check(bid, "Threshold", "SAMPLE FAR 0.000-4", by=team.lead)
    with pytest.raises(grids.GridInputError) as refused:
        _verify(check, team, url="https://sample.invalid/x", applies="Not verified",
                verified_value="", section="",
                checked_date=date.today() + timedelta(days=1))  # fmt: skip
    assert set(refused.value.errors) == {
        "url", "applies", "verified_value", "section", "checked_date"
    }  # fmt: skip
    other = _verify(check, team, url="https://sample.invalid/x", alternate_reason="SAMPLE agency")
    assert other.alternate_reason == "SAMPLE agency"
    assert regulatory.state(other) == regulatory.VERIFIED
