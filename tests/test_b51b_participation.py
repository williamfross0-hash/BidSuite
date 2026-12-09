"""Block B51b: state certifications, participation goals, good-faith efforts, release check
18 (AT-ST2) and the tax_treatment pricing input (design 7.4h, 4D.4 B, 9.3). SAMPLE data only.
AT-ST1 and AT-ST3 are in tests/test_b51a_state_local.py."""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b51a_state_local import _state_bid, team  # noqa: F401 (fixture)

from app.estimating import evaluation, missing, participation, release, taxtreatment
from app.estimating.acceptance import Outcome
from app.estimating.grids import GridInputError
from app.estimating.models import (
    BidDeleteRefused,
    ParticipationGoal,
    StateCertification,
    TaxTreatment,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _money(v: str) -> Tracked:
    return Tracked(Decimal(v), Marker.NONE, source_ref="SAMPLE solicitation")


def _check18(bid: object) -> evaluation.CheckLine:
    return next(
        c
        for c in evaluation.evaluate(bid).release_checks  # type: ignore[arg-type]
        if c.check_id == participation.CHECK_ID
    )


def test_at_st2_participation_goals(team: Team) -> None:  # noqa: F811
    """AT-ST2: commitments below the goal with no good-faith-effort record fail release
    check 18; a documented good-faith effort (or meeting the goal) lets it pass."""
    bid = _state_bid(team, "SAMPLE-B51B-001")
    by = team.estimator
    evidence = _file(bid, "SAMPLE check 18 evidence.pdf", by)
    cert_file = _file(bid, "SAMPLE DBE certificate.pdf", by)

    # Nothing recorded: the automatic part passes; the T12 row is still recorded by hand.
    assert participation.check18(bid).outcome is Outcome.PASSED
    goal = participation.record_goal(
        bid, by=by, program="DBE", goal=_money("10000"), goal_text="SAMPLE: 10% of bid"
    )
    firm = participation.list_firm(bid, goal.pk, by=by, firm_name="SAMPLE Firm A",
                                   evidence_id=cert_file.pk, committed=_money("10000"))  # fmt: skip
    release.record_check(bid, "18", result="Pass", by=by, evidence=evidence)  # goal met
    assert _check18(bid).outcome == Outcome.PASSED.value

    # The firm's commitment drops below the goal, with no good-faith-effort record.
    participation.list_firm(bid, goal.pk, by=by, firm_name="SAMPLE Firm A", record_id=firm.pk,
                            evidence_id=cert_file.pk, committed=_money("6000"))  # fmt: skip
    reason = (
        "DBE goal: commitments 6000.00 below the goal 10000.00 with no good-faith-effort "
        "record (7.4h)"
    )
    assert participation.check18(bid).reasons == (reason,)
    line = _check18(bid)
    assert (line.outcome, line.reasons) == (Outcome.FAILED.value, (reason,))
    holds = evaluation.evaluate(bid).hold_reasons
    assert any(h.text.startswith("Release check 18 ") for h in holds)
    with pytest.raises(GridInputError, match="below the goal"):
        release.record_check(bid, "18", result="Pass", by=by, evidence=evidence)

    # A documented good-faith effort: check 18 passes once its T12 row is recorded.
    gfe_file = _file(bid, "SAMPLE good-faith outreach log.pdf", by)
    participation.record_good_faith(
        bid, goal.pk, by=by, description="SAMPLE outreach to listed firms", evidence_id=gfe_file.pk
    )
    assert participation.check18(bid).outcome is Outcome.PASSED
    release.record_check(bid, "18", result="Pass", by=by, evidence=evidence)
    assert _check18(bid).outcome == Outcome.PASSED.value
    assert not any(h.text.startswith("Release check 18 ")
                   for h in evaluation.evaluate(bid).hold_reasons)  # fmt: skip


def test_b51b_goal_met_unknown_and_certifications(team: Team) -> None:  # noqa: F811
    bid = _state_bid(team, "SAMPLE-B51B-002")
    by = team.estimator
    cert_file = _file(bid, "SAMPLE WBE certificate.pdf", by)
    goal = participation.record_goal(bid, by=by, program="WBE", goal=_money("5000"))
    firm = participation.list_firm(bid, goal.pk, by=by, firm_name="SAMPLE Firm B",
                                   evidence_id=cert_file.pk, committed=None)  # fmt: skip
    # An Unknown commitment never counts as zero: Not verified, not Failed.
    result = participation.check18(bid)
    assert result.outcome is Outcome.NOT_VERIFIED
    assert "Unknown" in result.reasons[0]
    participation.list_firm(bid, goal.pk, by=by, firm_name="SAMPLE Firm B", record_id=firm.pk,
                            evidence_id=cert_file.pk, committed=_money("5000"))  # fmt: skip
    assert participation.check18(bid).outcome is Outcome.PASSED  # goal met

    # A state certification is signed only with a signer and the signed file.
    cert = participation.record_certification(
        bid, by=by, cert_type="SAMPLE state E-Verify affidavit",
        statute_citation="SAMPLE State Code § 2",
    )  # fmt: skip
    assert participation.check18(bid).reasons == (
        "state certification SAMPLE state E-Verify affidavit is not signed (signer and signed "
        "evidence file)",
    )
    signed = _file(bid, "SAMPLE signed affidavit.pdf", by)
    participation.record_certification(
        bid, by=by, record_id=cert.pk, cert_type=cert.cert_type,
        statute_citation=cert.statute_citation, signer="SAMPLE Signer", evidence_id=signed.pk,
    )  # fmt: skip
    assert participation.check18(bid).outcome is Outcome.PASSED

    # Check 18 marked N/A while the bid has these records fails.
    release.record_check(bid, "18", result="N/A", by=by, na_reason="SAMPLE: none required")
    assert participation.check18(bid).outcome is Outcome.FAILED


def test_b51b_refusals(team: Team) -> None:  # noqa: F811
    bid = _state_bid(team, "SAMPLE-B51B-003")
    other = _state_bid(team, "SAMPLE-B51B-004")
    by = team.estimator
    foreign = _file(other, "SAMPLE other bid file.pdf", by)
    with pytest.raises(GridInputError) as e:
        participation.record_certification(bid, by=by, cert_type=" ", form_id="MF-9999",
                                           evidence_id=foreign.pk)  # fmt: skip
    assert set(e.value.errors) == {"cert_type", "form_id", "evidence_id"}
    with pytest.raises(GridInputError, match="only the bid team"):
        participation.record_goal(bid, by=team.admin, program="DBE", goal=_money("1"))
    with pytest.raises(GridInputError) as e:
        participation.record_goal(bid, by=by, program="DBE", goal=Tracked.not_applicable("x"))
    assert "goal" in e.value.errors
    goal = participation.record_goal(bid, by=by, program="MBE", goal=None)
    assert getattr(goal, "goal").marker is Marker.UNKNOWN  # noqa: B009
    with pytest.raises(GridInputError) as e:
        participation.list_firm(bid, goal.pk, by=by, firm_name="SAMPLE Firm C",
                                evidence_id=None, committed=_money("1"))  # fmt: skip
    assert "evidence_id" in e.value.errors
    with pytest.raises(GridInputError):
        participation.record_good_faith(bid, goal.pk, by=by, description="", evidence_id=None)
    with pytest.raises(BidDeleteRefused):
        goal.delete()
    with pytest.raises(IntegrityError), transaction.atomic():
        StateCertification.objects.create(bid=bid, cert_type="", created_by=by)
    assert ParticipationGoal.objects.filter(bid=bid).count() == 1


def test_b51b_tax_treatment_never_assumed(team: Team) -> None:  # noqa: F811
    bid = _state_bid(team, "SAMPLE-B51B-005")
    by = team.estimator
    assert taxtreatment.current(bid) == "Unknown"
    entries = [e for e in missing.missing_inputs(bid) if e.field_key == "tax_treatment"]
    assert len(entries) == 1 and "never assumed" in entries[0].why

    with pytest.raises(GridInputError, match="never assumed"):
        taxtreatment.record(bid, "Exempt with certificate", by=by)
    with pytest.raises(GridInputError):
        taxtreatment.record(bid, "Exempt", by=by)
    with pytest.raises(IntegrityError), transaction.atomic():
        TaxTreatment.objects.create(bid=bid, version=bid.versions.get(),
                                    treatment="Exempt with certificate", created_by=by)  # fmt: skip

    certificate = _file(bid, "SAMPLE exemption certificate.pdf", by)
    row = taxtreatment.record(bid, "Exempt with certificate", by=by, certificate_id=certificate.pk)
    assert taxtreatment.current(bid) == "Exempt with certificate"
    assert not [e for e in missing.missing_inputs(bid) if e.field_key == "tax_treatment"]
    taxtreatment.record(bid, "Taxable", by=by)
    row.refresh_from_db()
    assert (row.treatment, row.certificate_id) == ("Taxable", None)
    assert TaxTreatment.objects.filter(bid=bid).count() == 1
