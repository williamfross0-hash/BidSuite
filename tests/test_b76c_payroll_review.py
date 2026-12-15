"""B76c: 9.9 certified payroll review (AT-E27). A payroll line below the wage decision rate
raises an Exception to the subcontractor; the package cannot close until the final payroll
is received and reviewed. 7.4d wage decisions, 4A Contracts Lead. SAMPLE data only: no real
wage decision, worker, rate or subcontractor."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from test_b18a_steps import Team
from test_b20a_estimate import WAGE, team  # noqa: F401
from test_b52a_award import PKG
from test_b53b_closeout import _evidence, _released
from test_b59b_wage_decisions import _decision

from app.estimating.models import Bid
from app.purchasing import closeout, payrollreview
from app.purchasing.closeout import CloseoutRefused
from app.purchasing.contracts import ExceptionSource, LinkedRecord
from app.purchasing.models import (
    CertifiedPayroll,
    ExceptionLink,
    LineResult,
    NeedKind,
    PayrollReviewLine,
    PurchasingException,
    PurchasingItem,
    Quote,
    ReceiptKind,
    Signed,
)
from app.purchasing.payrollreview import PayrollReviewRefused, WorkerLine
from app.rules.contracts import Marker
from app.rules.status import PoStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _paid(v: str) -> Tracked:
    return Tracked(Decimal(v), Marker.NONE, source_ref="SAMPLE certified payroll")


def _ok(worker: str) -> WorkerLine:
    return WorkerLine(worker, WAGE, _paid("42.00"), _paid("11.00"))


def _payroll(bid: Bid, people: Team, week: date, *, final: bool = False) -> CertifiedPayroll:
    by = str(people.manager.pk)
    name = f"SAMPLE-CPR-{week.isoformat()}.pdf"
    return closeout.add_payroll(bid.bid_id, PKG, week, by=by, owner=by, final=final,
                                file_id=_evidence(bid, people, name))  # fmt: skip


def _ready_to_close(bid: Bid, people: Team, item: str) -> None:
    by = str(people.manager.pk)
    accepted = _evidence(bid, people, "SAMPLE-accept.pdf")
    closeout.record_receipt(bid.bid_id, PKG, item, ReceiptKind.ACCEPTANCE, by=by,
                            evidence_file_id=accepted)  # fmt: skip
    closeout.set_need(bid.bid_id, PKG, NeedKind.WAIVER, by=by, required=False,
                      basis="SAMPLE: no lien waivers on this subcontract")  # fmt: skip
    closeout.set_need(bid.bid_id, PKG, NeedKind.PAYROLL, by=by, required=True,
                      basis="SAMPLE prevailing-wage work")  # fmt: skip


def test_at_e27_certified_payroll_review(team: Team) -> None:  # noqa: F811
    bid, releaser, item = _released(team, "SAMPLE-B76C-CPR")
    _decision(bid, team)  # SAMPLE-WD-0001 / Mod 0, WAGE at 42 + 11, Governing
    _ready_to_close(bid, team, item)
    by = str(team.manager.pk)
    today = timezone.localdate()
    due = today + timedelta(days=7)
    signature = _evidence(bid, team, "SAMPLE-signed-statement.pdf")
    quote = PurchasingItem.objects.get(pk=(bid.bid_id, item)).selected_quote_id
    vendor = Quote.objects.get(bid=bid, quote_id=quote).vendor_id

    # a weekly payroll: one line at the decision, one rate below it, one fringe Unknown,
    # an apprentice with program evidence not yet verified
    week = _payroll(bid, team, date(2026, 12, 4))
    lines = [
        _ok("SAMPLE Worker A"),
        WorkerLine("SAMPLE Worker B", WAGE, _paid("40.50"), _paid("11.00")),
        WorkerLine("SAMPLE Worker C", WAGE, _paid("45.00"), Tracked.unknown("SAMPLE: blank")),
        WorkerLine("SAMPLE Worker D", WAGE, _paid("25.00"), _paid("5.00"), apprentice=True,
                   program="SAMPLE apprenticeship program registration (contract clause)"),
    ]  # fmt: skip
    with pytest.raises(PayrollReviewRefused, match="due date"):
        payrollreview.review_payroll(
            bid.bid_id, week.payroll_id, by=by, lines=lines, signed=Signed.YES,
            signed_evidence_file_id=signature,
        )  # fmt: skip
    review = payrollreview.review_payroll(
        bid.bid_id, week.payroll_id, by=by, lines=lines, signed=Signed.YES,
        signed_evidence_file_id=signature, due=due,
    )  # fmt: skip
    rows = payrollreview.review_lines(bid.bid_id, review.review_id)
    assert [r.result for r in rows] == [
        LineResult.PASSED.value,
        LineResult.FAILED.value,
        LineResult.FAILED.value,
        LineResult.NOT_VERIFIED.value,
    ]
    assert "rate paid 40.50 is below the decision's 42.00" in rows[1].reasons
    assert rows[2].reasons == "fringe paid is Unknown"  # Unknown is never "at or above"
    assert rows[3].program_check is not None and "program evidence Not verified" in rows[3].reasons
    assert rows[0].decision is not None and rows[0].decision.identifier == "SAMPLE-WD-0001"

    # each failed line raised an Exception to the subcontractor with the due date
    raised = [PurchasingException.objects.get(bid=bid, issue_id=r.issue_id) for r in rows[1:3]]
    for exc in raised:
        assert exc.source_kind == ExceptionSource.NEW.value
        assert exc.description.startswith(f"Certified payroll {week.payroll_id}")
        assert f"({vendor}): correct the payroll and resubmit; due {due.isoformat()}" in (
            exc.action_needed
        )
        links = set(ExceptionLink.objects.filter(bid=bid, issue_id=exc.issue_id).values_list(
            "record_type", "record_id"))  # fmt: skip
        assert links == {(LinkedRecord.PACKAGE.value, PKG), (LinkedRecord.VENDOR.value, vendor)}
    assert rows[0].issue_id is None and rows[3].issue_id is None
    assert not payrollreview.reviewed(bid.bid_id, week.payroll_id)  # apprentice Not verified

    # the Contracts Lead, and only the Contracts Lead, records whether payment is withheld
    with pytest.raises(PayrollReviewRefused, match="Contracts Lead"):
        payrollreview.record_withholding(bid.bid_id, review.review_id, by=by, withheld=True,
                                         reason="SAMPLE")  # fmt: skip
    lead = str(team.lead.pk)
    with pytest.raises(PayrollReviewRefused, match="reason"):
        payrollreview.record_withholding(bid.bid_id, review.review_id, by=lead, withheld=True,
                                         reason=" ")  # fmt: skip
    held = payrollreview.record_withholding(
        bid.bid_id, review.review_id, by=lead, withheld=True,
        reason="SAMPLE: underpayment open until restitution is shown",
    )  # fmt: skip
    assert held.withholding_id == "WHP-0001" and held.designation == "Contracts Lead"
    assert payrollreview.withholding(bid.bid_id, review.review_id) == held

    # the package cannot close until the final payroll is received and reviewed
    final = closeout.add_payroll(bid.bid_id, PKG, date(2026, 12, 11), by=by, owner=by,
                                 final=True)  # fmt: skip
    with pytest.raises(PayrollReviewRefused, match="only a Received one"):
        payrollreview.review_payroll(bid.bid_id, final.payroll_id, by=by, lines=[],
                                     signed=Signed.NO, due=due)  # fmt: skip
    closeout.receive_payroll(bid.bid_id, final.payroll_id, by=by,
                             file_id=_evidence(bid, team, "SAMPLE-CPR-final.pdf"))  # fmt: skip
    not_reviewed = f"Final certified payroll: {final.payroll_id} received but not reviewed"
    assert closeout.problems(bid.bid_id, PKG) == [not_reviewed]
    with pytest.raises(CloseoutRefused) as refused:
        closeout.close_package(bid.bid_id, PKG, by=releaser)
    assert refused.value.reasons == [not_reviewed]

    unsigned = payrollreview.review_payroll(
        bid.bid_id, final.payroll_id, by=by, lines=[_ok("SAMPLE Worker A")], signed=Signed.NO,
        due=due,
    )  # fmt: skip
    assert unsigned.issue_id is not None  # an unsigned payroll raises its Exception too
    assert closeout.problems(bid.bid_id, PKG) == [not_reviewed]

    payrollreview.review_payroll(
        bid.bid_id, final.payroll_id, by=by, lines=[_ok("SAMPLE Worker A")], signed=Signed.YES,
        signed_evidence_file_id=signature,
    )  # fmt: skip
    assert payrollreview.reviewed(bid.bid_id, final.payroll_id)
    assert closeout.problems(bid.bid_id, PKG) == []
    assert closeout.close_package(bid.bid_id, PKG, by=releaser).status == PoStatus.CLOSED.value


def test_b76c_decision_mapping_and_refusals(team: Team) -> None:  # noqa: F811
    bid, _, _ = _released(team, "SAMPLE-B76C-MAP")
    by = str(team.manager.pk)
    week = _payroll(bid, team, date(2026, 12, 4))
    signature = _evidence(bid, team, "SAMPLE-signed.pdf")
    due = timezone.localdate()

    # no Governing decision yet: the bid's data is missing, so the line is Not verified
    review = payrollreview.review_payroll(bid.bid_id, week.payroll_id, by=by,
                                          lines=[_ok("SAMPLE Worker A")], signed=Signed.YES,
                                          signed_evidence_file_id=signature)  # fmt: skip
    row = PayrollReviewLine.objects.get(bid=bid, review_id=review.review_id, line_no=1)
    assert row.result == LineResult.NOT_VERIFIED.value and "no Governing" in row.reasons

    _decision(bid, team)
    lines = [
        WorkerLine("SAMPLE Worker E", "SAMPLE Boilermaker", _paid("50"), _paid("20")),
        WorkerLine("SAMPLE Worker F", WAGE, _paid("50"), _paid("20"),
                   decision="SAMPLE-WD-9 / Mod 0"),
    ]  # fmt: skip
    review = payrollreview.review_payroll(bid.bid_id, week.payroll_id, by=by, lines=lines,
                                          signed=Signed.YES, signed_evidence_file_id=signature,
                                          due=due)  # fmt: skip
    rows = payrollreview.review_lines(bid.bid_id, review.review_id)
    assert [r.result for r in rows] == [LineResult.FAILED.value] * 2
    assert rows[0].reasons == "classification SAMPLE Boilermaker not in SAMPLE-WD-0001 / Mod 0"
    assert rows[1].reasons == "SAMPLE-WD-9 / Mod 0 is not a Governing wage decision"
    assert payrollreview.reviewed(bid.bid_id, week.payroll_id)  # failed, but reviewed

    with pytest.raises(PayrollReviewRefused, match="program evidence"):
        payrollreview.review_payroll(bid.bid_id, week.payroll_id, by=by, signed=Signed.YES,
                                     signed_evidence_file_id=signature, lines=[WorkerLine(
                                         "SAMPLE Worker G", WAGE, _paid("1"), _paid("1"),
                                         apprentice=True)])  # fmt: skip
    with pytest.raises(PayrollReviewRefused, match="never Not applicable"):
        payrollreview.review_payroll(bid.bid_id, week.payroll_id, by=by, signed=Signed.YES,
                                     signed_evidence_file_id=signature, lines=[WorkerLine(
                                         "SAMPLE Worker H", WAGE, _paid("1"),
                                         Tracked.not_applicable("SAMPLE"))])  # fmt: skip
    with pytest.raises(CloseoutRefused, match="current file"):
        payrollreview.review_payroll(bid.bid_id, week.payroll_id, by=by, lines=[],
                                     signed=Signed.YES)  # fmt: skip
    passed = payrollreview.review_payroll(bid.bid_id, week.payroll_id, by=by,
                                          lines=[_ok("SAMPLE Worker A")], signed=Signed.YES,
                                          signed_evidence_file_id=signature)  # fmt: skip
    with pytest.raises(PayrollReviewRefused, match="raised no Exception"):
        payrollreview.record_withholding(bid.bid_id, passed.review_id, by=str(team.lead.pk),
                                         withheld=False, reason="SAMPLE")  # fmt: skip
