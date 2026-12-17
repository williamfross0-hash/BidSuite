"""B75b: at-risk purchases before the award setup is accepted (design 9.1, 4D.5 G-14; AT-P27).

AT-P27: before the award setup only an approved at-risk package can be released, within its
cap; at award it converts and check 1 runs; without the award it closes with the cancellation
cost. SAMPLE data only.
"""

from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b42a_purchasing import _takeoff
from test_b45b_costrules import _d
from test_b49a_award import _award_doc, _awarded
from test_b49c_handoff import _records
from test_b52a_award import _formal, _tiers
from test_b52b_release import _window, today
from test_b61b_phases import _submitted

from app.core.contracts import Designation
from app.estimating import award, transitions
from app.estimating.models import AwardArea, AwardObligationKind, Bid, Risk
from app.purchasing import atrisk
from app.purchasing.atrisk import AtRiskRefused
from app.purchasing.contracts import (
    FlowdownApplies,
    PackageKind,
    PurchasingStartRefused,
    RecipientType,
)
from app.purchasing.flowdowns import add_flowdown, set_applies
from app.purchasing.initialbuild import map_items, start_purchasing
from app.purchasing.models import (
    AtRiskItem,
    AtRiskRequest,
    AtRiskStatus,
    CheckMark,
    PoPackage,
    PurchasingItem,
    QualificationKind,
)
from app.purchasing.qualification import add_qualification, need
from app.purchasing.release import ReleaseRefused, release, set_ready
from app.purchasing.releasechecks import ReleaseCheckRefused, Result, checklist, mark
from app.purchasing.selection import select_quote
from app.purchasing.vendors import add_vendor, record_sam_check
from app.rules.contracts import Marker
from app.rules.status import PoStatus
from app.rules.tracked import Tracked, TrackedDate

pytestmark = pytest.mark.django_db
PKG = "PKG-ARP-0001"
AO, PA = Designation.AUTHORIZED_OFFICIAL, Designation.PRICING_APPROVER


def _ids(team: Team) -> tuple[str, str, str, str]:
    return tuple(str(u.pk) for u in (team.estimator, team.official, team.pricing, team.lead))  # type: ignore[return-value]


def _v(row: object, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _ask(
    bid: Bid,
    by: str,
    item: str,
    *,
    cap: Tracked | None = None,
    reason: str = "SAMPLE: long-lead valve, notice to proceed expected",
    cancel: Tracked | None = None,
    restock: Tracked | None = None,
    items: list[str] | None = None,
) -> AtRiskRequest:
    return atrisk.request(
        bid.bid_id,
        by=by,
        item_ids=[item] if items is None else items,
        amount_cap=_d("5000") if cap is None else cap,
        reason=reason,
        cancellation_exposure=_d("300") if cancel is None else cancel,
        restocking_exposure=_d("150") if restock is None else restock,
    )


def _sourced(bid: Bid, item: str, by: str, price: str = "10.00") -> None:
    """The package item sourced: three formal quotes, slot 1 (a listed vendor) Selected."""
    vendor = add_vendor(bid.bid_id, "SAMPLE Mech Sub LLC", use_flag="Use", by=by)
    first = _formal(bid, item, by, 1, "", price, vendor_id=vendor.vendor_id)
    for slot in (2, 3):
        _formal(bid, item, by, slot, f"SAMPLE Bidder {slot}", price)
    select_quote(bid.bid_id, item, first, by=by)


def _checks_ready(team: Team, bid: Bid, by: str, vendor_id: str, pkg: str) -> None:
    """Every 9.8 check but 1, 2, 11 (the at-risk package's own) passes or is Not applicable."""
    _window(team)
    record_sam_check(bid.bid_id, vendor_id, registration="Active", exclusion="None",
                     checked=today() - timedelta(days=2), by=by)  # fmt: skip
    need(bid.bid_id, pkg, QualificationKind.INSURANCE, by=by, basis="Company setting: SAMPLE")
    cert = _file(bid, "SAMPLE-COI.pdf", team.estimator)
    day = TrackedDate(today() - timedelta(days=30), Marker.NONE, source_ref="SAMPLE certificate")
    end = TrackedDate(today() + timedelta(days=300), Marker.NONE, source_ref="SAMPLE certificate")
    add_qualification(bid.bid_id, vendor_id, QualificationKind.INSURANCE, by=by, issued=day,
                      expires=end, evidence_file_id=str(cert.file_id), checked=True)  # fmt: skip
    fld = add_flowdown(bid.bid_id, pkg, "SAMPLE-CLAUSE-1", by=by,
                       recipient_type=RecipientType.SUBCONTRACTOR)  # fmt: skip
    set_applies(bid.bid_id, fld.flowdown_id, FlowdownApplies.YES, by=by, rationale="SAMPLE",
                acceptance_evidence="SAMPLE-ACCEPTANCE-1")  # fmt: skip
    bond = _file(bid, "SAMPLE-BOND.pdf", team.estimator)
    for no, how, who, evidence in (
        (8, CheckMark.CONFIRMED, str(team.pricing.pk), None),
        (9, CheckMark.CONFIRMED, by, str(bond.file_id)),
        (10, CheckMark.NOT_APPLICABLE, by, None),
        (12, CheckMark.NOT_APPLICABLE, by, None),
        (14, CheckMark.NOT_APPLICABLE, by, None),
        (15, CheckMark.NOT_APPLICABLE, by, None),
    ):
        mark(bid.bid_id, pkg, no, how, by=who, reason="SAMPLE reason", evidence_file_id=evidence)


def _accept_setup(bid: Bid, team: Team) -> None:
    """The award setup accepted the B49c way (7.12)."""
    _records(bid, team)
    award.link_award_document(bid, _award_doc(bid, team), by=team.estimator)
    award.set_contract(bid, by=team.lead, contract_number="SAMPLE-C-75B",
                       contract_type="SAMPLE firm fixed", dates={})  # fmt: skip
    diff = award.add_difference(
        bid, by=team.estimator, area=AwardArea.SCOPE, submitted="SAMPLE a", awarded="SAMPLE b",
        owner=team.estimator, price_differs=False,
    )  # fmt: skip
    award.add_obligation(bid, by=team.estimator, kind=AwardObligationKind.PERFORMANCE_BOND,
                         form="SAMPLE bond form",
                         due=TrackedDate(date(2027, 1, 10), Marker.NONE))  # fmt: skip
    award.accept_terms(bid, by=team.lead)
    award.approve_difference(bid, diff.diff_no, by=team.manager, designation="Bid Manager")
    award.accept(bid, by=team.manager)


def _row(bid: Bid, no: int) -> tuple[Result, tuple[str, ...]]:
    row = checklist(bid.bid_id, PKG, today())[no - 1]
    return row.result, row.reasons


def test_at_p27_at_risk_purchase(team: Team) -> None:
    bid = _awarded(team, "SAMPLE-B75B-P27")
    item = _takeoff(bid, team).item_id
    by, official, pricing, lead = _ids(team)
    _tiers(team, bid)  # tier 1 is 0 to 1,000: a cap of 5,000 is above the company tier
    assert not award.state(bid).accepted

    # The request: known cap and exposures, a reason, mappable items.
    unknown = Tracked.unknown("SAMPLE")
    bads: list[Callable[[], object]] = [
        lambda: _ask(bid, by, item, cap=unknown),
        lambda: _ask(bid, by, item, cap=_d("0")),
        lambda: _ask(bid, by, item, cancel=unknown),
        lambda: _ask(bid, by, item, restock=unknown),
        lambda: _ask(bid, by, item, reason=" "),
        lambda: _ask(bid, by, item, items=[]),
        lambda: _ask(bid, by, item, items=["MP-NOPE-0001"]),
    ]
    for bad in bads:
        with pytest.raises(AtRiskRefused):
            bad()
    req = _ask(bid, by, item)
    assert (req.request_id, req.status) == ("ARP-0001", AtRiskStatus.REQUESTED.value)
    risk = Risk.objects.get(bid=bid, risk_id=req.risk_id)  # the T9 risk row
    assert risk.description.startswith("At-risk purchase ARP-0001")
    assert _v(risk, "high").value == Decimal("450") and _v(risk, "low").value is None
    assert AtRiskItem.objects.filter(bid=bid, request_id="ARP-0001", item_id=item).exists()
    with pytest.raises(AtRiskRefused, match="already mapped or in another"):
        _ask(bid, by, item)
    assert not PoPackage.objects.filter(bid=bid).exists()
    with pytest.raises(PurchasingStartRefused, match="G-14"):  # nothing is open yet
        start_purchasing(bid.bid_id, by=by)

    # Approvals: the Authorized Official, and the Pricing Approver above the company tier.
    proof = str(_file(bid, "SAMPLE-at-risk-approval.pdf", team.estimator).file_id)
    with pytest.raises(AtRiskRefused, match="only the bid's Authorized Official"):
        atrisk.approve(bid.bid_id, "ARP-0001", AO, by=lead, evidence_file_id=proof)
    with pytest.raises(AtRiskRefused, match="evidence file"):
        atrisk.approve(bid.bid_id, "ARP-0001", AO, by=official, evidence_file_id="999999")
    atrisk.approve(bid.bid_id, "ARP-0001", AO, by=official, evidence_file_id=proof)
    assert atrisk.approvals(bid.bid_id, "ARP-0001") == [AO.value]
    assert not PoPackage.objects.filter(bid=bid).exists()  # the Pricing Approver is still needed
    with pytest.raises(AtRiskRefused, match="already has"):
        atrisk.approve(bid.bid_id, "ARP-0001", AO, by=official, evidence_file_id=proof)
    approved = atrisk.approve(bid.bid_id, "ARP-0001", PA, by=pricing, evidence_file_id=proof)
    assert (approved.status, approved.package_id) == (AtRiskStatus.APPROVED.value, PKG)

    # The exception to G-14 is the provisional package only: the rest stays closed.
    package = PoPackage.objects.get(bid=bid, package_id=PKG)
    assert (package.kind, package.status) == (PackageKind.PO.value, PoStatus.HOLD.value)
    assert PurchasingItem.objects.get(bid=bid, item_id=item).package_id == PKG
    with pytest.raises(PurchasingStartRefused, match="G-14"):
        start_purchasing(bid.bid_id, by=by)
    with pytest.raises(PurchasingStartRefused, match="G-14"):
        map_items(bid.bid_id, by=by)

    # The 9.8 checklist: checks 1 and 2 Not applicable - at risk, and not to be marked.
    _sourced(bid, item, by)
    vendor_id = add_vendor_id(bid)
    _checks_ready(team, bid, by, vendor_id, PKG)
    assert _row(bid, 1)[0] is Result.NOT_APPLICABLE and "at risk" in _row(bid, 1)[1][0]
    assert _row(bid, 2)[0] is Result.NOT_APPLICABLE
    assert _row(bid, 11)[0] is Result.PASS
    for no in (1, 2):
        with pytest.raises(ReleaseCheckRefused, match="at risk"):
            mark(bid.bid_id, PKG, no, CheckMark.NOT_APPLICABLE, by=by, reason="SAMPLE")
    assert set_ready(bid.bid_id, PKG, by=by, today=today()).status == PoStatus.READY.value
    issued = _file(bid, "SAMPLE-PO-issued.pdf", team.estimator)
    done = release(bid.bid_id, PKG, by=by, evidence_file_id=str(issued.file_id), today=today())
    assert done.status == PoStatus.RELEASED.value  # released before the award setup, within the cap

    # At award: the setup is accepted, the package is normal and checks 1 and 2 run.
    _accept_setup(bid, team)
    assert atrisk.provisional(bid.bid_id, PKG) is None
    assert _row(bid, 1)[0] is Result.NOT_VERIFIED  # check 1 now waits for a person
    assert _row(bid, 2)[0] is Result.FAIL  # and the award record is now required
    converted = atrisk.convert(bid.bid_id, "ARP-0001", by=by)
    assert converted.status == AtRiskStatus.CONVERTED.value
    with pytest.raises(AtRiskRefused, match="only an approved request converts"):
        atrisk.convert(bid.bid_id, "ARP-0001", by=by)


def add_vendor_id(bid: Bid) -> str:
    from app.purchasing.qualification import suppliers  # noqa: PLC0415

    vendor_id = suppliers(bid.bid_id, PKG)[0][1]
    assert vendor_id is not None
    return vendor_id


def test_b75b_release_only_within_the_cap(team: Team) -> None:
    bid = _awarded(team, "SAMPLE-B75B-CAP")
    item = _takeoff(bid, team).item_id
    by, official, _pricing, _lead = _ids(team)
    _tiers(team, bid)
    req = _ask(bid, by, item, cap=_d("20"))  # within tier 1: the Authorized Official alone
    assert atrisk.required(bid, _d("20")) == (AO.value,)
    proof = str(_file(bid, "SAMPLE-at-risk-approval.pdf", team.estimator).file_id)
    atrisk.approve(bid.bid_id, req.request_id, AO, by=official, evidence_file_id=proof)
    _sourced(bid, item, by, price="10.00")  # 4.2 units: the package is worth more than 20
    _checks_ready(team, bid, by, add_vendor_id(bid), PKG)
    with pytest.raises(ReleaseRefused) as refused:
        set_ready(bid.bid_id, PKG, by=by, today=today())
    assert any("At-risk cap" in c and "above" in c for c in refused.value.checks)
    assert PoPackage.objects.get(bid=bid, package_id=PKG).status == PoStatus.HOLD.value


def test_b75b_without_the_award_it_closes_with_the_cost(team: Team) -> None:
    bid, notice = _submitted(team, "SAMPLE-B75B-CLOSE")
    item = _takeoff(bid, team).item_id
    by, official, _pricing, _lead = _ids(team)
    _tiers(team, bid)
    _ask(bid, by, item, cap=_d("20"))
    proof = str(_file(bid, "SAMPLE-at-risk-approval.pdf", team.estimator).file_id)
    atrisk.approve(bid.bid_id, "ARP-0001", AO, by=official, evidence_file_id=proof)

    def close(who: str, cost: Tracked, why: str = "SAMPLE: not awarded") -> AtRiskRequest:
        return atrisk.close(bid.bid_id, "ARP-0001", by=who, cancellation_cost=cost, reason=why,
                            evidence_file_id=proof)  # fmt: skip

    cost = _d("125.50")
    with pytest.raises(AtRiskRefused, match="award does not come"):  # still SUBMITTED
        close(official, cost)
    transitions.record_outcome(
        bid, awarded=False, notice_file_id=str(notice.file_id), by=team.manager
    )
    bid.refresh_from_db()
    with pytest.raises(AtRiskRefused, match="Authorized Official closes"):
        close(by, cost)
    with pytest.raises(AtRiskRefused, match="known amount"):
        close(official, Tracked.unknown("SAMPLE"))
    closed = close(official, cost)
    assert closed.status == AtRiskStatus.CLOSED.value
    assert _v(closed, "cancellation_cost").value == Decimal("125.50")
    assert PoPackage.objects.get(bid=bid, package_id=PKG).status == PoStatus.WITHDRAWN.value
    with pytest.raises(AtRiskRefused, match="only an approved request closes"):
        close(official, cost)
