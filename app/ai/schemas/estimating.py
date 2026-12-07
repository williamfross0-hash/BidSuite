"""Response schemas of EST-01 Register and EST-05 Compliance extract (design 7.8, 10.2a
"Schemas"; block B29a).

Each row carries fields of its target record, named as that record's grid columns (T2
document register, T1 compliance matrix, T8 RFI log; 7.4c, B19a/B19b), as text the grid
parses, with the row's citations. No field the target record does not have. Fields a
person fills (reviewer, review date, owner, Item IDs, money) and system fields are left out:
the grid's own defaults or blanks (Unknown) apply when the row is accepted.

B29b adds EST-02 Missing inputs (rows = Missing Inputs panel lines, 4D.7 4), EST-03 Bid/no-bid
draft (reasons to bid, hold or decline) and EST-04 Route (one row per routing fact, 4D.4 A).

TODO(design): 7.8 does not say which T1/T2 columns the model proposes; the columns it can
read from the documents are used. EST-05 Applicability is not in the schema: every
accepted row is written "Not verified" (7.4c T1 rule: Applicable or Inapplicable needs a
reviewer and review date, which a person enters).
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.ai.schemas import CitationOut, TaskOutput, TrackedOut
from app.rules.contracts import Marker


class RegisterRow(BaseModel):
    """One proposed T2 document register row (EST-01)."""

    doc_id: str
    attachment: str  # the bid file ID the row registers
    file_name: str = ""
    title: str = ""
    document_type: str = ""
    discipline: str = ""
    revision: str = ""
    issue_date: str = ""  # ISO date, "" = Unknown
    date_received: str = ""  # ISO date
    received_from: str = ""
    precedence_rank: str = ""  # a whole number, "" = Unknown
    pages_reviewed: str = ""
    vector_or_raster: str = ""
    readability_status: str = ""
    marking: str = ""  # None/FCI/CUI/Export-controlled as T2 lists them
    notes: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class RegisterOut(TaskOutput):
    documents: list[RegisterRow]


class ConflictRfi(BaseModel):
    """A conflict found while extracting a requirement, proposed as a T8 RFI (EST-05)."""

    rfi_id: str
    doc_id: str = ""
    location: str = ""
    question: str
    conflict_between: str = ""
    suggested_resolution: str = ""


class ComplianceRow(BaseModel):
    """One proposed T1 compliance matrix row with its source location (EST-05)."""

    req_id: str
    source_doc_id: str = ""
    section_page_clause: str = ""
    drawing_sheet: str = ""
    addendum_ref: str = ""
    effective_rev: str = ""
    obligation: str
    due_phase: str = ""
    information_category: str = ""
    responsible_role: str = ""
    due_date: str = ""
    due_time: str = ""
    proof_required: str = ""
    schedule_impact: str = ""
    destination: str = ""
    conflict: ConflictRfi | None = None
    citations: list[CitationOut] = Field(default_factory=list)


class ComplianceOut(TaskOutput):
    requirements: list[ComplianceRow]


class MissingRow(BaseModel):
    """One proposed Missing Inputs panel line (EST-02; B57c MissingEntry). The order of the
    rows is the priority (4D.7 4 "one prioritized list")."""

    field_key: str
    label: str
    owner: str = ""  # designation, "" = Unknown
    step: int | None = None  # the step that needs it; None = Unknown
    why_needed: str
    document_hint: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class MissingOut(TaskOutput):
    inputs: list[MissingRow]


class ReasonRow(BaseModel):
    """One reason to bid, hold or decline (EST-03); the Bid Manager decides (7.8).
    TODO(design): 7.8 names no record for these reasons; they stay as accepted Review rows."""

    stance: Literal["Bid", "Hold", "Decline"]
    reason: str
    citations: list[CitationOut] = Field(default_factory=list)


class BidNoBidOut(TaskOutput):
    reasons: list[ReasonRow]


REVIEW_ONLY = ("bid_type", "size_standard")  # proposed for review; never written (4D.4 A)
RouteField = Literal[
    "q1_buyer",
    "q2_selection",
    "q3_delivery",
    "q3_ordering",
    "q4_payment",
    "evaluated_price_rule",
    "naics_code",
    "set_aside_type",
    "subcontracting_plan_required",
    "bid_type",
    "size_standard",
]


class RouteRow(BaseModel):
    """One proposed routing fact with its page citations (EST-04; 7.4 bid_routing, 4D.4 A)."""

    field: RouteField
    value: str
    citations: list[CitationOut] = Field(default_factory=list)


class RouteOut(TaskOutput):
    answers: list[RouteRow]


# ---- B30a: EST-06 Legal screen, EST-07 Scope map, EST-08 Quote extract -------------------
SubjectType = Literal["Clause", "Threshold", "DayCount", "FormEdition", "WageDecision", "CMMCLevel"]


class ScreenRow(BaseModel):
    """One proposed legal screen (EST-06): a 4D.4 D regulatory_check row, Not verified until
    the Contracts Lead verifies it on official sources. citation = the official section to
    check; req_id = the T1 row it screens ("" = none); material = Y, N or Unknown (5.4)."""

    subject_type: SubjectType
    citation: str
    req_id: str = ""
    material: Literal["Y", "N", "Unknown"] = "Unknown"
    reason: str = ""  # why the screen is triggered; shown in Review only (no record column)
    citations: list[CitationOut] = Field(default_factory=list)


class ScreenOut(TaskOutput):
    screens: list[ScreenRow]


class ScopeMapRow(BaseModel):
    """One takeoff item mapped to a bid item/CLIN (EST-07; T5 Bid Item/CLIN). bid_item ""
    = the item is unmapped (7.8 "unmapped items"); reason says why."""

    item_id: str
    bid_item: str = ""
    reason: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class ScopeMapOut(TaskOutput):
    mappings: list[ScopeMapRow]


def _unknown() -> TrackedOut:
    """A money field the quote does not give: Unknown, never 0 (5.1)."""
    return TrackedOut(marker=Marker.UNKNOWN)


class QuoteRow(BaseModel):
    """One quote's T7 fields (EST-08; 7.4b quote_level) as text the T7 grid parses. Never
    the selection, its reason or leveling adjustments: the Estimator decides those (EST-09)."""

    level_id: str
    item_id: str = ""
    work_package: str = ""
    bidder: str = ""
    quote_ref: str = ""
    quote_date: str = ""  # ISO date, "" = Unknown
    as_of: str  # ISO date the price is stated as of
    expires: str = ""
    addenda_ack: str = ""
    original_amount: TrackedOut = Field(default_factory=_unknown)
    scope_in: str = ""  # inclusions
    scope_out: str = ""  # exclusions
    freight: TrackedOut = Field(default_factory=_unknown)
    tax: TrackedOut = Field(default_factory=_unknown)
    bond: TrackedOut = Field(default_factory=_unknown)
    alternates: str = ""
    lead_time: str = ""
    flowdown_exceptions: str = ""
    domestic_content_evidence: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class QuoteOut(TaskOutput):
    quotes: list[QuoteRow]
