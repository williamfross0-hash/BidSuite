"""Block B74a: contract changes (7.13), prime closeout (7.12a), retention clock and legal
hold (11.6). Done when: AT-CC1 (test_at_cc1_*), AT-A3 (test_at_a3_*), AT-RET1
(test_at_ret1_*). AT-CC2 and EST-17 are B74b. SAMPLE data only."""

from datetime import UTC, date, datetime, timedelta

import pytest
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: PLC0414
from test_b19a_grids import _file
from test_b26a_workbook import _req
from test_b58a_regulatory import _baseline, _verify

from app.core import retention
from app.core.models import AuditEvent, LegalHold, RetentionClock
from app.estimating import contractchange, primecloseout, regulatory
from app.estimating.contractchange import ChangeRefused
from app.estimating.models import Bid, ContractChange, DeadlineNotice, RegulatoryCheck
from app.estimating.primecloseout import CloseoutRefused
from app.purchasing.models import PoPackage
from app.rules.contracts import Marker
from app.rules.status import BidStatus

pytestmark = pytest.mark.django_db
DUE = datetime(2027, 3, 1, 15, 0, tzinfo=UTC)  # SAMPLE
PAID = date(2027, 6, 30)  # SAMPLE final payment date


def _awarded(team: Team, bid_no: str) -> Bid:
    bid = _bid(team, bid_no)
    bid.status = BidStatus.AWARDED.value  # the 5.3 award itself is B25a's (tested there)
    bid.save()
    return bid


def _check(bid: Bid, team: Team) -> RegulatoryCheck:
    _baseline(bid, team)
    return _verify(regulatory.add_check(bid, "Clause", "SAMPLE 52.000-9", by=team.lead), team)


def test_at_cc1_contract_change_notice_and_legal_hold(team: Team) -> None:
    """AT-CC1: a recorded change shows the clause's notice deadline and notifies the owner;
    Disputed or claim puts the contract on legal hold."""
    bid = _awarded(team, "SAMPLE-B74A-CC1")
    check = _check(bid, team)
    change = contractchange.record_change(
        bid, by=team.estimator, source="Modification", description="SAMPLE SF 30 adds scope",
        owner=team.estimator, notice_check=check, notice_due=DUE,
    )  # fmt: skip
    due, marker, words = contractchange.deadline(change)
    assert (change.change_no, due, marker) == ("CC-0001", DUE, Marker.NONE)
    assert "2027-03-01" in words
    notice = DeadlineNotice.objects.get(bid=bid, event_id="change:CC-0001")
    assert (notice.recipient, notice.due_at) == (team.estimator, DUE)
    assert "CC-0001" in notice.text

    none = contractchange.record_change(  # the clause states no deadline: Unknown, no notice
        bid, by=team.estimator, source="Company-identified", description="SAMPLE",
        owner=team.estimator,
    )  # fmt: skip
    assert (none.notice_due, none.notice_due_m) == (None, "Unknown")
    assert contractchange.deadline(none)[1] is Marker.UNKNOWN
    assert DeadlineNotice.objects.filter(bid=bid).count() == 1

    assert contractchange.run(DUE - timedelta(hours=23))[0].point == "24 hours"
    assert contractchange.run(DUE - timedelta(hours=23)) == []  # once

    with pytest.raises(ChangeRefused, match="Contracts Lead"):
        contractchange.set_status(change, "Disputed or claim", by=team.estimator, reason="SAMPLE")
    assert not LegalHold.objects.exists()
    contractchange.set_status(change, "Notice sent", by=team.estimator)
    contractchange.set_status(change, "Disputed or claim", by=team.lead, reason="SAMPLE claim")
    hold = LegalHold.objects.get(bid_ref=str(bid.bid_id))
    assert (hold.source, hold.released_at) == ("contract_change:CC-0001", None)
    contractchange.set_status(change, "Withdrawn", by=team.lead)
    with pytest.raises(ChangeRefused, match="not reopened"):
        contractchange.set_status(change, "Identified", by=team.lead)
    assert LegalHold.objects.get().released_at is None  # a hold ends only by release

    other = _bid(team, "SAMPLE-B74A-CC1B")  # not awarded
    with pytest.raises(ChangeRefused, match="follow award"):
        contractchange.record_change(
            other, by=team.estimator, source="Modification", description="SAMPLE",
            owner=team.estimator,
        )  # fmt: skip
    assert ContractChange.objects.filter(bid=bid).count() == 2


def test_at_ret1_retention_clock_and_legal_hold(team: Team) -> None:
    """AT-RET1: purge before the clock ends is refused; a legal hold stops the clock until
    released with a reason."""
    ref, lead, admin = "SAMPLE-RET1", str(team.lead.pk), str(team.admin.pk)
    with pytest.raises(retention.RetentionRefused, match="not started"):
        retention.authorize_purge(ref, "SAMPLE file", by=admin, reason="SAMPLE", today=PAID)
    with pytest.raises(retention.RetentionRefused, match="Contracts Lead"):
        retention.start_clock(ref, "FinalPayment", PAID, by=admin, regulatory_years=3)
    retention.start_clock(ref, "FinalPayment", PAID, by=lead, regulatory_years=3)
    ends = retention.end_date(ref, PAID)
    assert ends.ends_on == date(2052, 6, 30)  # the longer: company period 25 years (Q33)
    with pytest.raises(retention.RetentionRefused, match="already started"):
        retention.start_clock(ref, "FinalPayment", PAID, by=lead, regulatory_years=3)

    before = date(2052, 6, 30)
    with pytest.raises(retention.RetentionRefused, match="retained until 2052-06-30"):
        retention.authorize_purge(ref, "SAMPLE file", by=admin, reason="SAMPLE", today=before)
    with pytest.raises(retention.RetentionRefused, match="Administrator"):
        retention.authorize_purge(ref, "SAMPLE file", by=lead, reason="SAMPLE", today=PAID)
    assert AuditEvent.objects.filter(outcome="Refused", detail__record="SAMPLE file").count() == 3

    with pytest.raises(retention.RetentionRefused, match="reason"):
        retention.place_hold(ref, " ", by=lead)
    hold = retention.place_hold(ref, "SAMPLE protest", by=lead)
    assert retention.end_date(ref, before).ends_on is None  # stopped
    with pytest.raises(retention.RetentionRefused, match="legal hold"):
        retention.authorize_purge(
            ref, "SAMPLE file", by=admin, reason="SAMPLE", today=date(2060, 1, 1)
        )
    with pytest.raises(retention.RetentionRefused, match="reason"):
        retention.release_hold(hold.hold_id, "", by=lead)
    retention.release_hold(hold.hold_id, "SAMPLE protest withdrawn", by=lead)
    held = retention.held_days(ref, PAID, date(2060, 1, 1))
    assert retention.end_date(ref, date(2060, 1, 1)).ends_on == date(2052, 6, 30) + timedelta(
        days=held
    )

    late = date(2053, 6, 30)
    retention.authorize_purge(
        ref, "SAMPLE file", by=admin, reason="SAMPLE end of period", today=late
    )
    assert AuditEvent.objects.filter(outcome="Allowed", detail__record="SAMPLE file").exists()

    archive = "SAMPLE-RET1-ARCHIVE"  # no contract: clock at archive, company period only
    retention.start_clock(archive, "Archive", PAID, by=lead)
    assert retention.end_date(archive, PAID).ends_on == date(2052, 6, 30)
    with pytest.raises(retention.RetentionRefused, match="regulatory period"):
        retention.start_clock("SAMPLE-RET1-X", "Archive", PAID, by=lead, regulatory_years=3)
    unknown = "SAMPLE-RET1-UNKNOWN"  # contract, no regulatory_check yet: Unknown, never guessed
    retention.start_clock(unknown, "FinalPayment", PAID, by=lead)
    assert "Unknown" in retention.end_date(unknown, PAID).why
    assert RetentionClock.objects.count() == 3


def test_at_a3_prime_closeout(team: Team) -> None:
    """AT-A3: closeout cannot be approved with an open package; recording the final payment
    date starts the retention clock."""
    bid = _awarded(team, "SAMPLE-B74A-A3")
    _req(bid, team, "R-001")
    _req(bid, team, "R-002")
    with pytest.raises(CloseoutRefused, match="Contracts Lead"):
        primecloseout.open_closeout(bid, by=team.estimator)
    closeout = primecloseout.open_closeout(bid, by=team.lead, req_ids=("R-001", "R-002"))
    assert [r.source_req_id for r in closeout.rows.order_by("row_no")] == ["R-001", "R-002"]
    package = PoPackage.objects.create(bid=bid, package_id="PKG-1", kind="PO", created_by=team.lead)

    with pytest.raises(CloseoutRefused, match="open: SAMPLE obligation R-001.*PKG-1.*not recorded"):
        primecloseout.approve(bid, by=team.lead)
    with pytest.raises(CloseoutRefused, match="Not applicable needs a reason"):
        primecloseout.mark_row(bid, 1, "Not applicable", by=team.lead)
    primecloseout.mark_row(bid, 1, "Passed", by=team.lead)
    primecloseout.mark_row(bid, 2, "Not applicable", by=team.lead, reason="SAMPLE: no patents")

    paid = _file(bid, "SAMPLE-final-payment.pdf", team.lead)
    assert not RetentionClock.objects.exists()
    primecloseout.record_final_payment(bid, PAID, str(paid.file_id), by=team.lead)
    clock = RetentionClock.objects.get(bid_ref=str(bid.bid_id))
    assert (clock.kind, clock.starts_on, clock.regulatory_years) == ("FinalPayment", PAID, None)
    with pytest.raises(CloseoutRefused, match="already recorded"):
        primecloseout.record_final_payment(bid, PAID, str(paid.file_id), by=team.lead)

    with pytest.raises(CloseoutRefused, match="package PKG-1 is HOLD"):  # still open
        primecloseout.approve(bid, by=team.lead)
    package.status = "CLOSED"  # the 9.9 closeout itself is B53a's (tested there)
    package.save()
    done = primecloseout.approve(bid, by=team.lead)
    assert (done.approved_by, done.approved_designation) == (team.lead, "Contracts Lead")
    with pytest.raises(CloseoutRefused, match="already approved"):
        primecloseout.approve(bid, by=team.lead)
