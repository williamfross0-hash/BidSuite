"""Frozen contracts for app.purchasing (design Section 9).

Written by B42a (purchasing records and Initial Build mapping; design 9.1, 9.2, 9.2a,
9.2b). Typed enums, dataclasses and signatures only, no logic. Later blocks import them and
never change them (CLAUDE.md 4).

The value lists are the fixed lists of 9.2a and 9.2b, spelt exactly as the design spells
them (the en dash in "Not applicable – …" and "Outside list – …" included). Every
Purchasing record is keyed by bid_id plus its own stable text ID (9.2b); bid_id is the
awarded bid the Purchasing workbook was started from.
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from app.estimating.contracts import BidType
from app.rules.tracked import Tracked


class PurchasingMode(StrEnum):
    """9.1 modes (Staging and Checkpoint are views, not modes of the workbook)."""

    INITIAL_BUILD = "Initial Build"
    UPDATE_AND_SOURCE = "Update and Source"


class SearchMode(StrEnum):
    """9.2a Vendors!B2 Search_Mode, exactly three values; DEFAULT is the middle one."""

    ANY_US = "Any US vendor"
    PRIORITIZE = "Prioritize Vendors list then any US vendor"
    LIST_ONLY = "Vendors list only"


DEFAULT_SEARCH_MODE = SearchMode.PRIORITIZE


class Responsibility(StrEnum):
    """9.2a / 9.2b purchasing_item.responsibility (Purchasing §3)."""

    CONTRACTOR = "Contractor"
    SUBCONTRACTOR = "Subcontractor"
    OWNER_FURNISHED = "Government/owner-furnished"
    EXISTING = "Existing to remain"


class ResearchAction(StrEnum):
    """9.2a / 9.2b purchasing_item.research_action."""

    UPDATE = "Update"
    KEEP = "Keep"
    EXCLUDE = "Exclude"


class SourceRestriction(StrEnum):
    """9.2a Technical requirements: source restriction (Purchasing §4)."""

    OPEN = "Open source"
    APPROVED_LIST = "Approved manufacturers list"
    REQUIRED_MODEL = "Required manufacturer/model"
    BASIS_OF_DESIGN = "Basis of design or equal permitted"
    REQUIRED_SELLER = "Required seller/channel"
    UNKNOWN = "Unknown"


class QuantityBasis(StrEnum):
    """9.2a Quantities: basis (Purchasing §3)."""

    COUNTED = "Counted"
    WRITTEN_DIMENSION = "Written dimension"
    SCALED = "Scaled"
    SCHEDULE = "Schedule"
    CALCULATED = "Calculated"
    CONTRACT_STATED = "Contract-stated"
    USER_ENTERED = "User-entered"


class SubmittalRequirement(StrEnum):
    """9.2a Schedule and submittals: submittal requirement."""

    REQUIRED = "Required"
    NOT_REQUIRED = "Not required as documented"
    UNKNOWN = "Unknown"


class PackageKind(StrEnum):
    """9.2b po_package.kind."""

    PO = "PO"
    SUBCONTRACT = "Subcontract"


class EvidenceType(StrEnum):
    """9.2a Quotes: evidence type (Purchasing §9)."""

    FORMAL = "Formal supplier quotation"
    PUBLIC_PRICE = "Publicly listed price"
    BUDGETARY = "Budgetary estimate"
    HISTORICAL = "Historical or expired quotation"
    PRICE_UNAVAILABLE = "Not verified – price unavailable, RFQ required"
    NO_SUPPLIER = "No eligible supplier located"


class ListedStatus(StrEnum):
    """9.2b quote.listed_status."""

    LISTED = "Listed"
    OUTSIDE_LIST = "Outside list – approval not established"


class FallbackReason(StrEnum):
    """9.2a / 9.2b quote.fallback_reason (Purchasing §7)."""

    NOT_CARRIED = "Not carried"
    PRICE_UNAVAILABLE = "Price unavailable"
    TOO_FEW = "Too few suppliers"
    DELIVERY_NOT_MET = "Delivery not met"


SLOT_NOT_APPLICABLE = "Not applicable – contract source restriction"  # 9.2a Quotes 2 and 3


class HoldReason(StrEnum):
    """9.2a mandatory-seller HOLD cases (Purchasing §8)."""

    DO_NOT_USE = "Excluded (Do not use)"
    NOT_ON_STRICT_LIST = "Absent from strict Vendors list"
    OUTSIDE_US = "Outside US constraint"
    SAM_EXCLUDED = "Excluded in SAM.gov"
    APPROVAL_CONFLICT = "Approval conflict"


class SubmittalNormalized(StrEnum):
    """9.2a Submittals: normalized status (Purchasing §11)."""

    NOT_STARTED = "Not started"
    IN_PREPARATION = "In preparation"
    SUBMITTED = "SUBMITTED"
    UNDER_REVIEW = "Under review"
    RETURNED_WITH_CONDITIONS = "Returned with conditions"
    RESUBMISSION_REQUIRED = "Resubmission required"
    APPROVED = "Approved as documented"
    REJECTED = "Rejected"
    CLOSED = "CLOSED"


class SubmittalEventKind(StrEnum):
    """9.2b submittal_event.event."""

    SUBMITTED = "Submitted"
    RECEIVED = "Received"
    REFERRED = "Referred"
    ACTION = "Action"
    RETURNED = "Returned"
    RESUBMITTED = "Resubmitted"


class RecipientType(StrEnum):
    """9.2b flowdown.recipient_type."""

    SUPPLIER = "Supplier"
    SUBCONTRACTOR = "Subcontractor"
    LOWER_TIER = "Lower tier"


class FlowdownApplies(StrEnum):
    """9.2b flowdown.applies."""

    YES = "Yes"
    NO = "No"
    NOT_VERIFIED = "Not verified"


class ExceptionSource(StrEnum):
    """9.2b purchasing_exception.source_kind."""

    TAKEOFF_RFI = "Takeoff RFI"
    ESTIMATING_RFI = "Estimating RFI"
    NEW = "New"


class ExceptionStatus(StrEnum):
    """9.2b purchasing_exception.status."""

    OPEN = "Open"
    IN_PROGRESS = "In progress"
    CLOSED = "Closed"


class SourcingCategory(StrEnum):
    """9.2a Exceptions: sourcing categories (Purchasing §12)."""

    PRICE_UNKNOWN = "Part located – price Unknown"
    POSSIBLE_MATCH = "Possible match – Not verified"
    DISCONTINUED = "Discontinued/obsolete – Not verified"
    NOT_LOCATED = "Part not located"
    FEWER_THAN_THREE = "Fewer than three eligible suppliers"
    ACCESS_UNAVAILABLE = "Search or source access unavailable"


class CitationRecord(StrEnum):
    """9.2b source_citation.record_type."""

    ITEM = "Item"
    SUBMITTAL = "Submittal"
    FLOWDOWN = "Flowdown"
    QUOTE = "Quote"
    EXCEPTION = "Exception"


class LinkedRecord(StrEnum):
    """9.2b exception_link.record_type (and the polymorphic-reference trigger)."""

    ITEM = "Item"
    QUOTE = "Quote"
    SUBMITTAL = "Submittal"
    FLOWDOWN = "Flowdown"
    PACKAGE = "Package"
    VENDOR = "Vendor"
    DOCUMENT = "Document"


class PurchasingStartRefused(Exception):
    """start_purchasing() refused: the bid is not awarded, or the person may not start it."""


@dataclass(frozen=True)
class MappedItem:
    """One Purchasing row Initial Build carried from takeoff and estimate (9.1, 9.2a).

    item_id is the takeoff or estimate Item ID, unchanged (6.2). quantity is the documented
    quantity in base_unit; basis_amount is the basis-of-estimate amount from the estimate.
    from_takeoff / from_estimate say which records it came from.
    """

    item_id: str
    description: str
    quantity: Tracked
    base_unit: str
    basis: QuantityBasis | None
    basis_amount: Tracked
    from_takeoff: bool
    from_estimate: bool


@dataclass(frozen=True)
class InitialBuildResult:
    """What one Initial Build run did: rows added this run, rows already present."""

    bid_id: uuid.UUID
    bid_type: BidType
    mode: PurchasingMode
    added: tuple[MappedItem, ...]
    already_mapped: tuple[str, ...]


class StartPurchasing(Protocol):
    """Signature of start_purchasing(): opens (or reopens) the bid's Purchasing workbook in
    Initial Build and maps every item by Item ID (9.1). Every award, every bid type (AT-A2).
    by is the person's user ID (B10)."""

    def __call__(self, bid_id: uuid.UUID, *, by: str) -> InitialBuildResult: ...


class MapItems(Protocol):
    """Signature of map_items(): the Item ID mapping alone; adds only items not yet
    mapped, never renumbers or changes a mapped row (6.2, Purchasing §13)."""

    def __call__(self, bid_id: uuid.UUID, *, by: str) -> InitialBuildResult: ...
