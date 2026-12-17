"""Block B84a: start a new bid from a past bid, first part (design 7.3c, 4D.2, 4D.5):
the copy record, access and markings, bid basics and the bid team. SAMPLE data only."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b60a_bid_records import _sub_bid
from test_b61b_phases import _submitted
from test_b63a_closeout import _dates

from app.ai import dataapproval
from app.core.access import revoke_designation
from app.core.models import ChangeLog, DesignationGrant, User
from app.estimating import closeout, copyfrom, evaluation, revision, steps
from app.estimating.bidfiles import EstimatingBidFiles
from app.estimating.contracts import BidStart, ProcurementPhase
from app.estimating.copyfrom import DEFAULT_GROUPS, CopyAnswers, CopyRefused
from app.estimating.models import (
    Bid,
    BidCopy,
    BidDeleteRefused,
    BidStep,
    BidVersion,
    ComplianceReq,
    EstimateLine,
    StepApproval,
)
from app.rules.categories import InformationCategory
from app.rules.status import BidStatus

pytestmark = pytest.mark.django_db

DUE = datetime(2027, 6, 1, 18, tzinfo=UTC)  # SAMPLE due date of the new bid
CUI_FCI = frozenset({InformationCategory.CUI, InformationCategory.FCI})


def _latest(bid: Bid) -> BidVersion:
    return bid.versions.order_by("-seq").first()  # type: ignore[return-value]


def _start(answers: CopyAnswers, bid_no: str, **changes: object) -> BidStart:
    """The wizard's confirmed answers: the copied values plus what 7.3c never copies."""
    assert answers.routing is not None and answers.role is not None
    start = BidStart(
        bid_no=bid_no,
        project_id="SAMPLE-P84",
        name="SAMPLE copied bid",
        location=answers.location,
        owner_agency=answers.owner_agency,
        business_unit=answers.business_unit,
        role=answers.role,
        procurement_phase=ProcurementPhase.RFP,
        due_utc=DUE,
        due_tz="America/New_York",
        routing=answers.routing,
        categories=answers.categories,
        team=answers.team,
    )
    return replace(start, **changes)  # type: ignore[arg-type]


def _copy(user: User, source: Bid, bid_no: str, groups: tuple[str, ...] = DEFAULT_GROUPS) -> Bid:
    answers = copyfrom.copy_answers(user, _latest(source), groups)
    new_id = copyfrom.start_copy(
        user, _latest(source), groups, _start(answers, bid_no), primes=answers.primes, jv=answers.jv
    )
    return Bid.objects.get(pk=new_id)


def _footprint(bid: Bid) -> tuple[object, ...]:
    """What a copy must leave unchanged on the past bid."""
    bid.refresh_from_db()
    return (
        bid.status,
        revision.current(bid.bid_id),
        StepApproval.objects.filter(bid=bid).count(),
        steps.states(bid),
        ChangeLog.objects.filter(bid_id=str(bid.bid_id)).count(),
        bid.versions.count(),
    )


def test_at_e14_copy_resets_progress(team: Team) -> None:
    """AT-E14: a bid copied from a SUBMITTED or AWARDED bid starts at step 0, HOLD, with no
    approvals, every gate re-evaluated, and no AI call or upload until its own
    data-handling approval."""
    submitted, _ = _submitted(team, "SAMPLE-B84A-S1")
    awarded, notice = _submitted(team, "SAMPLE-B84A-S2")
    closeout.record_result(awarded, "AWARDED", notice_file_id=str(notice.file_id),
                           by=team.manager, dates=_dates(None))  # fmt: skip
    awarded.refresh_from_db()
    assert (submitted.status, awarded.status) == ("SUBMITTED", "AWARDED")

    for n, source in enumerate((submitted, awarded)):
        assert StepApproval.objects.filter(bid=source).exists()  # the past bid's approvals
        before = _footprint(source)
        new = _copy(team.estimator, source, f"SAMPLE-B84A-N{n}")

        assert new.status == BidStatus.HOLD.value
        assert list(new.versions.values_list("seq", "reason", "status")) == [(1, "Initial", "HOLD")]
        assert set(steps.states(new).values()) == {"not_started"}  # step 0 onwards
        assert not BidStep.objects.filter(bid=new).exists()
        assert not StepApproval.objects.filter(bid=new).exists()
        # Nothing of the past bid's progress or solicitation came across.
        assert not ComplianceReq.objects.filter(bid=new).exists()
        # Since B84b the estimate structure copies (DEFAULT_GROUPS), never a quantity.
        for line in EstimateLine.objects.filter(bid=new):
            assert getattr(line, "qty").marker.value == "Unknown"  # noqa: B009
            assert line.marker == "Not verified"
        assert not new.capture_values.exclude(provenance="CompanyDefault").exists()

        fresh = evaluation.evaluate(new)  # every gate evaluated on the new bid itself
        assert fresh.bid_id == new.bid_id and fresh.status == BidStatus.HOLD.value
        assert {g.check_id for g in fresh.gates} == {
            g.check_id for g in evaluation.evaluate(source).gates
        }
        assert any("Step 0" in r.text or "step 0" in r.text.lower() for r in fresh.hold_reasons)

        # No data-handling approval of its own yet: uploads (and AI) stay refused.
        hook = EstimatingBidFiles()
        assert hook.approval(str(new.bid_id)) is None
        assert not dataapproval.decision(new).allowed  # B86: the new bid's own gate is closed

        assert _footprint(source) == before  # the past bid is not changed in any way
        record = copyfrom.copied_from(new)
        assert record is not None and record.source_bid == source
        assert record.source_version == _latest(source) and record.created_by == team.estimator
        assert copyfrom.copied_to(source) == [record]


def test_at_e16_copy_keeps_markings(team: Team) -> None:
    """AT-E16: a copy cannot lower information categories while copied records carry FCI,
    CUI or export markings, and needs access to the source bid."""
    source = _bid(team, "SAMPLE-B84A-M1", categories=CUI_FCI)
    version = _latest(source)
    answers = copyfrom.copy_answers(team.estimator, version, DEFAULT_GROUPS)
    assert answers.category_floor == CUI_FCI and answers.categories == CUI_FCI

    for lower, missing in ((frozenset(), "CUI, FCI"),
                           (frozenset({InformationCategory.CUI}), "FCI")):  # fmt: skip
        with pytest.raises(CopyRefused, match=f"cannot be lower.*{missing}"):
            copyfrom.start_copy(team.estimator, version, DEFAULT_GROUPS,
                                _start(answers, "SAMPLE-B84A-M2", categories=lower))  # fmt: skip
    assert not Bid.objects.filter(bid_no="SAMPLE-B84A-M2").exists()

    more = CUI_FCI | {InformationCategory.EXPORT_CONTROLLED}
    new_id = copyfrom.start_copy(team.estimator, version, ["team"],
                                 _start(answers, "SAMPLE-B84A-M2", categories=more))  # fmt: skip
    new = Bid.objects.get(pk=new_id)
    assert set(new.categories.values_list("category", flat=True)) == {c.value for c in more}
    assert BidCopy.objects.get(new_bid=new).groups == ["team"]
    # Nothing copied: no records carry the markings, so no floor applies.
    assert copyfrom.copy_answers(team.estimator, version, []).category_floor == frozenset()

    # Access: only someone who can open the past bid may copy it (4A).
    for stranger in (team.outsider, team.admin):
        assert not copyfrom.may_copy(stranger, source)
        with pytest.raises(CopyRefused, match="bid you can open"):
            copyfrom.copy_answers(stranger, version, DEFAULT_GROUPS)
        with pytest.raises(CopyRefused, match="bid you can open"):
            copyfrom.start_copy(stranger, version, DEFAULT_GROUPS,
                                _start(answers, "SAMPLE-B84A-M3", team=()))  # fmt: skip
    assert not Bid.objects.filter(bid_no="SAMPLE-B84A-M3").exists()
    assert copyfrom.may_copy(team.reviewer, source)  # a team member can


def test_b84a_basics_and_team_answers(team: Team) -> None:
    """7.3c bid basics (owner, unit, location, role and primes, routing, categories) and
    the bid team, each person only while they still hold the designation."""
    source = _sub_bid(team, "SAMPLE-B84A-B1")
    grant = DesignationGrant.objects.get(user=team.pricing, designation="Pricing Approver")
    revoke_designation(team.admin, grant)

    answers = copyfrom.copy_answers(team.reviewer, _latest(source), DEFAULT_GROUPS)
    assert (answers.owner_agency, answers.business_unit, answers.location) == (
        source.owner_agency, source.business_unit_id, source.location,
    )  # fmt: skip
    assert answers.role is not None and answers.role.value == source.role
    assert answers.routing is not None
    assert answers.routing.funding_source.value == source.routing.funding_source
    assert answers.routing.q4_payment == source.routing.q4_payment
    assert [p.prime_name for p in answers.primes] == sorted(
        source.primes.values_list("prime_name", flat=True)
    )
    team_rows = {(m.person, m.designation) for m in answers.team}
    assert (str(team.official.pk), "Authorized Official") in team_rows
    assert (str(team.lead.pk), None) in team_rows
    assert (str(team.estimator.pk), None) in team_rows  # the source's preparer, a member
    assert not any(m.person == str(team.pricing.pk) for m in answers.team)
    assert not any(m.person == str(team.reviewer.pk) for m in answers.team)  # copying
    assert any("Pricing Approver" in e and "no longer holds" in e for e in answers.left_empty)
    assert any("Second Reviewer" in e and "preparing" in e for e in answers.left_empty)

    new = _copy(team.reviewer, source, "SAMPLE-B84A-B2")
    assert set(new.primes.values_list("prime_name", "scope_offered")) == set(
        source.primes.values_list("prime_name", "scope_offered")
    )
    assert set(new.team.values_list("user_id", "designation")) >= {
        (team.official.pk, "Authorized Official"), (team.reviewer.pk, ""),
    }  # fmt: skip
    assert not new.team.filter(designation__in=["Pricing Approver", "Second Reviewer"]).exists()

    # Unticked groups are not copied; an unknown group is refused.
    bare = copyfrom.copy_answers(team.reviewer, _latest(source), ["risk"])
    assert (bare.routing, bare.team, bare.owner_agency, bare.primes) == (None, (), "", ())
    with pytest.raises(CopyRefused, match="not a copy group"):
        copyfrom.copy_answers(team.reviewer, _latest(source), ["documents"])


def test_b84a_copy_record_is_never_deleted_and_not_its_own_source(team: Team) -> None:
    source = _bid(team, "SAMPLE-B84A-R1")
    new = _copy(team.estimator, source, "SAMPLE-B84A-R2", ("basics",))
    record = BidCopy.objects.get(new_bid=new)
    with pytest.raises(BidDeleteRefused):
        record.delete()
    with pytest.raises(IntegrityError), transaction.atomic():
        BidCopy.objects.create(source_bid=source, source_version=_latest(source),
                               new_bid=source, groups=[], created_by=team.estimator)  # fmt: skip
    assert ChangeLog.objects.filter(
        bid_id=str(new.bid_id), record_type="estimating.BidCopy"
    ).exists()
