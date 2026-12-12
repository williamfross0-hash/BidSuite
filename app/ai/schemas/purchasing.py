"""Response schemas of the Purchasing extraction tasks PUR-01 and PUR-02 (design 9.1, 9.2a,
10.2a "Schemas"; block B46a).

PUR-01 rows carry the 9.2a Purchasing "Technical requirements" fields of one Item ID
(ItemRequirement) plus the mandatory seller the contract names for it (9.2a Quotes,
"Mandatory seller (Quote 1)": the seller and its requirement source). PUR-02 rows carry the
Flowdowns fields the documents settle (9.2a §12: package, recipient type, clause number and
title, source, trigger). No applicability, status, approval, price or reviewer field: people
decide those (5.4, 9.2b flowdown.applies stays Not verified).

TODO(design): 9.1 names "specialty-metals and counterfeit-parts restrictions" for PUR-01 but
9.2a has no field for them: they go in domestic_content ("domestic-content and
prohibited-source determination").
"""

from pydantic import BaseModel, Field

from app.ai.schemas import CitationOut, TaskOutput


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
