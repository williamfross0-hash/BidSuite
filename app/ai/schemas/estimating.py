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

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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


# ---- B30b: EST-09 Leveling compare, EST-10 Basis draft, EST-11 Challenge -----------------
class LevelRow(BaseModel):
    """One leveling finding on one T7 quote (EST-09). kind Gap or Overlap: a note for the T7
    Gap/Overlap Note; kind Adjustment: a 7.4 level_adjustment row (adj_id, description,
    amount, basis; basis is required). Never a selection, a selection reason or a total."""

    level_id: str
    kind: Literal["Gap", "Overlap", "Adjustment"]
    adj_id: str = ""  # Adjustment only: a new Adjustment ID (editable)
    description: str = ""
    amount: TrackedOut = Field(default_factory=_unknown)  # Adjustment only; Unknown, never 0
    basis: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class LevelOut(TaskOutput):
    findings: list[LevelRow]


class BasisRow(BaseModel):
    """A basis-of-estimate narrative for one T5 line (EST-10; T5 Basis Notes)."""

    item_id: str
    basis_notes: str
    citations: list[CitationOut] = Field(default_factory=list)


class BasisOut(TaskOutput):
    notes: list[BasisRow]


class ChallengeRow(BaseModel):
    """One challenge of the estimate (EST-11). kind Variance: one T5 line's column against a
    cited history benchmark; kind Sensitivity: a fractional change (for example "0.10") to
    the direct cost of the listed lines. The program works out every effect (10.4 3)."""

    kind: Literal["Variance", "Sensitivity"]
    item_ids: list[str] = Field(default_factory=list)
    column: str = ""  # Variance: the T5 column compared, for example "mat_unit_cost"
    benchmark: TrackedOut = Field(default_factory=_unknown)  # Variance: cited history value
    change: TrackedOut = Field(default_factory=_unknown)  # Sensitivity: fraction of cost
    case: str = ""
    reason: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class ChallengeOut(TaskOutput):
    findings: list[ChallengeRow]


# ---- B30c: EST-12 Package draft, EST-13 Addendum impact, EST-14 Checkpoint -----------------
class PackageRow(BaseModel):
    """One package-draft row (EST-12). kind Evidence: one factor-to-evidence map entry, a
    7.3a.6 qualification_claim (factor_id, claim_id, claim, claim_type, evidence file, source,
    project_ref, pkg_item_id); kind Scope letter: a draft letter to one prime of a sub bid
    (prime, letter_text; never a price or a quote). No price, approval or status field."""

    kind: Literal["Evidence", "Scope letter"]
    factor_id: str = ""
    claim_id: str = ""  # Evidence: a new Claim ID (editable)
    claim: str = ""
    claim_type: str = ""  # one of the 7.3a.6 claim types
    evidence_file_id: str = ""  # a current file of the bid; "" = Unknown
    evidence_source: str = ""
    project_ref: str = ""  # a real project record only (Estimating §4)
    pkg_item_id: str = ""
    prime: str = ""  # Scope letter: the bid_prime name
    letter_text: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class PackageOut(TaskOutput):
    rows: list[PackageRow]


class ImpactRow(BaseModel):
    """One record a new addendum affects (EST-13): a T1 requirement (Req ID), a T5 item
    (Item ID), a T11 form row (Pkg Item ID) or a step to reopen (its number). Proposed only:
    a person reopens steps (7.3)."""

    kind: Literal["Requirement", "Item", "Form", "Step"]
    ref: str
    reason: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class ImpactOut(TaskOutput):
    impacts: list[ImpactRow]


class CheckpointRow(BaseModel):
    """One line of the checkpoint summary (EST-14; Estimating §5: document register and
    revisions, open items and owners, current price and basis, approvals, and status).
    Report only: nothing is written."""

    section: Literal["Document register", "Open items", "Price and basis", "Approvals", "Status"]
    item: str
    owner: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class CheckpointOut(TaskOutput):
    summary: list[CheckpointRow]


class RomLineRow(BaseModel):
    """One proposed ROM line (EST-15; 7.4g rom_line): the package, the Item ID, the cost
    kind and the rate source it cites (rate-card wage class or history reference; "" =
    none). There is no rate, cost, amount or total field: the program reads the quantity
    and the rate from the cited source and works every figure out (7.4g §9, 10.4 3). Any
    other field fails the schema, so the model cannot fill a rate (AT-ROM1)."""

    model_config = ConfigDict(extra="forbid")

    package_id: str
    item_id: str
    cost_kind: Literal["Labor", "Material", "Equipment", "Sub-tier", "Other"]
    rate_source_kind: Literal["RateCard", "History", ""] = ""
    rate_reference: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class RomDraftOut(TaskOutput):
    lines: list[RomLineRow]


AwardAreaOut = Literal[
    "Price",
    "Quantity by bid line",
    "Scope",
    "Options exercised",
    "Period of performance",
    "Key terms",
    "Change made at award",
]  # the 7.12 comparison list (app.estimating.models.AwardArea values)


class AwardDiffRow(BaseModel):
    """One proposed bid-to-award difference (EST-16; 7.12, B49a award_difference): what it
    is about, the bid line, the submitted and the awarded text, whether the price differs,
    and its citations. owner is a person ID the Bid Manager may name when editing; the model
    leaves it blank. No approval field: approvals are people's (7.12)."""

    model_config = ConfigDict(extra="forbid")

    area: AwardAreaOut
    bid_line: str = ""
    submitted: str
    awarded: str
    price_differs: bool = False
    owner: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class AwardCompareOut(TaskOutput):
    differences: list[AwardDiffRow]


EffectKindOut = Literal["T1 row", "Item ID", "Package", "Clause", "Schedule"]  # EFFECT_KINDS


class ChangeEffectRow(BaseModel):
    """One proposed effect of one contract change (EST-17; 7.13 contract_change_effect):
    change_no is the CC-<NNNN> the Change slot names; kind and ref say what is affected (a
    T1 row ID, Item ID, package ID, the T1 row of an altered clause, or schedule text); and
    its citations. No status, approval or price field: the Contracts Lead accepts (7.13)."""

    model_config = ConfigDict(extra="forbid")

    change_no: str
    kind: EffectKindOut
    ref: str
    description: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class ChangeImpactOut(TaskOutput):
    effects: list[ChangeEffectRow]


# --- B78a: EST-18 Wage determination read, EST-19 RFI draft, EST-20 Meeting notes ---------


class WageRateRow(BaseModel):
    """One classification read from a wage determination or state rate sheet (EST-18; 4D.6
    wage_decision header fields + one wage_rate row). Base rate and fringe are copied as
    printed, each citing its page; no total, burden, status or approval field (7.8: the
    program computes totals and gate G-5 decides which determination governs)."""

    model_config = ConfigDict(extra="forbid")

    source_doc_id: str  # the T2 Doc ID of the determination read
    issuing_authority: Literal["Federal", "State", "Local"] = "Federal"  # 7.4h
    identifier: str
    modification_no: str
    locality: str = ""
    construction_type: str = ""
    published_date: str = ""  # ISO date, "" = Unknown
    classification: str
    base_rate: TrackedOut = Field(default_factory=_unknown)
    fringe: TrackedOut = Field(default_factory=_unknown)
    citations: list[CitationOut] = Field(default_factory=list)


class WageReadOut(TaskOutput):
    model_config = ConfigDict(extra="forbid")

    rates: list[WageRateRow]


class RfiDraftRow(BaseModel):
    """One draft T8 RFI for one recorded missing or Unknown input (EST-19): subject is the
    Missing Inputs panel field_key it answers. No owner, date, status or response field: a
    person fills those once the RFI is created."""

    model_config = ConfigDict(extra="forbid")

    subject: str
    rfi_id: str
    doc_id: str = ""
    location: str = ""
    question: str
    conflict_between: str = ""
    impact_quantity: str = ""
    suggested_resolution: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class RfiDraftOut(TaskOutput):
    model_config = ConfigDict(extra="forbid")

    rfis: list[RfiDraftRow]


class NoteAssumption(BaseModel):
    """A 7.4f qualification of kind Assumption proposed from the notes."""

    model_config = ConfigDict(extra="forbid")

    qual_id: str
    text: str
    applies_to: str = ""


class NoteEvent(BaseModel):
    """A T3 calendar event proposed from the notes (event is one of the eight T3 values)."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    event: str
    controlling_source: str = ""
    due_date: str = ""  # ISO date, "" = Unknown
    due_time: str = ""  # HH:MM, "" = Unknown


class NoteRequirement(BaseModel):
    """A T1 compliance row proposed from the notes; written Not verified (as EST-05)."""

    model_config = ConfigDict(extra="forbid")

    req_id: str
    obligation: str
    section_page_clause: str = ""
    responsible_role: str = ""
    due_date: str = ""
    due_time: str = ""
    proof_required: str = ""


NoteKind = Literal["RFI", "Assumption", "Calendar event", "Compliance row"]
_NOTE_PART = {
    "RFI": "rfi",
    "Assumption": "assumption",
    "Calendar event": "event",
    "Compliance row": "requirement",
}


class NoteRow(BaseModel):
    """One proposal from meeting or site-visit notes (EST-20): kind names the one part that
    is filled. Citations must name the notes document (checked when it is accepted)."""

    model_config = ConfigDict(extra="forbid")

    kind: NoteKind
    rfi: ConflictRfi | None = None
    assumption: NoteAssumption | None = None
    event: NoteEvent | None = None
    requirement: NoteRequirement | None = None
    citations: list[CitationOut] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_part(self) -> NoteRow:
        filled = [p for p in _NOTE_PART.values() if getattr(self, p) is not None]
        if filled != [_NOTE_PART[self.kind]]:
            raise ValueError(f"kind {self.kind} fills {_NOTE_PART[self.kind]} and nothing else")
        return self


class NotesOut(TaskOutput):
    model_config = ConfigDict(extra="forbid")

    proposals: list[NoteRow]


# --- B78b: EST-21 Cost codes, EST-22 Qualifications draft, EST-24 Debrief summary ---------

# The bid's cost-code list for the call being checked (costtask registers the lookup: the
# list of the bid whose start is running). None = no list in context (a person's edit,
# checked again by the writer).
COST_CODE_LIST: list[Callable[[], frozenset[str] | None]] = []


class CostCodeRow(BaseModel):
    """One proposed cost code for one T5 line with no code (EST-21). cost_code "" = the line
    cannot be matched and stays Unknown. A code outside the bid's cost-code list fails the
    schema check (AT-E34)."""

    model_config = ConfigDict(extra="forbid")

    item_id: str
    cost_code: str = ""
    citations: list[CitationOut] = Field(default_factory=list)

    @field_validator("cost_code")
    @classmethod
    def _in_list(cls, value: str) -> str:
        code = " ".join(value.split()).upper()
        allowed = COST_CODE_LIST[0]() if COST_CODE_LIST else None
        if code and allowed is not None and code not in allowed:
            raise ValueError(f"cost code {code} is not in the bid's cost-code list")
        return code


class CostCodesOut(TaskOutput):
    model_config = ConfigDict(extra="forbid")

    lines: list[CostCodeRow]


RecordKind = Literal["Assumption", "Exclusion", "RFI", "Scope map"]


class RecordCite(BaseModel):
    """A bid record a qualifications-draft item rests on (7.4f): an Assumption (qual_id), an
    Exclusion (exclusion_id), an open RFI (rfi_id) or a scope-map row (the Item ID)."""

    model_config = ConfigDict(extra="forbid")

    record: RecordKind
    record_id: str


class QualDraftRow(BaseModel):
    """One draft clarification or exclusion for the bid package (EST-22), with the records
    it cites. No status, approval or price field; the draft changes nothing (7.8)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["Clarification", "Exclusion"]
    text: str
    records: list[RecordCite] = Field(default_factory=list)
    citations: list[CitationOut] = Field(default_factory=list)


class QualDraftOut(TaskOutput):
    model_config = ConfigDict(extra="forbid")

    items: list[QualDraftRow]


LessonSource = Literal["Debrief", "Award document", "Variance report"]


class LessonRow(BaseModel):
    """One proposed lesson learned (EST-24, 7.4e lesson) and the source it cites. No owner:
    the Bid Manager who accepts it is recorded as its owner (4D.4 F "owner required")."""

    model_config = ConfigDict(extra="forbid")

    lesson_id: str
    lesson: str
    action: str = ""
    source: LessonSource
    citations: list[CitationOut] = Field(default_factory=list)


class DebriefOut(TaskOutput):
    model_config = ConfigDict(extra="forbid")

    lessons: list[LessonRow]


class MessageDraftRow(BaseModel):
    """The draft invitation or reminder email to one supplier (EST-23, 7.9c): subject and text
    only. No recipient, attachment, status, schedule or price field: the estimator reviews the
    text in the compose form and alone presses Send (7.8, 7.9c)."""

    model_config = ConfigDict(extra="forbid")

    subject: str
    body: str

    @field_validator("subject", "body")
    @classmethod
    def _filled(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a draft needs a subject and text")
        return value


class MessageDraftOut(TaskOutput):
    model_config = ConfigDict(extra="forbid")

    drafts: list[MessageDraftRow]

    @model_validator(mode="after")
    def _one(self) -> MessageDraftOut:
        if len(self.drafts) != 1:
            raise ValueError("EST-23 returns exactly one draft")
        return self
