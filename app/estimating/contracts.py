"""Frozen contracts for app.estimating (design Section 7).

Written by block B17a (bid record, routing Q1–Q4 and the bid type; 4B bid-start rows,
4D.4 A, 7.4 bid tables, Appendix D1). Typed enums, dataclasses and signatures only, no
logic. Later blocks import them and never change them (CLAUDE.md 4).

A bid is identified by its bid_id (uuid). bid_ref, the string form B10's BidTeamLookup
and B13a's file hook use, is str(bid_id).
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from app.core.contracts import Designation
from app.rules.categories import InformationCategory


class BidType(StrEnum):
    """4D.4 A bid_type; stored as these values, shown with label()."""

    COMMERCIAL = "Commercial"
    STATE_LOCAL = "StateLocal"
    FEDERAL = "Federal"
    DEFENSE = "Defense"

    def label(self) -> str:
        return {"StateLocal": "State and local"}.get(self.value, self.value)


class FundingSource(StrEnum):
    """4D.4 A funding_source."""

    DIRECT_FEDERAL = "DirectFederal"
    FEDERAL_SUBCONTRACT = "FederalSubcontract"
    FEDERALLY_ASSISTED = "FederallyAssisted"
    STATE_LOCAL = "StateLocal"
    PRIVATE = "Private"


class ProcurementPhase(StrEnum):
    """4D.4 A procurement_phase."""

    PREQUALIFICATION = "Prequalification"
    QUALIFICATIONS_ONLY = "QualificationsOnly"
    RFQ = "RFQ"
    RFP = "RFP"
    SEALED_BID = "SealedBid"
    BAFO = "BAFO"
    PHASE1 = "Phase1"
    PHASE2 = "Phase2"
    NEGOTIATED_REVISION = "NegotiatedRevision"


class BidRole(StrEnum):
    """7.4 bid.role (4B "prime/subcontractor/JV")."""

    PRIME = "Prime"
    JV = "JV"
    SUBCONTRACTOR = "Subcontractor"


class SetAside(StrEnum):
    """4D.4 A set_aside_type."""

    NONE = "None"
    TOTAL_SMALL_BUSINESS = "Total small business"
    PARTIAL_SMALL_BUSINESS = "Partial small business"
    EIGHT_A = "8(a)"
    HUBZONE = "HUBZone"
    SDVOSB = "SDVOSB"
    WOSB = "WOSB"
    EDWOSB = "EDWOSB"
    OTHER = "Other"
    UNKNOWN = "Unknown"


class SubcontractingPlan(StrEnum):
    """4D.4 A subcontracting_plan_required."""

    YES = "Yes"
    NO = "No"
    NOT_VERIFIED = "Not verified"


# The 4B bid-start row "Bid team and designations for this bid".
BID_TEAM_DESIGNATIONS: frozenset[Designation] = frozenset(
    {Designation.SECOND_REVIEWER, Designation.PRICING_APPROVER, Designation.AUTHORIZED_OFFICIAL}
)


@dataclass(frozen=True)
class RoutingAnswers:
    """Routing Q1–Q4 (Appendix D1, 7.4 bid_routing) and the facts the bid type uses.

    defense_buyer: the buyer, or the prime's customer on a subcontract, is the Department
    of Defense or a defense agency. dfars_clauses: the solicitation or prime contract
    incorporates DFARS clauses (4D.4 A bid-type rule).
    """

    funding_source: FundingSource
    defense_buyer: bool
    dfars_clauses: bool
    q1_buyer: str = ""
    q2_selection: str = ""
    q3_delivery: str = ""
    q3_ordering: str = ""
    q4_payment: str = ""
    evaluated_price_rule: str = ""  # Unknown until it cites a solicitation location
    cpppc_flag: bool = False
    naics_code: str = ""
    set_aside_type: SetAside = SetAside.UNKNOWN
    subcontracting_plan_required: SubcontractingPlan = SubcontractingPlan.NOT_VERIFIED


@dataclass(frozen=True)
class TeamAssignment:
    """One bid-team member, with the designation they hold on this bid (or None)."""

    person: str  # person ID (B10)
    designation: Designation | None = None


@dataclass(frozen=True)
class BidStart:
    """What start_bid() needs (4B bid-start rows, 4D.4 A)."""

    bid_no: str
    project_id: str
    name: str
    location: str
    owner_agency: str
    business_unit: str  # code from company settings (B15b)
    role: BidRole
    procurement_phase: ProcurementPhase
    due_utc: datetime  # time-zone aware
    due_tz: str  # IANA time zone name
    routing: RoutingAnswers
    categories: frozenset[InformationCategory] = frozenset()
    team: tuple[TeamAssignment, ...] = field(default_factory=tuple)
    price_required_this_phase: bool | None = None  # None = take the 4D.4 A default


class BidStartRefused(Exception):
    """start_bid() refused: a work type off, an unknown unit or person, a bad team."""


class BidTypeRefused(Exception):
    """confirm_bid_type() refused: not the Contracts Lead, or a change without a reason."""


class DeriveBidType(Protocol):
    """Signature of derive_bid_type() (4D.4 A rule)."""

    def __call__(self, routing: RoutingAnswers, /) -> BidType: ...


class DefaultPriceRequired(Protocol):
    """Signature of default_price_required(): 4D.4 A price_required_this_phase default."""

    def __call__(self, phase: ProcurementPhase, /) -> bool: ...


class StartBid(Protocol):
    """Signature of start_bid(): creates the bid, routing, team and categories in one
    transaction and returns the bid_id. The bid type is derived, not yet confirmed."""

    def __call__(self, start: BidStart, *, by: str) -> uuid.UUID: ...


class ConfirmBidType(Protocol):
    """Signature of confirm_bid_type(): the Contracts Lead confirms (or changes, with a
    reason) the bid type before step 1 is accepted (4D.4 A)."""

    def __call__(
        self, bid_id: uuid.UUID, bid_type: BidType, *, by: str, reason: str = ""
    ) -> BidType: ...
