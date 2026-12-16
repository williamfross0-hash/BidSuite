"""Response schemas of the Purchasing extraction tasks PUR-01 to PUR-04 (design 9.1, 9.2a,
9.6, 10.2a "Schemas"; blocks B46a, B46b).

PUR-01 rows carry the 9.2a Purchasing "Technical requirements" fields of one Item ID
(ItemRequirement) plus the mandatory seller the contract names for it (9.2a Quotes,
"Mandatory seller (Quote 1)": the seller and its requirement source). PUR-02 rows carry the
Flowdowns fields the documents settle (9.2a §12: package, recipient type, clause number and
title, source, trigger). No applicability, status, approval, price or reviewer field: people
decide those (5.4, 9.2b flowdown.applies stays Not verified).

PUR-03 rows carry the Submittals identity fields the documents settle (9.2a §11, 9.6: the
deliverable type, CDRL frequency and distribution, the customer PO requiring FAI, the T1
requirement) and the Item IDs or package it covers; no status, date or approval (5.3).
PUR-04 rows either link an extracted requirement (an Item, Submittal or Flowdown record) to
its source document in Sources, cited as Document ID plus PDF page and printed page, spec
paragraph or sheet/detail (9.2a §12), or describe one Exception: a conflict, missing
information or a requirement no item covers (9.1).

PUR-05 (Update and Source, B46c1) rows carry one researched supplier offer for one open
Item ID (9.2a Quotes: Identity and contacts, Product and eligibility, the public Price and
order basis fields, Delivery and terms, Recommendation), with the source URL it was read
from and a drafted RFQ built from public information only. No quote number, approval,
selection or status: people decide those (5.3, 9.2a Decision).

PUR-06 (B52c) rows carry the 9.8 award record fields a draft may propose for one package:
the basis, the price-reasonableness method, the narrative and a sole-source justification,
with citations of the package's quotes, items or ROM. No competing-quote list (the program
takes it from the Quotes slots), approval, status or price: people decide those (9.8, 5.4).

PUR-07 (B75d) rows carry one 9.8a back-to-back checklist row of one package (terms_item): the
row number, the package's value, the prime's value, the result and its reason, with citations.
No materiality (the bid team sets it), approval, status or price: the Contracts Lead accepts
each row and alone approves a difference (9.8a).

PUR-08 (B81c) rows carry one line of a submittal check matrix (9.6): one accepted PUR-01
requirement of the submittal's Item IDs, the answer Met, Not met or Cannot tell, the
requirement's citation and the submittal page that supports the answer. No status, approval
or price: a person accepts each row and alone moves the submittal's status (5.3).

TODO(design): 9.1 names "specialty-metals and counterfeit-parts restrictions" for PUR-01 but
9.2a has no field for them: they go in domestic_content ("domestic-content and
prohibited-source determination").
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.schemas import CitationOut, TaskOutput, TrackedOut
from app.purchasing.models import AwardBasis, PriceMethod


class ItemReqRow(BaseModel):
    """One Item ID's technical and purchasing requirements as the documents state them."""

    item_id: str
    manufacturer: str = ""
    model_number: str = ""
    required_attributes: str = ""  # size, capacity, material, finish, rating, voltage, …
    acceptable_manufacturers: str = ""
    source_restriction: str = ""  # one of the 9.2a values; "" = not stated
    mandated_seller: str = ""  # mandated seller/channel
    substitution_conditions: str = ""
    domestic_content: str = ""  # domestic content, prohibited sources, specialty metals, …
    search_restricted: bool | None = None  # None = Unknown
    mandatory_seller: str = ""  # the seller the contract requires: Quote slot 1 (9.1)
    requirement_source: str = ""  # the clause or approval record that makes it mandatory
    citations: list[CitationOut] = Field(default_factory=list)


class ItemReqOut(TaskOutput):
    items: list[ItemReqRow]


class FlowdownRow(BaseModel):
    """One clause that must pass to one package, with its trigger (9.2a §12, 9.4)."""

    package_id: str
    clause_number: str
    clause_title: str = ""
    recipient_type: str = ""  # Supplier, Subcontractor or Lower tier; "" = not stated
    trigger: str = ""  # threshold, work type, CUI/FCI, …
    source_doc_id: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class FlowdownOut(TaskOutput):
    flowdowns: list[FlowdownRow]


class SubmittalReqRow(BaseModel):
    """One required submittal or deliverable for a package (9.2a §11, 9.6). submittal_id is
    blank for a new one, or the ID of a current submittal on record that this one updates."""

    submittal_id: str = ""
    deliverable_type: str  # one of the 9.6 types (DeliverableType)
    title: str
    spec_section: str = ""
    drawing_ref: str = ""
    required_deliverable: str = ""
    sd_designation: str = ""
    government_approval: bool | None = None  # None = Unknown
    cdrl_frequency: str = ""  # CDRL (DD 1423)
    cdrl_distribution: str = ""
    customer_po: str = ""  # FAI: the customer PO that requires it
    customer_req_id: str = ""  # the T1 requirement row it answers
    package_id: str = ""
    item_ids: list[str] = Field(default_factory=list)
    citations: list[CitationOut] = Field(default_factory=list)


class SubmittalReqOut(TaskOutput):
    submittals: list[SubmittalReqRow]


class SourceFindingRow(BaseModel):
    """One PUR-04 finding: a Source link, or a Conflict, Missing information or Not covered
    Exception (9.1). record_type / record_id name the requirement (Item, Submittal or
    Flowdown); affected lists further "<record type> <ID>" records an Exception concerns."""

    kind: str  # Source link, Conflict, Missing information, Not covered
    record_type: str = ""
    record_id: str = ""
    printed_page: str = ""
    spec_paragraph: str = ""
    sheet_detail: str = ""
    description: str = ""
    consequence: str = ""
    affected: list[str] = Field(default_factory=list)
    citations: list[CitationOut] = Field(default_factory=list)


class SourceFindingOut(TaskOutput):
    findings: list[SourceFindingRow]


class SupplierOfferRow(BaseModel):
    """One PUR-05 offer: a distinct legal selling entity for one open item (9.1, 9.2a
    Quotes). slot is the free Quote slot (1-3) it is proposed for; rank 1 is the best offer
    for the item (ranking_reason says why, Purchasing §9)."""

    item_id: str
    slot: int
    rank: int
    supplier_name: str  # legal selling entity
    vendor_id: str = ""  # the Vendors list ID when the seller is listed
    contact: str = ""
    email: str = ""
    telephone: str = ""
    address: str = ""
    website: str = ""
    rfq_url: str = ""
    us_presence: str = ""
    manufacturer: str = ""
    model_number: str = ""
    seller_sku: str = ""
    match: str = ""  # exact / alternative
    deviations: str = ""
    evidence_type: str  # one of the 9.2a evidence types
    fallback_reason: str = ""  # outside-list offer under Prioritize (9.2a)
    unit_price: TrackedOut = Field(default_factory=TrackedOut)  # per selling unit
    currency: str = ""
    selling_unit: str = ""
    lead_time: TrackedOut = Field(default_factory=TrackedOut)  # calendar days
    availability: str = ""
    source_url: str = ""  # product or supplier page read (Purchasing §9)
    eligibility: str = ""  # e.g. Conditional where evidence is missing
    ranking_reason: str = ""
    missing_evidence: str = ""
    rfq_draft: str = ""  # RFQ text from public information only (9.1)


class SupplierOfferOut(TaskOutput):
    offers: list[SupplierOfferRow]


class AwardDraftRow(BaseModel):
    """One PUR-06 draft of a package's award record (9.8): basis and price-reasonableness
    narrative with citations. Extra fields are refused: a draft cannot carry an approval,
    a status or a price."""

    model_config = ConfigDict(extra="forbid")

    package_id: str
    basis: AwardBasis
    price_method: PriceMethod
    narrative: str
    sole_source_justification: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class AwardDraftOut(TaskOutput):
    drafts: list[AwardDraftRow]


TermsResultOut = Literal["Match", "Different", "Not applicable", "Unknown"]  # TermsResult


class TermsCompareRow(BaseModel):
    """One PUR-07 proposal for one back-to-back checklist row of one package (9.8a). Extra
    fields are refused: a proposal cannot carry a materiality, an approval, a status or a
    price."""

    model_config = ConfigDict(extra="forbid")

    package_id: str
    seq: int
    package_value: str = ""
    prime_value: str = ""
    result: TermsResultOut
    reason: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class TermsCompareOut(TaskOutput):
    comparisons: list[TermsCompareRow]


SubmittalAnswerOut = Literal["Met", "Not met", "Cannot tell"]  # SubmittalAnswer (9.6)


class SubmittalCheckRow(BaseModel):
    """One PUR-08 matrix row (9.6): a requirement, the answer and both citations (the
    requirement's citation and the submittal page). Extra fields are refused: a row cannot
    carry a status, an approval or a price."""

    model_config = ConfigDict(extra="forbid")

    requirement_id: str
    answer: SubmittalAnswerOut
    reason: str = ""
    requirement_citations: list[CitationOut] = Field(default_factory=list)
    submittal_citations: list[CitationOut] = Field(default_factory=list)


class SubmittalCheckOut(TaskOutput):
    matrix: list[SubmittalCheckRow]
