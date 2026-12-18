"""B71b: limitations on subcontracting at release (design 7.4f, 9.8 check 13, G-18; AT-LOS2;
SAMPLE data only).

The SAMPLE package is B52b's `_ready_package` (PO-SAMPLE-52, Subcontract, Selected supplier
"SAMPLE Mech Sub LLC") with its flowdown accepted, so check 13 is the only one that can hold it.
The awarded price is the 7.12 contract sum: T10 Base lines added with B49c's `_t10`.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401
from test_b26a_workbook import _req
from test_b49c_handoff import _money, _t10
from test_b52a_award import PKG
from test_b52b_release import _ready_package, _row, today
from test_b71a_los import CLAUSE, _evidence

from app.estimating import los, sov
from app.estimating.models import Bid, ComplianceReq
from app.purchasing import losrelease, subplan
from app.purchasing.contracts import FlowdownApplies
from app.purchasing.flowdowns import set_applies
from app.purchasing.models import CheckMark, PoPackage, PurchasingWorkbook, Vendor
from app.purchasing.release import ReleaseRefused, release, set_ready
from app.purchasing.releasechecks import ReleaseCheckRefused, Result, mark
from app.purchasing.workbook import _control
from app.rules.status import PoStatus

pytestmark = pytest.mark.django_db
SUB = "SAMPLE Mech Sub LLC"  # B52a's Selected supplier (Vendors legal name)
LINE = "Limitations on subcontracting"


def _line(bid: Bid) -> str:
    book = PurchasingWorkbook.objects.get(bid=bid)
    return dict(r for r in _control(book, "2026-12-14") if len(r) == 2)[LINE]


def _status(bid: Bid) -> str:
    return str(PoPackage.objects.get(bid=bid, package_id=PKG).status)


def test_at_los2_limitations_on_subcontracting_at_release(team: Team) -> None:  # noqa: F811
    bid, by, fld = _ready_package(team, "SAMPLE-B71B-LOS2")
    set_applies(bid.bid_id, fld, FlowdownApplies.YES, by=by, rationale="SAMPLE: applies",
                acceptance_evidence="SAMPLE-ACCEPTANCE-1")  # fmt: skip
    # no LOS clause: check 13 passes with no mark, and the control block says so
    assert _row(bid, 13) == (Result.PASS, ())
    assert _line(bid) == "No limitations-on-subcontracting clause"

    _req(bid, team, "R-LOS", obligation=CLAUSE)
    result, reasons = _row(bid, 13)
    assert result is Result.NOT_VERIFIED and "record the LOS category and cap" in reasons[0]
    los.record_los(bid, by=team.estimator, los_category="Services", req_id="R-LOS")
    result, reasons = _row(bid, 13)
    assert result is Result.NOT_VERIFIED  # cap Not verified, status and contract sum Unknown
    assert any("cap 50.00% (Not verified)" in r for r in reasons)
    assert any(f"{SUB} ({PKG}" in r and "status is Unknown" in r for r in reasons)
    assert any("no Base line" in r for r in reasons)
    for how in (CheckMark.CONFIRMED, CheckMark.NOT_APPLICABLE):  # worked out, never marked
        with pytest.raises(ReleaseCheckRefused, match="worked out"):
            mark(bid.bid_id, PKG, 13, how, by=by, reason="SAMPLE")

    los.verify_cap(bid, by=team.estimator, cap=Decimal("0.50"), rationale="SAMPLE clause text")
    los.record_status(bid, SUB, "No", by=team.estimator,
                      evidence_id=_evidence(bid, team, "SAMPLE-size.pdf"))  # fmt: skip
    amount = subplan.package_lines(bid.bid_id, [PKG])[0].amount.value
    assert amount is not None
    version = sov.awarded_version(bid)
    _t10(version, "0001", _money(str(amount)), team.estimator)  # contract sum = the quote

    # releasing would take the committed share to 100 % of the contract sum: check 13 fails
    result, reasons = _row(bid, 13)
    assert (result, reasons) == (
        Result.FAIL, ("committed share 100.00% would be over the cap 50.00%",)
    )  # fmt: skip
    with pytest.raises(ReleaseRefused, match="gate G-15") as refused:
        set_ready(bid.bid_id, PKG, by=by, today=today())
    assert [c[:9] for c in refused.value.checks] == ["Check 13 "]
    assert _status(bid) == PoStatus.HOLD.value
    # nothing committed yet: the control block shows the share against the cap
    assert _line(bid) == "Services: committed share 0.00% against the cap 50.00%"

    _t10(version, "0002", _money(str(amount * 3)), team.estimator)  # share 25 %
    assert _row(bid, 13) == (Result.PASS, ())
    assert set_ready(bid.bid_id, PKG, by=by, today=today()).status == PoStatus.READY.value

    # the cap is re-tested at release: a lower cap refuses the release
    los.verify_cap(bid, by=team.estimator, cap=Decimal("0.10"), rationale="SAMPLE re-check")
    issued = _file(bid, "SAMPLE-SUB-issued.pdf", team.estimator).file_id
    with pytest.raises(ReleaseRefused, match="gate G-15") as refused:
        release(bid.bid_id, PKG, by=by, evidence_file_id=str(issued), today=today())
    assert refused.value.checks == [
        "Check 13 Limitations-on-subcontracting share within the cap: Fail "
        "(committed share 25.00% would be over the cap 10.00%)"
    ]
    assert _status(bid) == PoStatus.READY.value

    los.verify_cap(bid, by=team.estimator, cap=Decimal("0.50"), rationale="SAMPLE clause text")
    release(bid.bid_id, PKG, by=by, evidence_file_id=str(issued), today=today())
    assert _status(bid) == PoStatus.RELEASED.value
    assert _line(bid) == "Services: committed share 25.00% against the cap 50.00%"
    share = losrelease.committed_share(bid.bid_id)
    assert (share.paid.value, share.base.value) == (amount, amount * 4)


def test_b71b_status_by_vendor_names(team: Team) -> None:  # noqa: F811
    """The supplier's status is read under any of its Vendors names; disagreement = Unknown;
    an Inapplicable clause row makes check 13 pass."""
    bid, _by, _fld = _ready_package(team, "SAMPLE-B71B-NAMES")
    _req(bid, team, "R-LOS", obligation=CLAUSE)
    los.record_los(bid, by=team.estimator, los_category="Services", req_id="R-LOS")
    los.verify_cap(bid, by=team.estimator, cap=Decimal("0.50"), rationale="SAMPLE clause text")
    _t10(sov.awarded_version(bid), "0001", _money("1000000.00"), team.estimator)
    row = Vendor.objects.get(bid=bid, legal_name=SUB)
    row.trading_names = "SAMPLE Mech Sub Trading\n"
    row.save()
    los.record_status(bid, "SAMPLE Mech Sub Trading", "Yes", by=team.estimator,
                      evidence_id=_evidence(bid, team, "SAMPLE-ss.pdf"))  # fmt: skip
    assert _row(bid, 13) == (Result.PASS, ())  # similarly situated: nothing counted
    assert losrelease.committed_share(bid.bid_id, PKG).paid.marker.value == "Known zero"

    los.record_status(bid, SUB, "No", by=team.estimator,
                      evidence_id=_evidence(bid, team, "SAMPLE-no.pdf"))  # fmt: skip
    result, reasons = _row(bid, 13)  # the two names disagree
    assert result is Result.NOT_VERIFIED and any("status is Unknown" in r for r in reasons)

    req = ComplianceReq.objects.get(bid=bid, req_id="R-LOS")
    req.applicability, req.rationale = "Inapplicable", "SAMPLE not a set-aside"
    req.reviewer, req.review_date = team.lead, today()
    req.save()
    assert _row(bid, 13) == (Result.PASS, ())
    assert _line(bid) == "Not applicable – T1 row R-LOS is Inapplicable"
