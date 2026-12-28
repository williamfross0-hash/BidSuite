"""B17a: bid record, routing Q1–Q4, bid team and categories, bid type (design 4B bid-start
rows, 4D.4 A, 7.4, Appendix D1) and the Item.bid ForeignKey (6.2). SAMPLE data only."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from django.db import IntegrityError, transaction
from test_b11a_signin import _account

from app.core.access import can_open_bid, grant_designation
from app.core.companysettings import add_unit, switch_work_type
from app.core.contracts import Designation, Role
from app.core.items import create_item
from app.core.models import ChangeLog, ItemOrigin, User, WorkType
from app.estimating.bids import (
    DbBidTeam,
    confirm_bid_type,
    default_price_required,
    derive_bid_type,
    start_bid,
)
from app.estimating.contracts import (
    BidRole,
    BidStart,
    BidStartRefused,
    BidType,
    BidTypeRefused,
    FundingSource,
    ProcurementPhase,
    RoutingAnswers,
    SetAside,
    TeamAssignment,
)
from app.estimating.models import Bid, BidDeleteRefused
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db

DUE = datetime(2027, 3, 1, 19, 0, tzinfo=UTC)  # SAMPLE due date


class People:
    def __init__(self) -> None:
        self.admin = _account("b17-admin", role=Role.ADMINISTRATOR)[0]
        self.estimator = _account("b17-estimator")[0]
        self.reviewer = _account("b17-reviewer")[0]
        self.lead = _account("b17-contracts")[0]
        grant_designation(self.admin, self.reviewer, Designation.SECOND_REVIEWER)
        grant_designation(self.admin, self.estimator, Designation.SECOND_REVIEWER)
        grant_designation(self.admin, self.lead, Designation.CONTRACTS_LEAD)
        add_unit(self.admin, "SAMPLE-MECH", "SAMPLE unit", "SAMPLE town", "SM", "SAMPLE setup")

    @staticmethod
    def pid(user: User) -> str:
        return str(user.pk)


@pytest.fixture
def people() -> People:
    return People()


def _routing(
    funding: FundingSource, *, defense: bool = False, dfars: bool = False
) -> RoutingAnswers:
    return RoutingAnswers(
        funding_source=funding,
        defense_buyer=defense,
        dfars_clauses=dfars,
        q1_buyer="SAMPLE agency",
        q4_payment="Firm fixed price",
        naics_code="238220",
        set_aside_type=SetAside.NONE,
    )


def _start(people: People, **changes: object) -> BidStart:
    start = BidStart(
        bid_no="SAMPLE-B17-001",
        project_id="SAMPLE-P1",
        name="SAMPLE chiller replacement",
        location="SAMPLE town",
        owner_agency="SAMPLE owner",
        business_unit="SAMPLE-MECH",
        role=BidRole.PRIME,
        procurement_phase=ProcurementPhase.RFP,
        due_utc=DUE,
        due_tz="America/New_York",
        routing=_routing(FundingSource.DIRECT_FEDERAL),
        categories=frozenset({InformationCategory.PROPRIETARY_QUOTES, InformationCategory.FCI}),
        team=(TeamAssignment(people.pid(people.reviewer), Designation.SECOND_REVIEWER),),
    )
    return replace(start, **changes)  # type: ignore[arg-type]


# --- Done when: new bid created with team, categories and confirmed bid type ----------


def test_b17a_new_bid_with_team_categories_and_confirmed_bid_type(people: People) -> None:
    bid_id = start_bid(_start(people), by=people.pid(people.estimator))
    bid = Bid.objects.get(bid_id=bid_id)
    assert (bid.status, bid.mode, bid.business_unit_id) == ("HOLD", "LiveBid", "SAMPLE-MECH")
    assert bid.derived_bid_type == bid.bid_type == BidType.FEDERAL
    assert not bid.bid_type_confirmed
    assert {(m.user_id, m.designation) for m in bid.team.all()} == {
        (people.estimator.pk, ""),
        (people.reviewer.pk, Designation.SECOND_REVIEWER.value),
    }
    assert {c.category for c in bid.categories.all()} == {"Proprietary quotes", "FCI"}
    assert bid.routing.funding_source == "DirectFederal" and bid.routing.naics_code == "238220"
    confirm_bid_type(bid_id, BidType.FEDERAL, by=people.pid(people.lead))
    bid.refresh_from_db()
    assert bid.bid_type_confirmed and bid.bid_type_confirmed_by == people.lead
    assert ChangeLog.objects.filter(record_type="estimating.Bid", bid_id=str(bid_id)).exists()


# --- AT-E28 (11.3) ------------------------------------------------------------------


def test_at_e28_bid_type(people: People) -> None:
    # Derived from the routing (4D.4 A rule)
    expect = {
        FundingSource.DIRECT_FEDERAL: BidType.FEDERAL,
        FundingSource.FEDERAL_SUBCONTRACT: BidType.FEDERAL,
        FundingSource.STATE_LOCAL: BidType.STATE_LOCAL,
        FundingSource.FEDERALLY_ASSISTED: BidType.STATE_LOCAL,
        FundingSource.PRIVATE: BidType.COMMERCIAL,
    }
    for funding, bid_type in expect.items():
        assert derive_bid_type(_routing(funding)) == bid_type
        assert derive_bid_type(_routing(funding, defense=True)) == BidType.DEFENSE
        assert derive_bid_type(_routing(funding, dfars=True)) == BidType.DEFENSE
    assert BidType.STATE_LOCAL.label() == "State and local"

    start = _start(people, routing=_routing(FundingSource.FEDERAL_SUBCONTRACT, dfars=True))
    bid_id = start_bid(start, by=people.pid(people.estimator))
    assert Bid.objects.get(bid_id=bid_id).bid_type == BidType.DEFENSE

    # The Contracts Lead confirms it; authority comes from the role table
    for who in (people.estimator, people.reviewer, people.admin):
        with pytest.raises(BidTypeRefused, match="Contracts Lead"):
            confirm_bid_type(bid_id, BidType.DEFENSE, by=people.pid(who))
    assert not Bid.objects.get(bid_id=bid_id).bid_type_confirmed

    # A change from the derived value needs a reason
    with pytest.raises(BidTypeRefused, match="needs a reason"):
        confirm_bid_type(bid_id, BidType.FEDERAL, by=people.pid(people.lead), reason="  ")
    confirm_bid_type(
        bid_id, BidType.FEDERAL, by=people.pid(people.lead), reason="SAMPLE: DFARS clause struck"
    )
    bid = Bid.objects.get(bid_id=bid_id)
    assert (bid.derived_bid_type, bid.bid_type) == (BidType.DEFENSE, BidType.FEDERAL)
    assert bid.bid_type_reason == "SAMPLE: DFARS clause struck"
    change = ChangeLog.objects.get(record_type="estimating.Bid", field="bid_type", new="Federal")
    assert change.reason == "SAMPLE: DFARS clause struck"

    # Back to the derived value: no reason kept
    confirm_bid_type(bid_id, BidType.DEFENSE, by=people.pid(people.lead))
    assert Bid.objects.get(bid_id=bid_id).bid_type_reason == ""

    # The database refuses a change without a reason, and an unknown bid type
    with pytest.raises(IntegrityError), transaction.atomic():
        Bid.objects.filter(bid_id=bid_id).update(bid_type="Commercial", bid_type_reason="")
    with pytest.raises(IntegrityError), transaction.atomic():
        Bid.objects.filter(bid_id=bid_id).update(bid_type="Municipal", derived_bid_type="Municipal")
    # TODO(design): AT-E28 "a change reopens step 3 and re-evaluates the release checks" and
    # "a T1 requirement applies whatever the bid type" need the step engine (B18), T1, T12.


# --- start_bid() refusals and defaults ----------------------------------------------


def test_start_bid_refusals(people: People) -> None:
    by = people.pid(people.estimator)
    cases: list[tuple[dict[str, object], str]] = [
        ({"business_unit": "NO-SUCH"}, "not in company settings"),
        ({"bid_no": " "}, "bid_no is required"),
        ({"due_utc": datetime(2027, 3, 1, 19, 0)}, "time zone"),  # noqa: DTZ001 (naive on purpose)
        ({"due_tz": "Mars/Base"}, "unknown time zone"),
        (
            {"team": (TeamAssignment(by, Designation.SECOND_REVIEWER),)},
            "differ from the preparer",
        ),
        (
            {"team": (TeamAssignment(people.pid(people.lead), Designation.PRICING_APPROVER),)},
            "does not hold",
        ),
        (
            {"team": (TeamAssignment(people.pid(people.lead), Designation.CONTRACTS_LEAD),)},
            "not a bid-team designation",
        ),
        ({"team": (TeamAssignment(people.pid(people.admin)),)}, "active User"),
        (
            {
                "team": (
                    TeamAssignment(people.pid(people.lead)),
                    TeamAssignment(people.pid(people.lead)),
                )
            },
            "listed twice",
        ),
    ]
    for changes, message in cases:
        with pytest.raises(BidStartRefused, match=message):
            start_bid(_start(people, **changes), by=by)
    with pytest.raises(BidStartRefused, match="active User"):
        start_bid(_start(people), by=people.pid(people.admin))
    assert not Bid.objects.exists()

    switch_work_type(people.admin, WorkType.CONSTRUCTION, False, "SAMPLE: service only")
    with pytest.raises(BidStartRefused, match="switched off"):
        start_bid(_start(people), by=by)
    switch_work_type(people.admin, WorkType.CONSTRUCTION, True, "SAMPLE: back on")
    start_bid(_start(people), by=by)
    with pytest.raises(BidStartRefused, match="already used"):
        start_bid(_start(people), by=by)  # bid_no is unique (BS-060: said in words)


def test_price_required_default_and_override(people: People) -> None:
    assert not default_price_required(ProcurementPhase.QUALIFICATIONS_ONLY)
    assert not default_price_required(ProcurementPhase.PHASE1)
    assert all(
        default_price_required(p)
        for p in ProcurementPhase
        if p not in (ProcurementPhase.QUALIFICATIONS_ONLY, ProcurementPhase.PHASE1)
    )
    by = people.pid(people.estimator)
    a = start_bid(_start(people, procurement_phase=ProcurementPhase.PHASE1), by=by)
    b = start_bid(
        _start(
            people,
            bid_no="SAMPLE-B17-002",
            procurement_phase=ProcurementPhase.PHASE1,
            price_required_this_phase=True,
        ),
        by=by,
    )
    assert not Bid.objects.get(bid_id=a).price_required_this_phase
    assert Bid.objects.get(bid_id=b).price_required_this_phase


def test_bid_team_lookup_and_open_rights(people: People) -> None:
    bid_id = start_bid(_start(people), by=people.pid(people.estimator))
    team, ref = DbBidTeam(), str(bid_id)
    assert team.is_on_team(people.pid(people.reviewer), ref)
    assert not team.is_on_team(people.pid(people.lead), ref)
    assert not team.is_on_team("x", ref) and not team.is_on_team("1", "not-a-uuid")
    creator = people.pid(people.estimator)
    assert can_open_bid(people.reviewer, creator, ref, team)
    assert not can_open_bid(people.lead, creator, ref, team)


def test_bids_never_deleted_and_items_reference_the_bid(people: People) -> None:
    bid_id = start_bid(_start(people), by=people.pid(people.estimator))
    bid = Bid.objects.get(bid_id=bid_id)
    with pytest.raises(BidDeleteRefused):
        bid.delete()
    item = create_item(
        bid_id=bid_id,
        item_id="SM-0001",
        origin=ItemOrigin.EST,
        description="SAMPLE item",
        current_rev="SAMPLE-0",
        created_by=people.estimator,
    )
    assert item.bid == bid and list(bid.items.all()) == [item]
    with pytest.raises(IntegrityError), transaction.atomic():
        create_item(
            bid_id=uuid.uuid4(),
            item_id="SM-0001",
            origin=ItemOrigin.EST,
            description="SAMPLE item",
            current_rev="SAMPLE-0",
            created_by=people.estimator,
        )
