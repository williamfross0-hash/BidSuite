"""B53b1: 9.9 after-release records and the package closeout rule; 9.8 "the person who
releases a package cannot record receipt for it". SAMPLE data only."""

from datetime import date

import pytest
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401
from test_b52a_award import PKG
from test_b52b_release import today
from test_b53a_release_plan import _ready

from app.estimating.models import Bid
from app.purchasing import closeout, payrollreview
from app.purchasing.closeout import CloseoutRefused
from app.purchasing.models import (
    LineReceipt,
    NeedKind,
    PayrollStatus,
    PoPackage,
    PurchasingItem,
    ReceiptKind,
    Signed,
    WaiverKind,
)
from app.purchasing.release import release
from app.rules.status import PoStatus

pytestmark = pytest.mark.django_db


def _released(people: Team, no: str) -> tuple[Bid, str, str]:
    """B53a _ready + release by the estimator; returns (bid, releaser, the package's line)."""
    bid, by = _ready(people, no)
    issued = _file(bid, "SAMPLE-PO-issued.pdf", people.estimator)
    release(bid.bid_id, PKG, by=by, evidence_file_id=str(issued.file_id), today=today())
    line = PurchasingItem.objects.filter(bid=bid, package_id=PKG).values_list("item_id", flat=True)
    assert len(line) == 1
    return bid, by, line[0]


def _evidence(bid: Bid, people: Team, name: str) -> str:
    return str(_file(bid, name, people.manager).file_id)


def test_b53b_receipt_separation(team: Team) -> None:  # noqa: F811
    bid, releaser, item = _released(team, "SAMPLE-B53B-SEP")
    doc = _evidence(bid, team, "SAMPLE-receiving-report.pdf")
    with pytest.raises(CloseoutRefused, match="released a package cannot record receipt"):
        closeout.record_receipt(
            bid.bid_id, PKG, item, ReceiptKind.RECEIVING, by=releaser, evidence_file_id=doc
        )
    with pytest.raises(CloseoutRefused, match="released a package cannot record receipt"):
        closeout.record_receipt(
            bid.bid_id, PKG, item, ReceiptKind.ACCEPTANCE, by=releaser, evidence_file_id=doc
        )
    assert not LineReceipt.objects.filter(bid=bid).exists()

    other = str(team.manager.pk)
    row = closeout.record_receipt(
        bid.bid_id,
        PKG,
        item,
        ReceiptKind.RECEIVING,
        by=other,
        evidence_file_id=doc,
        note="SAMPLE 4 EA received",
    )
    assert (row.receipt_id, str(row.created_by_id)) == ("RCV-0001", other)
    with pytest.raises(CloseoutRefused, match="current file of this bid"):
        closeout.record_receipt(
            bid.bid_id, PKG, item, ReceiptKind.INSPECTION, by=other, evidence_file_id="999999"
        )
    with pytest.raises(CloseoutRefused, match="not a line of"):
        closeout.record_receipt(
            bid.bid_id,
            PKG,
            "SAMPLE-NOT-A-LINE",
            ReceiptKind.INSPECTION,
            by=other,
            evidence_file_id=doc,
        )
    assert [ln.closed for ln in closeout.lines(bid.bid_id, PKG)] == [False]


def test_b53b_receipt_needs_released_package(team: Team) -> None:  # noqa: F811
    bid, _by = _ready(team, "SAMPLE-B53B-READY")
    item = PurchasingItem.objects.filter(bid=bid, package_id=PKG).values_list("item_id", flat=True)[
        0
    ]
    doc = _evidence(bid, team, "SAMPLE-receiving-report.pdf")
    with pytest.raises(CloseoutRefused, match="records are kept while RELEASED"):
        closeout.record_receipt(
            bid.bid_id,
            PKG,
            item,
            ReceiptKind.RECEIVING,
            by=str(team.manager.pk),
            evidence_file_id=doc,
        )


def test_b53b_package_closeout(team: Team) -> None:  # noqa: F811
    bid, releaser, item = _released(team, "SAMPLE-B53B-CLOSE")
    other = str(team.manager.pk)

    with pytest.raises(CloseoutRefused) as refused:
        closeout.close_package(bid.bid_id, PKG, by=other)
    assert refused.value.reasons == [
        f"line {item} is not closed (no acceptance evidence)",
        "Final lien waiver or release: whether it is required is not settled",
        "Final certified payroll: whether it is required is not settled",
    ]
    with pytest.raises(CloseoutRefused, match="with its basis"):
        closeout.set_need(bid.bid_id, PKG, NeedKind.WAIVER, by=other, required=True, basis=" ")
    closeout.set_need(
        bid.bid_id,
        PKG,
        NeedKind.WAIVER,
        by=other,
        required=True,
        basis="SAMPLE subcontract clause 12 (lien releases)",
    )
    closeout.set_need(
        bid.bid_id,
        PKG,
        NeedKind.PAYROLL,
        by=other,
        required=True,
        basis="SAMPLE prevailing-wage work",
    )

    # receiving alone does not close a line; acceptance evidence does (9.6)
    closeout.record_receipt(
        bid.bid_id,
        PKG,
        item,
        ReceiptKind.RECEIVING,
        by=other,
        evidence_file_id=_evidence(bid, team, "SAMPLE-recv.pdf"),
    )
    assert f"line {item} is not closed (no acceptance evidence)" in closeout.problems(
        bid.bid_id, PKG
    )
    closeout.record_receipt(
        bid.bid_id,
        PKG,
        item,
        ReceiptKind.ACCEPTANCE,
        by=other,
        evidence_file_id=_evidence(bid, team, "SAMPLE-WAWF-RR.pdf"),
    )
    assert closeout.lines(bid.bid_id, PKG)[0].closed

    # a partial waiver and a weekly payroll are not the final ones
    closeout.add_waiver(
        bid.bid_id,
        PKG,
        WaiverKind.WAIVER,
        by=other,
        evidence_file_id=_evidence(bid, team, "SAMPLE-partial-waiver.pdf"),
    )
    closeout.add_payroll(
        bid.bid_id,
        PKG,
        date(2026, 12, 4),
        by=other,
        owner=other,
        file_id=_evidence(bid, team, "SAMPLE-CPR-wk1.pdf"),
    )
    final_pay = closeout.add_payroll(
        bid.bid_id, PKG, date(2026, 12, 11), by=other, owner=other, final=True
    )
    assert final_pay.status == PayrollStatus.EXPECTED.value
    with pytest.raises(CloseoutRefused, match="already has a payroll"):
        closeout.add_payroll(bid.bid_id, PKG, date(2026, 12, 11), by=other, owner=other)
    with pytest.raises(CloseoutRefused) as refused:
        closeout.close_package(bid.bid_id, PKG, by=other)
    assert refused.value.reasons == [
        "Final lien waiver or release: required (SAMPLE subcontract clause 12 (lien releases))"
        " and not on file",
        "Final certified payroll: required (SAMPLE prevailing-wage work) and not on file",
    ]
    closeout.add_waiver(
        bid.bid_id,
        PKG,
        WaiverKind.RELEASE,
        by=other,
        final=True,
        evidence_file_id=_evidence(bid, team, "SAMPLE-final-release.pdf"),
    )
    closeout.receive_payroll(
        bid.bid_id,
        final_pay.payroll_id,
        by=other,
        file_id=_evidence(bid, team, "SAMPLE-CPR-final.pdf"),
    )
    # B76c (9.9, AT-E27): the final payroll is also reviewed (no covered work that week)
    assert closeout.problems(bid.bid_id, PKG) == [
        f"Final certified payroll: {final_pay.payroll_id} received but not reviewed"
    ]
    signature = _evidence(bid, team, "SAMPLE-sig.pdf")
    payrollreview.review_payroll(bid.bid_id, final_pay.payroll_id, by=other, lines=[],
                                 signed=Signed.YES, signed_evidence_file_id=signature)  # fmt: skip
    assert closeout.problems(bid.bid_id, PKG) == []

    done = closeout.close_package(bid.bid_id, PKG, by=releaser)
    assert done.status == PoStatus.CLOSED.value
    assert PoPackage.objects.get(bid=bid, package_id=PKG).status == PoStatus.CLOSED.value
    with pytest.raises(CloseoutRefused, match="CLOSED"):
        closeout.add_waiver(
            bid.bid_id,
            PKG,
            WaiverKind.WAIVER,
            by=other,
            evidence_file_id=_evidence(bid, team, "SAMPLE-late.pdf"),
        )
    with pytest.raises(CloseoutRefused, match="not a PO / subcontract transition"):
        closeout.close_package(bid.bid_id, PKG, by=other)


def test_b53b_closeout_when_not_required(team: Team) -> None:  # noqa: F811
    bid, _releaser, item = _released(team, "SAMPLE-B53B-NOTREQ")
    other = str(team.manager.pk)
    for kind in NeedKind:
        closeout.set_need(
            bid.bid_id,
            PKG,
            kind,
            by=other,
            required=False,
            basis="SAMPLE: materials PO, no lien or wage clause",
        )
    closeout.record_receipt(
        bid.bid_id,
        PKG,
        item,
        ReceiptKind.ACCEPTANCE,
        by=other,
        evidence_file_id=_evidence(bid, team, "SAMPLE-accept.pdf"),
    )
    assert closeout.close_package(bid.bid_id, PKG, by=other).status == PoStatus.CLOSED.value
