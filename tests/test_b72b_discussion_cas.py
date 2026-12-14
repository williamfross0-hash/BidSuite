"""B72b: the 7.14 discussion log (AT-NP2) and the 7.5b CAS and accounting-system checks in
gate G-16 (AT-CP3, first half). SAMPLE bids, people and records only."""

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone
from test_b18a_steps import Team, _bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b50_cost_proposal import _check, _cost_bid, _elements, _gate, _money, _step_reasons
from test_b58a_regulatory import _t1, _verify
from test_b62b_deadlines import _smtp_on

from app.estimating import costcompliance, costproposal, discussions, regulatory, versions
from app.estimating.acceptance import Outcome
from app.estimating.grids import GridInputError
from app.estimating.models import (
    Bid,
    BidVersion,
    CostProposalCompliance,
    DeadlineNotice,
    DiscussionItem,
    RegulatoryCheck,
)
from app.estimating.release import latest_version

pytestmark = pytest.mark.django_db

NEGOTIATED = "NegotiatedRevision"


def _negotiated(team: Team, bid: Bid) -> BidVersion:
    return versions.new_version(
        bid, NEGOTIATED, by=team.estimator, detail="SAMPLE discussions opened"
    ).version


def test_at_np2_discussion_log(team: Team) -> None:
    """AT-NP2: an evaluation notice on a NegotiatedRevision version has a due date that
    notifies its owner; a final proposal revision is a new bid version."""
    bid = _bid(team, "SAMPLE-NP2")
    _t1(bid, team, "R-001")
    owner = team.lead
    owner.email = "lead@example.test"
    owner.save()
    today = timezone.localdate()
    due = timezone.now().replace(microsecond=0) + timedelta(days=3)
    item = {"kind": "Evaluation notice", "subject": "SAMPLE EN-1 labor rates",
            "received": today, "due_at": due, "owner": owner}  # fmt: skip

    with pytest.raises(GridInputError, match="NegotiatedRevision"):
        discussions.log_item(bid, by=team.estimator, **item)  # type: ignore[arg-type]
    negotiated = _negotiated(team, bid)
    with pytest.raises(GridInputError) as refused:
        discussions.log_item(
            bid, by=team.estimator, **(item | {"owner": team.admin, "kind": "Memo"}),  # type: ignore[arg-type]
            req_ids=["R-999"],
        )  # fmt: skip
    assert set(refused.value.errors) == {"owner", "kind", "req_ids"}
    with pytest.raises(GridInputError, match="bid team"):
        discussions.log_item(bid, by=team.admin, **item)  # type: ignore[arg-type]

    notice = discussions.log_item(bid, by=team.estimator, req_ids=["R-001"], **item)  # type: ignore[arg-type]
    assert (notice.item_id, notice.version_id, notice.req_ids) == (
        "DL-001",
        negotiated.pk,
        ["R-001"],
    )
    assert notice.due_tz == bid.due_tz

    # The due date notifies its owner at the 11.6 points (24 hours, 1 hour), in-app and by
    # email when SMTP is set; a rerun sends nothing twice.
    _smtp_on()
    assert discussions.run(due - timedelta(days=2)) == []
    day = discussions.run(due - timedelta(hours=23))
    assert [(n.event_id, n.point, n.recipient_id) for n in day] == [
        ("DL-001", "24 hours", owner.pk)
    ]
    assert "Evaluation notice DL-001" in day[0].text and day[0].email == "sent"
    assert discussions.run(due - timedelta(hours=22)) == []
    hour = discussions.run(due - timedelta(minutes=30))
    assert [n.point for n in hour] == ["1 hour"]
    assert [m.to for m in mail.outbox] == [["lead@example.test"]] * 2

    # A response stops the notices; it is written once.
    later = discussions.log_item(bid, by=team.estimator, **item)  # type: ignore[arg-type]
    discussions.respond(bid, later.item_id, "SAMPLE answer with revised rates", by=owner)
    assert discussions.run(due - timedelta(hours=23)) == []
    with pytest.raises(GridInputError, match="already recorded"):
        discussions.respond(bid, later.item_id, "SAMPLE again", by=owner)

    # The final proposal revision is a new bid version; the log stays on its version.
    final = discussions.final_revision(bid, by=team.estimator, detail="SAMPLE FPR").version
    assert (final.reason, final.parent_version_id) == ("BAFO", negotiated.pk)
    assert latest_version(bid) == final and final.seq == negotiated.seq + 1
    assert [i.item_id for i in discussions.items(bid, negotiated)] == ["DL-001", "DL-002"]
    assert discussions.items(bid, final) == []
    with pytest.raises(versions.VersionRefused, match="follows a NegotiatedRevision"):
        discussions.final_revision(bid, by=team.estimator, detail="SAMPLE again")
    with pytest.raises(GridInputError, match="NegotiatedRevision"):
        discussions.log_item(bid, by=team.estimator, **item)  # type: ignore[arg-type]
    assert DeadlineNotice.objects.filter(bid=bid).count() == 2
    assert DiscussionItem.objects.filter(bid=bid).count() == 2


def _baseline(bid: Bid, team: Team) -> None:
    regulatory.record_baseline(
        bid, basis="Codified FAR and DFARS", source_ref="SAMPLE section I", by=team.lead
    )


def _verified(bid: Bid, team: Team, citation: str, applies: str) -> RegulatoryCheck:
    check = regulatory.add_check(bid, "Clause", citation, by=team.lead)
    return _verify(check, team, applies=applies)


def test_at_cp3_cas_and_accounting_system(team: Team) -> None:
    """AT-CP3 (first half; the threshold row is B73's): G-16 holds while CAS applicability or
    accounting-system adequacy is Unknown on a cost-type proposal."""
    bid = _cost_bid(team, "SAMPLE-CP3")
    _elements(bid, team, rate=_money("0.15", "SAMPLE forward-pricing basis"))
    costproposal.start(bid, by=team.estimator, cost_type_work=True)
    costproposal.decide_data_requirement(
        bid, "Other data", str(_check(bid, team, "No").check_id), by=team.lead
    )
    unknown = (
        "CAS applicability Unknown: no regulatory_check recorded",
        "Accounting-system adequacy Unknown: no regulatory_check recorded",
    )
    held = _gate(bid)
    assert (held.outcome, held.reasons) == (Outcome.FAILED, unknown)
    assert _step_reasons(bid, 6) == [f"G-16: {r}" for r in unknown]
    assert _step_reasons(bid, 7) == [f"G-16: {r}" for r in unknown]

    # A check that is not verified (no baseline) leaves CAS applicability Unknown.
    unverified = regulatory.add_check(bid, "Clause", "SAMPLE CAS clause", by=team.lead)
    costcompliance.record_cas(bid, str(unverified.check_id), by=team.lead)
    assert _gate(bid).reasons[0].startswith("CAS applicability Unknown: regulatory_check Not")

    _baseline(bid, team)
    cas = _verified(bid, team, "SAMPLE CAS clause (verified)", "Yes")
    with pytest.raises(GridInputError) as refused:
        costcompliance.record_cas(bid, str(cas.check_id), by=team.lead)
    assert set(refused.value.errors) == {"coverage", "disclosure_status"}
    with pytest.raises(GridInputError, match="bid team"):
        costcompliance.record_cas(bid, str(cas.check_id), by=team.admin, coverage="SAMPLE")
    costcompliance.record_cas(
        bid, str(cas.check_id), by=team.lead, coverage="SAMPLE full coverage",
        disclosure_status="SAMPLE statement submitted",
    )  # fmt: skip
    assert _gate(bid).reasons == (unknown[1],)

    system = _verified(bid, team, "SAMPLE accounting-system clause", "Yes")
    with pytest.raises(GridInputError, match="evidence"):
        costcompliance.record_accounting_system(bid, str(system.check_id), by=team.lead)
    costcompliance.record_accounting_system(
        bid, str(system.check_id), by=team.lead, evidence="SAMPLE adequacy letter ref 01"
    )
    done = _gate(bid)
    assert (done.outcome, done.reasons) == (Outcome.NOT_VERIFIED, (costproposal.THRESHOLD_LINE,))
    assert "AT-CP3" in costproposal.THRESHOLD_LINE  # B73a: the row is now recorded
    assert _step_reasons(bid, 6) == [] and _step_reasons(bid, 7) == []

    # A new version copies the record with its checks (G-11); G-16 stays clear.
    new = _negotiated(team, bid)
    copied = CostProposalCompliance.objects.get(proposal__version=new)
    assert copied.cas_check is not None and copied.cas_check.version_id == new.pk
    assert copied.accounting_evidence == "SAMPLE adequacy letter ref 01"
    assert _gate(bid).reasons == (costproposal.THRESHOLD_LINE,)

    # Off cost-type work the two checks are not required (B50's AT-CP1/AT-CP2 path).
    fixed = _cost_bid(team, "SAMPLE-CP3-FIXED")
    _elements(fixed, team, rate=_money("0.15", "SAMPLE forward-pricing basis"))
    costproposal.decide_data_requirement(
        fixed, "Other data", str(_check(fixed, team, "No").check_id), by=team.lead
    )
    assert _gate(fixed).reasons == (costproposal.THRESHOLD_LINE,)
