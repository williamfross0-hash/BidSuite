"""Block B84b: start a new bid from a past bid, second part (design 7.3c, 4D.2, 4D.5): the
scope structure, estimate structure, wording and risk prompts groups. SAMPLE data only."""

from datetime import date
from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import WAGE, _calc, _item, _na
from test_b20a_estimate import team as team
from test_b21a_markups import _priced_bid
from test_b21b_risks import _risk
from test_b22_quotes import _quote
from test_b62b_deadlines import _event
from test_b84a_copy import _copy, _footprint, _latest

from app.core.models import Item, ItemOrigin
from app.estimating import copygroups, evaluation, scope, scopeterms, wagedecisions
from app.estimating.copyfrom import DEFAULT_GROUPS
from app.estimating.estimate import save_line
from app.estimating.models import (
    COPY_GROUPS,
    Allowance,
    Bid,
    CalendarEvent,
    CopiedRow,
    EstimateLine,
    Exclusion,
    Markup,
    Qualification,
    QuoteLevel,
    Risk,
    RiskItem,
    ScopeAssignment,
    SubInvitation,
    TradePackage,
    WageDecision,
)
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db

ITEMS = {"MP-EST-0001": "MP-0001", "MP-EST-0002": "MP-0002", "03-0007": "03-0001"}


def _t(row: object, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _source(team: Team, bid_no: str) -> Bid:
    """A SAMPLE past bid holding every group plus what 7.3c never copies."""
    bid = _priced_bid(team, bid_no)  # T5 MP-EST-0001 (qty 120 LF), T6 MK-001 Fixed, MK-002 Fee %
    by = team.estimator
    texts = {"description": "SAMPLE 2in steel pipe", "cost_code": "SAMPLE 23-21",
             "crew_id": "SAMPLE C-2", "prod_basis": "SAMPLE crew history"}  # fmt: skip
    save_line(bid, "MP-EST-0001", _calc(equip_hours=_na("SAMPLE"), texts=texts), by=by)
    _item(bid, team, "MP-EST-0002")
    _item(bid, team, "03-0007")
    scope.add_package(bid, "P-23", "SAMPLE HVAC piping", by=by, performer="Subcontract",
                      make_or_buy_basis="SAMPLE: no crew available")  # fmt: skip
    scope.add_exclusion(bid, "EX-1", "SAMPLE insulation", "SAMPLE by others", "SAMPLE owner",
                        by=by, item_id="MP-EST-0002")  # fmt: skip
    amount = Tracked(Decimal(2500), Marker.NONE, source_ref="SAMPLE")
    scope.add_allowance(bid, "AL-1", "SAMPLE controls", "SAMPLE basis", "SAMPLE owner", amount,
                        by=by)  # fmt: skip
    scope.assign(bid, "MP-EST-0001", "Subcontract", by=by, package_id="P-23", basis="SAMPLE")
    scope.assign(bid, "MP-EST-0002", "Excluded", by=by, exclusion_id="EX-1")
    scope.assign(bid, "03-0007", "Allowance", by=by, allowance_id="AL-1")
    scopeterms.add_qualification(bid, "Q-1", "Clarification", "SAMPLE clarification", by=by)
    scopeterms.add_qualification(bid, "Q-2", "Assumption", "SAMPLE assumption", by=by)
    SubInvitation.objects.create(bid=bid, invitation_id="INV-1", package="P-23",
                                 vendor="SAMPLE Mech Supply", invited_on=date(2026, 11, 10),
                                 method="Email", contact="SAMPLE contact",
                                 created_by=by)  # fmt: skip
    _risk(bid, team, "R-1", low=Tracked(Decimal(100), Marker.NONE, source_ref="SAMPLE"),
          likely=Tracked(Decimal(200), Marker.NONE, source_ref="SAMPLE"), treatment="Price",
          material="Y", status="Closed")  # fmt: skip
    RiskItem.objects.create(bid=bid, risk_id="R-1", item_id="MP-EST-0001", created_by=by)
    # Never copied (7.3c): quotes, wage decisions, the T3 calendar.
    _quote(bid, team, "LV-001", _file(bid, "SAMPLE quote.pdf", by).file_id)
    wagedecisions.add_decision(bid, by=by, identifier="SAMPLE-WD-1", modification_no="0",
                               locality="SAMPLE County", construction_type="Building")  # fmt: skip
    _event(bid, by, Tracked(Decimal(3), Marker.NONE, source_ref="SAMPLE"))
    return bid


def test_at_e15_what_is_copied(team: Team) -> None:
    """AT-E15: selected groups copy as Not verified with provenance CopiedFromBid;
    documents, T1–T3, quantities, quotes, prices, wage decisions and approvals never copy;
    the source bid is unchanged."""
    source = _source(team, "SAMPLE-B84B-S1")
    before = _footprint(source)
    new = _copy(team.estimator, source, "SAMPLE-B84B-N1", COPY_GROUPS)
    v1 = _latest(new)

    # New Item IDs from the Item ID service, each keeping a reference to its source item.
    mapping = {r.source_key: r.row_key for r in copygroups.copied_rows(new, "item")}
    assert mapping == ITEMS
    assert set(Item.objects.filter(bid=new).values_list("origin", flat=True)) == {ItemOrigin.EST}

    # Estimate structure: T5 without quantities or prices, rate copied Not verified.
    line = EstimateLine.objects.get(bid=new)
    assert (line.item_id, line.unit, line.wage_class, line.marker) == (
        "MP-0001", "LF", WAGE, "Not verified")  # fmt: skip
    assert (line.description, line.cost_code, line.crew_id, line.prod_basis) == (
        "SAMPLE 2in steel pipe", "SAMPLE 23-21", "SAMPLE C-2", "SAMPLE crew history")  # fmt: skip
    assert Item.objects.get(bid=new, item_id="MP-0001").description == "SAMPLE item MP-EST-0001"
    assert line.wage_decision == "" and line.quantity_source == "Calculated"
    rate = _t(line, "prod_rate")
    assert (rate.value, rate.marker) == (Decimal(2), Marker.NOT_VERIFIED)
    assert (rate.source_ref or "").startswith("CopiedFromBid SAMPLE-B84B-S1 v1 ")
    for name in ("qty", "mat_unit_cost", "equip_rate", "sub_cost", "odc", "labor_cost"):
        assert _t(line, name).marker is Marker.UNKNOWN, name
    assert _t(line, "base_rate").value == Decimal(40)  # the new bid's own rate snapshot
    fixed, fee = Markup.objects.filter(bid=new).order_by("markup_id")
    assert _t(fixed, "rate").marker is Marker.UNKNOWN  # a Fixed amount is a price
    assert (_t(fee, "rate").value, _t(fee, "rate").marker) == (
        Decimal("0.25"), Marker.NOT_VERIFIED)  # fmt: skip
    assert _t(fee, "base_amount").marker is _t(fee, "amount").marker is Marker.UNKNOWN

    # Scope structure on version 1, the distribution list without invitations.
    package = TradePackage.objects.get(bid=new)
    assert (package.version, package.performer) == (v1, "Subcontract")
    assigned = dict(ScopeAssignment.objects.filter(bid=new).values_list("item_id", "performer"))
    assert assigned == {"MP-0001": "Subcontract", "MP-0002": "Excluded", "03-0001": "Unknown"}
    [listed] = copygroups.copied_rows(new, "distribution")
    assert (listed.row_key, listed.detail["vendor"]) == ("P-23", "SAMPLE Mech Supply")

    # Wording as drafts; the T1 link never copies.
    assert Exclusion.objects.get(bid=new).item_id == "MP-0002"
    quals = Qualification.objects.filter(bid=new, version=v1).order_by("qual_id")
    assert [(q.kind, q.permitted_req_id) for q in quals] == [
        ("Clarification", None), ("Assumption", None)]  # fmt: skip

    # Risk prompts: open rows, no probability, cost or decision.
    risk = Risk.objects.get(bid=new)
    assert (risk.treatment, risk.material, risk.status, risk.owner) == (
        "", "Unknown", "Open", team.estimator)  # fmt: skip
    for name in ("low", "likely", "high", "carried"):
        assert _t(risk, name).marker is Marker.UNKNOWN
    assert list(RiskItem.objects.filter(bid=new).values_list("item_id", flat=True)) == ["MP-0001"]

    # Never copied.
    for model in (QuoteLevel, WageDecision, CalendarEvent, Allowance, SubInvitation):
        assert not model.objects.filter(bid=new).exists(), model.__name__

    # Every copied row: provenance CopiedFromBid, the source version, Not verified.
    rows = copygroups.copied_rows(new)
    assert {(r.provenance, r.source_bid_id, r.source_version_id) for r in rows} == {
        ("CopiedFromBid", source.bid_id, _latest(source).pk)}  # fmt: skip
    assert len(copygroups.unconfirmed(new)) == len([r for r in rows if r.table != "item"]) == 12
    assert {r.group for r in rows} == {"scope", "estimate", "wording", "risk"}

    found = evaluation.evaluate(new)  # every gate evaluated on the copy itself
    assert found.status == BidStatus.HOLD.value and "G-12" in {g.check_id for g in found.gates}
    assert _footprint(source) == before  # the past bid is not changed in any way


def test_b84b_unticked_groups_are_not_copied(team: Team) -> None:
    """7.3c: only the ticked groups copy; risk prompts are not ticked by default; an
    Excluded assignment without the Wording group arrives with performer Unknown."""
    source = _source(team, "SAMPLE-B84B-S2")
    new = _copy(team.estimator, source, "SAMPLE-B84B-N2", DEFAULT_GROUPS)
    assert not Risk.objects.filter(bid=new).exists()
    assert TradePackage.objects.filter(bid=new).exists()

    scoped = _copy(team.estimator, source, "SAMPLE-B84B-N3", ("basics", "scope"))
    assigned = dict(ScopeAssignment.objects.filter(bid=scoped).values_list("item_id", "performer"))
    assert assigned == {"MP-0001": "Subcontract", "MP-0002": "Unknown", "03-0001": "Unknown"}
    for model in (EstimateLine, Markup, Exclusion, Qualification, Risk):
        assert not model.objects.filter(bid=scoped).exists(), model.__name__
    assert {r.group for r in copygroups.copied_rows(scoped)} == {"scope"}

    plain = _copy(team.estimator, source, "SAMPLE-B84B-N4", ("basics",))
    assert not CopiedRow.objects.filter(bid=plain).exists()
    assert not Item.objects.filter(bid=plain).exists()


def test_b84b_copied_row_is_never_deleted(team: Team) -> None:
    """copied_row keeps the source reference for history (7.3c): never deleted."""
    from app.estimating.models import BidDeleteRefused

    new = _copy(
        team.estimator, _source(team, "SAMPLE-B84B-S5"), "SAMPLE-B84B-N5", ("basics", "estimate")
    )
    row = copygroups.copied_rows(new)[0]
    with pytest.raises(BidDeleteRefused):
        row.delete()
