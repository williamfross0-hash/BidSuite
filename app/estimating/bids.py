"""Bid start, routing and bid type (design 4B bid-start rows, 4D.4 A, Appendix D1; B17a).

Implements the signatures in app.estimating.contracts.

TODO(design): 4D.4 A "Second Reviewer ≠ preparer": who the preparer is is not stated;
the person who starts the bid is taken as the preparer.
TODO(design): 4B team row "Required": whether every designation must be named at bid
start is not stated (B15c3a: an Unknown role default blocks the step, not bid start);
start_bid() accepts a team with any of them missing.
TODO(design): AT-E28 "a change reopens step 3 and re-evaluates the release checks" (7.3)
needs the step engine (B18) and the release checks (T12); confirm_bid_type() records the
change only. AT-E28 "a T1 requirement applies whatever the bid type": T1 block.
"""

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.companysettings import SettingRefused, require_business_unit, work_type_enabled
from app.core.contracts import Designation, Role
from app.core.models import User, WorkType
from app.estimating.contracts import (
    BID_TEAM_DESIGNATIONS,
    BidStart,
    BidStartRefused,
    BidType,
    BidTypeRefused,
    FundingSource,
    ProcurementPhase,
    RoutingAnswers,
)
from app.estimating.models import Bid, BidCategory, BidRouting, BidTeamMember
from app.estimating.steps import record_bid_type_change

_FUNDING_TYPE = {
    FundingSource.DIRECT_FEDERAL: BidType.FEDERAL,
    FundingSource.FEDERAL_SUBCONTRACT: BidType.FEDERAL,
    FundingSource.STATE_LOCAL: BidType.STATE_LOCAL,
    FundingSource.FEDERALLY_ASSISTED: BidType.STATE_LOCAL,
    FundingSource.PRIVATE: BidType.COMMERCIAL,
}
_NO_PRICE_PHASES = frozenset({ProcurementPhase.QUALIFICATIONS_ONLY, ProcurementPhase.PHASE1})


def derive_bid_type(routing: RoutingAnswers, /) -> BidType:
    """4D.4 A: Defense when the buyer (or the prime's customer) is the Department of Defense
    or a defense agency, or DFARS clauses are incorporated; otherwise from funding_source."""
    if routing.defense_buyer or routing.dfars_clauses:
        return BidType.DEFENSE
    return _FUNDING_TYPE[FundingSource(routing.funding_source)]


def default_price_required(phase: ProcurementPhase, /) -> bool:
    """4D.4 A price_required_this_phase: false for QualificationsOnly and Phase1."""
    return ProcurementPhase(phase) not in _NO_PRICE_PHASES


def _active_user(person: str, what: str) -> User:
    account = User.objects.filter(pk=int(person)).first() if person.isdecimal() else None
    if account is None or not account.is_active or account.role != Role.USER:
        raise BidStartRefused(f"{what} must be an active User account")
    return account


def _check_team(start: BidStart, by: str) -> None:
    roles = DbRoleTable()
    seen: set[tuple[str, str]] = set()
    for member in start.team:
        _active_user(member.person, "every bid-team member")
        designation = member.designation
        if designation is not None:
            if designation not in BID_TEAM_DESIGNATIONS:
                raise BidStartRefused(f"{designation} is not a bid-team designation (4B)")
            if not roles.holds(member.person, designation):
                raise BidStartRefused(f"person {member.person} does not hold {designation}")
            if designation == Designation.SECOND_REVIEWER and member.person == by:
                raise BidStartRefused("the Second Reviewer must differ from the preparer")
        key = (member.person, "" if designation is None else designation.value)
        if key in seen:
            raise BidStartRefused("a bid-team member is listed twice")
        seen.add(key)


def _check_due(due_utc: datetime, due_tz: str) -> None:
    if timezone.is_naive(due_utc):
        raise BidStartRefused("the due date and time must carry a time zone")
    try:
        ZoneInfo(due_tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise BidStartRefused(f"unknown time zone {due_tz!r}") from exc


def start_bid(start: BidStart, *, by: str) -> uuid.UUID:
    """Create the bid, its routing, team and categories in one transaction.

    The bid type is derived from the routing and stays unconfirmed until the Contracts
    Lead confirms it (confirm_bid_type). The starter is put on the team.
    """
    creator = _active_user(by, "the person starting a bid")
    if not work_type_enabled(WorkType.CONSTRUCTION):
        raise BidStartRefused("construction bids are switched off (1A, 4B)")
    try:
        unit = require_business_unit(start.business_unit)
    except SettingRefused as exc:
        raise BidStartRefused(str(exc)) from exc
    for text, label in ((start.bid_no, "bid_no"), (start.name, "name")):
        if not text.strip():
            raise BidStartRefused(f"{label} is required")
    _check_due(start.due_utc, start.due_tz)
    _check_team(start, by)
    derived = derive_bid_type(start.routing)
    price = start.price_required_this_phase
    r = start.routing
    with transaction.atomic(), audit_context(person=by, source="user"):
        bid = Bid.objects.create(
            bid_no=start.bid_no.strip(),
            project_id=start.project_id,
            name=start.name.strip(),
            location=start.location,
            owner_agency=start.owner_agency,
            business_unit_id=unit.unit_id,  # the code (BusinessUnit primary key)
            procurement_phase=start.procurement_phase.value,
            price_required_this_phase=(
                default_price_required(start.procurement_phase) if price is None else price
            ),
            due_utc=start.due_utc,
            due_tz=start.due_tz,
            role=start.role.value,
            derived_bid_type=derived.value,
            bid_type=derived.value,
            created_by=creator,
        )
        BidRouting.objects.create(
            bid=bid,
            funding_source=FundingSource(r.funding_source).value,
            defense_buyer=r.defense_buyer,
            dfars_clauses=r.dfars_clauses,
            q1_buyer=r.q1_buyer,
            q2_selection=r.q2_selection,
            q3_delivery=r.q3_delivery,
            q3_ordering=r.q3_ordering,
            q4_payment=r.q4_payment,
            evaluated_price_rule=r.evaluated_price_rule,
            cpppc_flag=r.cpppc_flag,
            naics_code=r.naics_code,
            set_aside_type=r.set_aside_type.value,
            subcontracting_plan_required=r.subcontracting_plan_required.value,
            created_by=creator,
        )
        members = {(by, "")} | {
            (m.person, "" if m.designation is None else m.designation.value) for m in start.team
        }
        for person, designation in sorted(members):
            BidTeamMember.objects.create(
                bid=bid, user_id=int(person), designation=designation, created_by=creator
            )
        for category in sorted(start.categories):
            BidCategory.objects.create(bid=bid, category=category.value, created_by=creator)
    return bid.bid_id


def confirm_bid_type(bid_id: uuid.UUID, bid_type: BidType, *, by: str, reason: str = "") -> BidType:
    """The Contracts Lead confirms the bid type; a change from the derived value needs a
    reason (4D.4 A). Authority comes from the role table, never from typed text."""
    if not DbRoleTable().holds(by, Designation.CONTRACTS_LEAD):
        raise BidTypeRefused("only the Contracts Lead confirms the bid type")
    chosen = BidType(bid_type)
    with transaction.atomic(), audit_context(person=by, source="user", reason=reason.strip()):
        bid = Bid.objects.select_for_update().get(bid_id=bid_id)
        if chosen.value != bid.derived_bid_type and not reason.strip():
            raise BidTypeRefused(
                f"changing the bid type from {BidType(bid.derived_bid_type).label()} needs a reason"
            )
        changed = bid.bid_type_confirmed_at is not None and chosen.value != bid.bid_type
        bid.bid_type = chosen.value
        bid.bid_type_reason = "" if chosen.value == bid.derived_bid_type else reason.strip()
        bid.bid_type_confirmed_by_id = int(by)
        bid.bid_type_confirmed_at = timezone.now()
        bid.updated_by_id = int(by)
        bid.save()
        if changed:  # 7.3 reopen rule "Bid type change" (AT-E28)
            record_bid_type_change(bid, by=by, detail=f"Bid type changed to {chosen.label()}")
    return chosen


class DbBidTeam:
    """B10's BidTeamLookup over the bid team table. bid_ref is str(bid_id)."""

    def is_on_team(self, person: str, bid_ref: str) -> bool:
        if not person.isdecimal():
            return False
        try:
            bid_id = uuid.UUID(bid_ref)
        except ValueError:
            return False
        return BidTeamMember.objects.filter(bid_id=bid_id, user_id=int(person)).exists()
