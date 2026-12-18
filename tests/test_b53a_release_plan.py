"""B53a: PO / subcontract RELEASED with issuance evidence (5.3, 9.8; AT-E11) and the
subcontracting plan goals against committed subcontract dollars (9.4; AT-P19).

AT-E11 walks a SAMPLE bid the real way through bid release (submitted with a receipt),
AWARDED with its notice, the award setup accepted (B49c), Initial Build (start_purchasing,
G-14) and sourcing (quotes, award record, release checklist), then releases one package
with its issuance evidence. SAMPLE data only.
"""

import io
from decimal import Decimal

import pytest
import test_b52a_award
from openpyxl import load_workbook
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401
from test_b42a_purchasing import _takeoff
from test_b49c_handoff import _accepted
from test_b52a_award import PKG
from test_b52b_release import _ready_package, today

from app.estimating import award, reports
from app.estimating.models import Bid, BidCategory, ReportRun
from app.purchasing import subplan
from app.purchasing.contracts import FlowdownApplies, RecipientType
from app.purchasing.flowdowns import add_flowdown, set_applies
from app.purchasing.initialbuild import start_purchasing
from app.purchasing.models import (
    Flowdown,
    GoalBasis,
    PoPackage,
    PoRelease,
    PurchasingWorkbook,
    Vendor,
)
from app.purchasing.release import ReleaseRefused, release, set_ready
from app.purchasing.workbook import _control
from app.rules.contracts import Marker
from app.rules.status import BidStatus, PoStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _real_started(people: Team, no: str) -> tuple[Bid, str, str]:
    """B43 _started, the real way: released, AWARDED, award setup accepted, Initial Build."""
    bid, _version = _accepted(people, no)
    line = _takeoff(bid, people)
    by = str(people.estimator.pk)
    start_purchasing(bid.bid_id, by=by)
    return bid, line.item_id, by


def _ready(people: Team, no: str) -> tuple[Bid, str]:
    """A package moved to READY FOR AUTHORIZED RELEASE (every 9.8 check passes)."""
    bid, by, fld = _ready_package(people, no)
    set_applies(bid.bid_id, fld, FlowdownApplies.YES, by=by, rationale="SAMPLE: applies",
                acceptance_evidence="SAMPLE-ACCEPTANCE-1")  # fmt: skip
    assert set_ready(bid.bid_id, PKG, by=by, today=today()).status == PoStatus.READY.value
    return bid, by


def _pct(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE, source_ref="SAMPLE plan p.3")


def test_at_e11_bid_to_released_po(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setattr(test_b52a_award, "_started", _real_started)
    bid, by = _ready(team, "SAMPLE-WT-1-E11")
    bid.refresh_from_db()
    assert bid.status == BidStatus.AWARDED.value
    setup = award.setup_of(bid)
    assert setup is not None and setup.accepted_at is not None  # G-14 met the real way
    assert setup.award_doc_id == "D-900"  # B49c's linked award document, not the B42a shortcut

    with pytest.raises(ReleaseRefused, match="current file of this bid"):
        release(bid.bid_id, PKG, by=by, evidence_file_id="999999", today=today())
    issued = _file(bid, "SAMPLE-PO-issued.pdf", team.estimator)
    done = release(bid.bid_id, PKG, by=by, evidence_file_id=str(issued.file_id), today=today())
    assert done.status == PoStatus.RELEASED.value
    assert done.issuance_evidence_attachment_id == str(issued.file_id)
    record = PoRelease.objects.get(bid=bid, package_id=PKG)
    assert (record.evidence_id, str(record.created_by_id)) == (issued.file_id, by)
    with pytest.raises(ReleaseRefused, match="not a PO / subcontract transition"):
        release(bid.bid_id, PKG, by=by, evidence_file_id=str(issued.file_id), today=today())


def test_b53a_release_rechecks_g15(team: Team) -> None:  # noqa: F811
    bid, by = _ready(team, "SAMPLE-B53A-G15")
    fld = add_flowdown(bid.bid_id, PKG, "SAMPLE-CLAUSE-2", by=by,
                       recipient_type=RecipientType.SUBCONTRACTOR)  # fmt: skip
    set_applies(bid.bid_id, fld.flowdown_id, FlowdownApplies.YES, by=by,
                rationale="SAMPLE: added after READY")  # fmt: skip
    issued = _file(bid, "SAMPLE-PO-issued.pdf", team.estimator)
    with pytest.raises(ReleaseRefused, match="gate G-15") as refused:
        release(bid.bid_id, PKG, by=by, evidence_file_id=str(issued.file_id), today=today())
    assert any(fld.flowdown_id in c for c in refused.value.checks)
    assert PoPackage.objects.get(bid=bid, package_id=PKG).status == PoStatus.READY.value
    assert not PoRelease.objects.filter(bid=bid).exists()
    assert Flowdown.objects.filter(bid=bid).count() == 2


def test_at_p19_subcontracting_plan(team: Team) -> None:  # noqa: F811
    bid, by = _ready(team, "SAMPLE-B53A-P19")
    book = PurchasingWorkbook.objects.get(bid=bid)
    assert ("Subcontracting plan", "No plan goals recorded") in _control(book, "2026-12-13")

    subplan.set_goal(bid.bid_id, "Small business", _pct("50"), basis=GoalBasis.PERCENT,
                     plan_ref="SAMPLE plan p.3", by=by)  # fmt: skip
    subplan.set_goal(bid.bid_id, "HUBZone small business", _pct("5"), basis=GoalBasis.PERCENT,
                     plan_ref="SAMPLE plan p.3", by=by)  # fmt: skip
    subplan.set_goal(bid.bid_id, "Woman-owned small business", _pct("100000"),
                     basis=GoalBasis.DOLLARS, plan_ref="SAMPLE plan p.4", by=by)  # fmt: skip
    with pytest.raises(subplan.PlanRefused, match="Not applicable"):
        subplan.set_goal(bid.bid_id, "Veteran-owned", Tracked.not_applicable("SAMPLE"),
                         basis=GoalBasis.PERCENT, plan_ref="SAMPLE plan", by=by)  # fmt: skip

    # nothing committed yet (READY, not RELEASED): a percent goal is Unknown, never Met
    before = {r.category: r.result for r in subplan.compare(bid.bid_id)}
    assert before["Small business"] == subplan.UNKNOWN

    vendor = Vendor.objects.get(bid=bid, legal_name="SAMPLE Mech Sub LLC")
    vendor.size_status = "Small business; Woman-owned small business"
    vendor.save()
    issued = _file(bid, "SAMPLE-SUB-issued.pdf", team.estimator)
    release(bid.bid_id, PKG, by=by, evidence_file_id=str(issued.file_id), today=today())

    rows = {r.category: r for r in subplan.compare(bid.bid_id)}
    lines = subplan.committed(bid.bid_id)
    assert len(lines) == 1 and lines[0].amount.value is not None
    assert rows["Small business"].result == subplan.MET
    assert rows["Small business"].achieved.value == Decimal(100)
    assert rows["HUBZone small business"].result == subplan.SHORTFALL
    assert rows["HUBZone small business"].achieved.value == Decimal(0)
    wosb = rows["Woman-owned small business"]
    assert (wosb.result, wosb.committed.value) == (subplan.SHORTFALL, lines[0].amount.value)

    text = dict(r for r in _control(book, "2026-12-13") if len(r) == 2)["Subcontracting plan"]
    assert text.startswith("Shortfall – HUBZone small business: goal 5.00 %, committed 0.00 %")
    assert "Shortfall – Woman-owned small business: goal 100000.00" in text
    assert "Small business:" not in text.replace("owned small business:", "")

    # a committed supplier with no status recorded: a shortfall is Unknown, not shown as met
    vendor.size_status = ""
    vendor.save()
    assert {r.result for r in subplan.compare(bid.bid_id)} == {subplan.UNKNOWN}


def test_b53a_plan_report_with_banner(team: Team) -> None:  # noqa: F811
    bid, by = _ready(team, "SAMPLE-B53A-SP1")
    BidCategory.objects.create(bid=bid, category="CUI", created_by=team.estimator)
    subplan.set_goal(bid.bid_id, "Small business", _pct("40"), basis=GoalBasis.PERCENT,
                     plan_ref="SAMPLE plan p.3", by=by)  # fmt: skip
    row, data, name = reports.run_bid(team.estimator, bid, "SP1", "xlsx", {})
    assert name.startswith("SP1_") and ReportRun.objects.filter(pk=row.pk).exists()
    sheets = load_workbook(io.BytesIO(data)).worksheets
    for ws in sheets:
        for edge in (ws.oddHeader, ws.oddFooter):
            assert edge is not None and edge.center.text == "CUI", ws.title
    cells = [c for r in sheets[0].iter_rows(values_only=True) for c in r if c is not None]
    assert "Small business" in cells and "Unknown" in cells  # nothing committed yet
    _, pdf, _ = reports.run_bid(team.estimator, bid, "SP1", "pdf", {})
    assert pdf.startswith(b"%PDF")
