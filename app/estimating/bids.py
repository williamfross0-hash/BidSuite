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
B29b adds set_routing_fact(): the Contracts Lead's accepted EST-04 Route rows (7.8).
B33c1 adds start_service_quote(): the service-quote start, checked against its own work type.
B82b1 adds start_practice_bid(): the same start with bid.is_practice set (11.2a, 6.3).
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
from app.core.sizestatus import normalise_naics
from app.estimating.contracts import (
    BID_TEAM_DESIGNATIONS,
    BidStart,
    BidStartRefused,
    BidType,
    BidTypeRefused,
    FundingSource,
    ProcurementPhase,
    RoutingAnswers,
    SetAside,
    SubcontractingPlan,
)
from app.estimating.models import Bid, BidCategory, BidRouting, BidTeamMember
from app.estimating.steps import record_bid_type_change, record_eligibility_change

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
    if not work_type_enabled(WorkType.CONSTRUCTION):
        raise BidStartRefused("construction bids are switched off (1A, 4B)")
    bid_id = _create(start, by)
    _seed_checklist(bid_id, by)
    return bid_id


def _seed_checklist(bid_id: uuid.UUID, by: str) -> None:
    """B51c: the 7.4h contract-terms checklist from bid start on State and local and
    Commercial construction bids. TODO(design): 7.4h names step 3 only; service quotes
    (7.11 steps) are not seeded."""
    from app.estimating import statelocal  # noqa: PLC0415 (statelocal imports grids)

    bid = Bid.objects.get(bid_id=bid_id)
    if not hasattr(bid, "service_quote"):
        statelocal.seed_at_start(bid, User.objects.get(pk=int(by)))


def start_practice_bid(start: BidStart, *, by: str) -> uuid.UUID:
    """B82b1: start_bid() for a practice bid (11.2a, 6.3 bid.is_practice). is_practice is
    set here, when the bid is created, and a trigger refuses any later change."""
    if not work_type_enabled(WorkType.CONSTRUCTION):
        raise BidStartRefused("construction bids are switched off (1A, 4B)")
    bid_id = _create(start, by, practice=True)
    _seed_checklist(bid_id, by)
    return bid_id


def start_service_quote(start: BidStart, *, by: str) -> uuid.UUID:
    """start_bid() for a service quote (7.11, B33c1): needs the service-quote work type on,
    whatever the construction work type is (1A). The caller adds the ServiceQuote header."""
    if not work_type_enabled(WorkType.SERVICE):
        raise BidStartRefused("service quotes are switched off (1A, 4B)")
    return _create(start, by)


BID_NO_USED = "this bid number is already used"


def _create(start: BidStart, by: str, *, practice: bool = False) -> uuid.UUID:
    creator = _active_user(by, "the person starting a bid")
    try:
        unit = require_business_unit(start.business_unit)
    except SettingRefused as exc:
        raise BidStartRefused(str(exc)) from exc
    for text, label in ((start.bid_no, "bid_no"), (start.name, "name")):
        if not text.strip():
            raise BidStartRefused(f"{label} is required")
    if Bid.objects.filter(bid_no=start.bid_no.strip()).exists():  # BS-060
        raise BidStartRefused(BID_NO_USED)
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
            is_practice=practice,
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
    _seed_checklist(bid_id, by)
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


class RoutingRefused(Exception):
    """set_routing_fact() refused: not the Contracts Lead, a field it may not set, or a
    value its column does not allow."""


# The routing facts a person may set after bid start (7.8 EST-04, 4D.4 A). funding_source,
# defense_buyer and dfars_clauses are left out: they derive the bid type, which only the
# Contracts Lead confirms (confirm_bid_type).
ROUTING_FACTS = frozenset(
    {
        "q1_buyer",
        "q2_selection",
        "q3_delivery",
        "q3_ordering",
        "q4_payment",
        "evaluated_price_rule",
        "naics_code",
        "set_aside_type",
        "subcontracting_plan_required",
    }
)


# Who may bid depends on these: correcting one reopens step 3 (owner decision, 2026-12-26).
REOPENING_FACTS = {"set_aside_type": "Set-aside type", "naics_code": "NAICS code"}


def _routing_value(name: str, value: str) -> str:
    text = value.strip()
    if not text:
        raise RoutingRefused(f"{name}: a blank value is Unknown; nothing to set")
    try:
        if name == "naics_code":
            return normalise_naics(text)
        if name == "set_aside_type":
            return SetAside(text).value
        if name == "subcontracting_plan_required":
            return SubcontractingPlan(text).value
    except (SettingRefused, ValueError) as error:
        raise RoutingRefused(f"{name}: {error}") from None
    return text


def set_routing_fact(bid: Bid, name: str, value: str, *, by: str, source_ref: str = "") -> None:
    """The Contracts Lead sets one routing fact (Q1-Q4, evaluated-price rule, NAICS code,
    set-aside type, subcontracting-plan requirement; 4D.4 A). The change log records the old
    and new values; source_ref is kept as the change's reason.

    TODO(design): bid_routing has no provenance or marker column, so the 4D.7 3 provenance
    DocumentExtracted of an accepted EST-04 row is kept only in its Review row.
    """
    if name not in ROUTING_FACTS:
        raise RoutingRefused(f"{name} is not a routing fact set here")
    if not DbRoleTable().holds(by, Designation.CONTRACTS_LEAD):
        raise RoutingRefused("only the Contracts Lead sets routing facts")
    text = _routing_value(name, value)
    with transaction.atomic(), audit_context(person=by, source="user", reason=source_ref):
        routing = BidRouting.objects.select_for_update().get(bid=bid)
        old = getattr(routing, name)
        setattr(routing, name, text)
        routing.updated_by_id = int(by)
        routing.save()
        # A correction reopens step 3; entering a value that was Unknown does not (B129).
        if name in REOPENING_FACTS and old not in ("", SetAside.UNKNOWN.value, text):
            detail = f"{REOPENING_FACTS[name]} changed from {old} to {text}"
            record_eligibility_change(bid, by=by, detail=detail)
