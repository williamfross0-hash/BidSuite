"""Response schema of AI task SVC-01, service-quote requirements and flowdowns (design 7.11
step 2, 9.6, 10.2a "Schemas"; block B33b).

Each row carries the T1 columns (7.4c) readable from a customer RFQ or PO, the T1 "Linked
Item IDs" (the quote's SVC- lines the requirement applies to) and, for a quality deliverable
(9.6: certificate of conformance, test report, FAI, CDRL), the T5-S column W value it adds to
those lines. No applicability, price, cost, status or reviewer field: people decide those.

TODO(design): 7.11 step 2 names the kinds of requirement (quality clauses, cleanliness and
test requirements, packaging, certification, FAI) but T1 has no column for the kind: the
obligation text carries it, and only a deliverable gets a field (T5-S W).
"""

from pydantic import BaseModel, Field

from app.ai.schemas import CitationOut, TaskOutput


class ServiceReqRow(BaseModel):
    """One proposed T1 row for a service quote, with its page citations (7.11 step 2)."""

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
    proof_required: str = ""
    schedule_impact: str = ""
    destination: str = ""
    item_ids: list[str] = Field(default_factory=list)  # T1 Linked Item IDs (SVC- lines)
    deliverable: str = ""  # T5-S W: CoC, Test Report, FAI or CDRL; "" = none
    citations: list[CitationOut] = Field(default_factory=list)


class ServiceReqOut(TaskOutput):
    requirements: list[ServiceReqRow]
