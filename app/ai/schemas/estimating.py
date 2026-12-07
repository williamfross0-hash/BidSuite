"""Response schemas of EST-01 Register and EST-05 Compliance extract (design 7.8, 10.2a
"Schemas"; block B29a).

Each row carries fields of its target record, named as that record's grid columns (T2
document register, T1 compliance matrix, T8 RFI log; 7.4c, B19a/B19b), as text the grid
parses, with the row's citations. No field the target record does not have. Fields a
person fills (reviewer, review date, owner, Item IDs, money) and system fields are left out:
the grid's own defaults or blanks (Unknown) apply when the row is accepted.

TODO(design): 7.8 does not say which T1/T2 columns the model proposes; the columns it can
read from the documents are used. EST-05 Applicability is not in the schema: every
accepted row is written "Not verified" (7.4c T1 rule: Applicable or Inapplicable needs a
reviewer and review date, which a person enters).
"""

from pydantic import BaseModel, Field

from app.ai.schemas import CitationOut, TaskOutput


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
