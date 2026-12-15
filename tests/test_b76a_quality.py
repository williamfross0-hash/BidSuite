"""B76a: 9.10 supplier quality: quarantine, NCR and dispositions (AT-SQA1). 4A: the Quality
Reviewer approves NCR dispositions. SAMPLE data only."""

from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b20a_estimate import team  # noqa: F401
from test_b26a_workbook import _req
from test_b52a_award import PKG
from test_b53b_closeout import _evidence, _released
from test_b58a_regulatory import _baseline, _verify

from app.core.access import grant_designation
from app.core.contracts import Designation
from app.estimating.models import Bid, RegulatoryCheck
from app.purchasing import closeout, quality
from app.purchasing.models import (
    Disposition,
    FoundAt,
    MaterialMove,
    MoveKind,
    NcrDisposition,
    ReceiptKind,
    Vendor,
)
from app.purchasing.quality import QualityRefused
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _received(people: Team, no: str) -> tuple[Bid, str, str, str]:
    """A released package with one receiving line; returns (bid, recorder, item, receipt)."""
    bid, _releaser, item = _released(people, no)
    other = str(people.manager.pk)
    row = closeout.record_receipt(
        bid.bid_id, PKG, item, ReceiptKind.RECEIVING, by=other,
        evidence_file_id=_evidence(bid, people, "SAMPLE-recv.pdf"),
    )  # fmt: skip
    return bid, other, item, row.receipt_id


def _ncr(bid: Bid, people: Team, by: str, item: str, receipt: str) -> str:
    vendor = Vendor.objects.filter(bid=bid).values_list("vendor_id", flat=True)[0]
    row = quality.open_ncr(
        bid.bid_id, PKG, item, by=by, vendor_id=vendor,
        description="SAMPLE flange face scratched", quantity=Tracked(Decimal(2), Marker.NONE),
        found_at=FoundAt.RECEIVING, evidence_file_id=_evidence(bid, people, "SAMPLE-ncr.jpg"),
        receipt_id=receipt,
    )  # fmt: skip
    assert row.ncr_id == "NCR-0001"
    return row.ncr_id


def test_at_sqa1_nonconformance_and_quarantine(team: Team) -> None:  # noqa: F811
    """AT-SQA1: quarantined material cannot be issued or returned; Use as is on a contract
    that requires customer approval needs that approval recorded."""
    bid, by, item, receipt = _received(team, "SAMPLE-B76A-SQA1")
    quality.quarantine(bid.bid_id, receipt, by=by, reason="SAMPLE damaged in transit")
    assert quality.held(bid.bid_id, receipt)
    for kind in MoveKind:
        with pytest.raises(QualityRefused, match="cannot be issued or returned"):
            quality.move_material(bid.bid_id, receipt, kind, by=by)
    assert not MaterialMove.objects.filter(bid=bid).exists()

    ncr = _ncr(bid, team, by, item, receipt)
    mrb = _evidence(bid, team, "SAMPLE-material-review.pdf")
    with pytest.raises(QualityRefused, match="only a Quality Reviewer"):
        quality.dispose(bid.bid_id, ncr, Disposition.USE_AS_IS, by=by, reason="SAMPLE ok",
                        evidence_file_id=mrb)  # fmt: skip
    grant_designation(team.admin, team.manager, Designation.QUALITY_REVIEWER)
    with pytest.raises(QualityRefused, match="not settled"):
        quality.dispose(bid.bid_id, ncr, Disposition.USE_AS_IS, by=by, reason="SAMPLE ok",
                        evidence_file_id=mrb)  # fmt: skip
    _req(bid, team, "R-QA-1", obligation="SAMPLE customer approves use-as-is dispositions")
    quality.set_customer_need(bid.bid_id, ncr, by=by, req_id="R-QA-1")
    with pytest.raises(QualityRefused, match="approval \\(R-QA-1\\) recorded"):
        quality.dispose(bid.bid_id, ncr, Disposition.USE_AS_IS, by=by, reason="SAMPLE ok",
                        evidence_file_id=mrb)  # fmt: skip
    assert quality.held(bid.bid_id, receipt)

    approval = _evidence(bid, team, "SAMPLE-customer-approval.pdf")
    done = quality.dispose(
        bid.bid_id, ncr, Disposition.USE_AS_IS, by=by, reason="SAMPLE cosmetic only",
        evidence_file_id=mrb, customer_evidence_file_id=approval,
    )  # fmt: skip
    assert (done.designation, str(done.customer_evidence_id)) == ("Quality Reviewer", approval)
    with pytest.raises(QualityRefused, match="already dispositioned"):
        quality.dispose(bid.bid_id, ncr, Disposition.SCRAP, by=by, reason="SAMPLE",
                        evidence_file_id=mrb)  # fmt: skip
    assert not quality.held(bid.bid_id, receipt)
    moved = quality.move_material(bid.bid_id, receipt, MoveKind.ISSUE, by=by)
    assert (moved.move_id, moved.kind) == ("MOV-0001", "Issued")


def test_b76a_rework_needs_no_customer_approval_and_not_required_basis(team: Team) -> None:  # noqa: F811
    bid, by, item, receipt = _received(team, "SAMPLE-B76A-REWORK")
    grant_designation(team.admin, team.manager, Designation.QUALITY_REVIEWER)
    ncr = _ncr(bid, team, by, item, receipt)
    mrb = _evidence(bid, team, "SAMPLE-material-review.pdf")
    with pytest.raises(QualityRefused, match="T1 row that requires"):
        quality.set_customer_need(bid.bid_id, ncr, by=by)
    quality.set_customer_need(bid.bid_id, ncr, by=by, basis="SAMPLE commercial PO, no clause")
    quality.dispose(bid.bid_id, ncr, Disposition.REPAIR, by=by, reason="SAMPLE weld repair",
                    evidence_file_id=mrb)  # fmt: skip
    assert NcrDisposition.objects.get(bid=bid, ncr_id=ncr).customer_evidence_id is None
    with pytest.raises(QualityRefused, match="dispositioned"):
        quality.set_customer_need(bid.bid_id, ncr, by=by, basis="SAMPLE")


def test_b76a_suspect_counterfeit_never_returned_until_decided(team: Team) -> None:  # noqa: F811
    bid, by, item, receipt = _received(team, "SAMPLE-B76A-CFT")
    grant_designation(team.admin, team.manager, Designation.QUALITY_REVIEWER)
    hold = quality.quarantine(bid.bid_id, receipt, by=by, reason="SAMPLE suspect markings",
                              suspect_counterfeit=True)  # fmt: skip
    checks = RegulatoryCheck.objects.filter(pk__in=[hold.clause_check_id, hold.as9100_check_id])
    assert sorted(c.applies for c in checks) == ["Not verified", "Not verified"]
    assert {c.package_item_id for c in checks} == {item}
    ncr = _ncr(bid, team, by, item, receipt)
    quality.dispose(bid.bid_id, ncr, Disposition.SCRAP, by=by, reason="SAMPLE hold for report",
                    evidence_file_id=_evidence(bid, team, "SAMPLE-mrb.pdf"))  # fmt: skip
    with pytest.raises(QualityRefused, match="never returned to the supplier"):
        quality.move_material(bid.bid_id, receipt, MoveKind.RETURN, by=by)
    _baseline(bid, team)
    for check in checks:
        _verify(check, team)
    assert quality.move_material(bid.bid_id, receipt, MoveKind.RETURN, by=by).kind == (
        "Returned to supplier"
    )


def test_b76a_refusals(team: Team) -> None:  # noqa: F811
    bid, by, item, receipt = _received(team, "SAMPLE-B76A-REFUSE")
    with pytest.raises(QualityRefused, match="give the reason"):
        quality.quarantine(bid.bid_id, receipt, by=by, reason=" ")
    with pytest.raises(QualityRefused, match="not a receiving line of this bid"):
        quality.quarantine(bid.bid_id, "RCV-9999", by=by, reason="SAMPLE")
    quality.quarantine(bid.bid_id, receipt, by=by, reason="SAMPLE")
    with pytest.raises(QualityRefused, match="already quarantined"):
        quality.quarantine(bid.bid_id, receipt, by=by, reason="SAMPLE")
    with pytest.raises(QualityRefused, match="not a supplier"):
        quality.open_ncr(
            bid.bid_id, PKG, item, by=by, vendor_id="VEN-9999", description="SAMPLE",
            quantity=Tracked.unknown("SAMPLE not counted"), found_at=FoundAt.IN_PROCESS,
            evidence_file_id=_evidence(bid, team, "SAMPLE-ncr.jpg"),
        )  # fmt: skip
