"""Prompt templates of the Purchasing extraction tasks PUR-01 (item requirements), PUR-02
(flowdown clauses), PUR-03 (submittals and deliverables) and PUR-04 (sources and
exceptions) of Initial Build, and PUR-05 (supplier research) of Update and Source (design
9.1, 9.2a, 9.4, 9.6, 10.2a; blocks B46a, B46b, B46c1). The rules come from the 10.2
purchasing asset (Purchasing §2 apply the contract requirements, §3 extract the purchasing
scope, §4 sourcing and submittals kept apart, §8 mandatory suppliers, §12 flowdowns) and the
shared rules, plus each task's own rules below.

Every purchasing extraction call is filled (9.1 note) with the contract documents, the
takeoff and awarded estimate data by Item ID, the Search_Mode and vendor list, the open
Exceptions and the flowdown clauses that apply to the item.

TODO(design): 10.2a gives no version for the PUR templates: 1.0.
"""

from app.ai.contracts import SlotSpec
from app.ai.esttemplates import NO_STATUS, NO_TOTALS
from app.ai.prompting import TaskTemplate
from app.ai.schemas.purchasing import (
    FlowdownOut,
    ItemReqOut,
    SourceFindingOut,
    SubmittalReqOut,
    SupplierOfferOut,
)
from app.purchasing.aiaccept import FINDING_KINDS
from app.purchasing.contracts import (
    EvidenceType,
    FallbackReason,
    RecipientType,
    SearchMode,
    SourceRestriction,
)
from app.purchasing.models import DeliverableType

ITEM_ASSET = "purchasing@10.1:§2,§3,§4,§8"
FLOWDOWN_ASSET = "purchasing@10.1:§2,§12"
SUBMITTAL_ASSET = "purchasing@10.1:§2,§4,§11"
SOURCES_ASSET = "purchasing@10.1:§2,§12"
RESEARCH_ASSET = "purchasing@10.1:§7,§8,§9,§10"

# The 9.1 note slots every purchasing extraction template carries.
PURCHASING_SLOTS = (
    SlotSpec("bid", "Bid record", "awarded bid (7.4 bid): bid type, routing Q1-Q4"),
    SlotSpec("register", "Document register", "T2 rows: Doc ID, title, revision, precedence"),
    SlotSpec("contract", "Contract documents", "bid files of the award: text by Doc ID and page"),
    SlotSpec("items", "Purchasing items", "purchasing_item by Item ID: takeoff and estimate"),
    SlotSpec("search", "Search_Mode and Vendors list", "Vendors!B2 and vendor rows (9.2a)"),
    SlotSpec("exceptions", "Open Exceptions", "purchasing_exception rows not Closed"),
    SlotSpec("flowdowns", "Flowdown clauses on record", "flowdown rows by package (9.2b)"),
)

PACKAGES = SlotSpec("packages", "Packages", "po_package rows (9.2b)")

CITE_PAGES = (
    "Quote each requirement as the contract states it and cite its Doc ID and page; a "
    "requirement with no page is not proposed (10.4 2)."
)
NOT_VERIFIED = "Every row stays Not verified until Purchasing staff accept it (9.1)."

PUR_01 = TaskTemplate(
    template_id="TPL-PUR-01",
    version="1.0",
    role="Purchasing analyst reading an awarded contract's documents",
    task=(
        "For each Item ID, extract the technical and purchasing requirements the contract "
        "documents state: specifications, approved or mandatory sellers, specialty-metals and "
        "counterfeit-parts restrictions, with citations. Name the mandatory seller and the "
        "clause that requires it; the program places it in Quote slot 1."
    ),
    system_prompt_id=ITEM_ASSET,
    schema=ItemReqOut,
    slots=PURCHASING_SLOTS,
    gate_slots=frozenset({"contract"}),
    task_rules=(
        CITE_PAGES,
        "Use only Item IDs in the Purchasing items and Doc IDs in the Document register; "
        "never create an Item ID.",
        "Source restriction is one of: " + "; ".join(e.value for e in SourceRestriction) + ".",
        "Name a mandatory seller only when a contract clause or approval record requires it, "
        "and give that clause as requirement_source (Purchasing §8).",
        "Equivalents are alternatives, never silent replacements (Purchasing §4).",
        "Set search_restricted true for CUI or export-controlled details; leave it null when "
        "the documents do not say (Purchasing §0).",
        NOT_VERIFIED,
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"item_id": "MP-0001", "manufacturer": "SAMPLE Valve Co", "model_number": '
        '"SAMPLE-V100", "source_restriction": "Required manufacturer/model", '
        '"mandatory_seller": "SAMPLE Supply One", "requirement_source": "SAMPLE clause H-5", '
        '"citations": [{"document_id": "D-001", "page": 4}]}',
    ),
)

PUR_02 = TaskTemplate(
    template_id="TPL-PUR-02",
    version="1.0",
    role="Contracts analyst for an awarded contract's subcontracts and purchase orders",
    task=(
        "List the FAR, DFARS, export-control and customer clauses that must pass to each "
        "package, with the trigger that makes each one apply, for the Flowdowns sheet."
    ),
    system_prompt_id=FLOWDOWN_ASSET,
    schema=FlowdownOut,
    slots=(*PURCHASING_SLOTS, PACKAGES),
    gate_slots=frozenset({"contract"}),
    task_rules=(
        CITE_PAGES,
        "Use only package IDs in Packages and Doc IDs in the Document register; never repeat "
        "a clause already on record for the same package.",
        "Recipient type is one of: " + "; ".join(e.value for e in RecipientType) + ".",
        "Give the clause number and title exactly as the contract prints them; never supply "
        "a clause, version or threshold the documents do not state.",
        "Never decide whether a clause applies: a person decides each one (9.2b).",
        NOT_VERIFIED,
        NO_STATUS,
    ),
    examples=(
        'SAMPLE: {"package_id": "PO-SAMPLE-1", "clause_number": "SAMPLE 52.000-1", '
        '"clause_title": "SAMPLE clause", "recipient_type": "Supplier", "trigger": "SAMPLE '
        'order over the threshold", "citations": [{"document_id": "D-001", "page": 9}]}',
    ),
)

PUR_03 = TaskTemplate(
    template_id="TPL-PUR-03",
    version="1.0",
    role="Purchasing analyst listing an awarded contract's submittals and deliverables",
    task=(
        "List the submittals and deliverables the contract documents require for each "
        "package, including CDRL items (DD 1423) and First Article Inspection (AS9102), "
        "for the Submittals sheet, with the Item IDs or package each one covers."
    ),
    system_prompt_id=SUBMITTAL_ASSET,
    schema=SubmittalReqOut,
    slots=(
        *PURCHASING_SLOTS,
        PACKAGES,
        SlotSpec("submittals", "Submittals on record", "current submittal rows (9.2b)"),
    ),
    gate_slots=frozenset({"contract"}),
    task_rules=(
        CITE_PAGES,
        "Use only Item IDs in the Purchasing items, package IDs in Packages and Doc IDs in "
        "the Document register; leave submittal_id blank for a new submittal, or give the ID "
        "of a submittal on record that this row updates.",
        "Deliverable type is one of: " + "; ".join(e.value for e in DeliverableType) + ".",
        "A CDRL item is one row per data item, with the frequency and distribution its "
        "DD 1423 states; an FAI row names the customer PO that requires it (9.6).",
        "Never give a date, review status or approval: people record those (5.3).",
        NOT_VERIFIED,
        NO_STATUS,
    ),
    examples=(
        'SAMPLE: {"deliverable_type": "CDRL item (DD 1423)", "title": "SAMPLE test report", '
        '"cdrl_frequency": "SAMPLE once", "package_id": "PO-SAMPLE-1", "citations": '
        '[{"document_id": "D-001", "page": 12}]}',
    ),
)

PUR_04 = TaskTemplate(
    template_id="TPL-PUR-04",
    version="1.0",
    role="Purchasing analyst tracing an awarded contract's requirements to their sources",
    task=(
        "Link each extracted requirement (item requirement, submittal or flowdown on "
        "record) to its source document in Sources, and report each conflict between "
        "documents, missing information and requirement that no item covers."
    ),
    system_prompt_id=SOURCES_ASSET,
    schema=SourceFindingOut,
    slots=(
        *PURCHASING_SLOTS,
        SlotSpec(
            "requirements",
            "Extracted requirements",
            "item_requirement, current submittal and flowdown rows by ID",
        ),
        SlotSpec("sources", "Sources", "Sources rows: T2 and mapped Sheet Register (9.2a)"),
    ),
    gate_slots=frozenset({"contract"}),
    task_rules=(
        CITE_PAGES,
        "Kind is one of: " + "; ".join(FINDING_KINDS) + ".",
        "A Source link names one record of Extracted requirements (record_type Item, "
        "Submittal or Flowdown and its ID) and cites its Document ID and PDF page, with the "
        "printed page, spec paragraph or sheet/detail where the document shows one (9.2a).",
        "A Conflict cites every document that disagrees; Missing information names what is "
        "missing; Not covered quotes the requirement no Purchasing item covers.",
        "Never resolve a conflict or choose between documents: a person decides (9.2a).",
        NOT_VERIFIED,
        NO_STATUS,
    ),
    examples=(
        'SAMPLE: {"kind": "Conflict", "description": "SAMPLE spec and SAMPLE drawing name '
        'different valve models", "affected": ["Item MP-0001"], "citations": '
        '[{"document_id": "D-001", "page": 4}, {"document_id": "D-002", "page": 1}]}',
    ),
)

PUR_05 = TaskTemplate(
    template_id="TPL-PUR-05",
    version="1.0",
    role="Purchasing researcher finding public supplier offers for an awarded contract",
    task=(
        "For each open item, research up to three distinct legal selling entities under "
        "the Search_Mode, rank their offers and draft a request for quotation (RFQ) to each "
        "from public information only, for the Quotes sheet."
    ),
    system_prompt_id=RESEARCH_ASSET,
    schema=SupplierOfferOut,
    slots=(
        SlotSpec("bid", "Bid record", "awarded bid (7.4 bid): bid type, routing Q1-Q4"),
        SlotSpec("register", "Document register", "T2 rows: Doc ID, title, revision, precedence"),
        SlotSpec(
            "items",
            "Open items to research",
            "purchasing_item not Keep/Exclude, not "
            "SearchRestricted: requirements, quantity, latest order date, free slots",
        ),
        SlotSpec("search", "Search_Mode and Vendors list", "Vendors!B2 and vendor rows (9.2a)"),
        SlotSpec("exceptions", "Open Exceptions", "purchasing_exception rows not Closed"),
    ),  # fmt: skip
    task_rules=(
        "Search only within the Search_Mode: " + "; ".join(m.value for m in SearchMode) + ". "
        "Vendors list only never names a seller outside the list; Do not use sellers, their "
        "aliases and marketplace listings are never offered (Purchasing §7).",
        "Offer only Item IDs in Open items to research and only their free slots; never "
        "replace a locked, reserved or closed slot.",
        "Offers for one item are distinct legal selling entities; branches, websites or "
        "listings of one seller count once (Purchasing §9).",
        "Evidence type is one of: " + "; ".join(e.value for e in EvidenceType) + ". A "
        "published price is not a formal quotation; give the product or supplier page as "
        "source_url and leave any price the page does not show null (Unknown).",
        "An outside-list offer under Prioritize gives a fallback reason, one of: "
        + "; ".join(f.value for f in FallbackReason)
        + ".",
        "Rank by ability to meet the latest order date, then comparable delivered cost when "
        "known, then reliability of availability and evidence; mark eligibility Conditional "
        "where evidence is missing (Purchasing §9).",
        "An RFQ draft uses only public information and the item's own requirements; it never "
        "names another supplier or carries another supplier's price or quote number (5.6).",
        NOT_VERIFIED,
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"item_id": "MP-0001", "slot": 2, "rank": 1, "supplier_name": "SAMPLE '
        'Supply Two", "evidence_type": "Publicly listed price", "fallback_reason": "Too few '
        'suppliers", "unit_price": {"value": "11.75"}, "selling_unit": "EA", "source_url": '
        '"https://sample.invalid/valve", "ranking_reason": "SAMPLE in stock", "rfq_draft": '
        '"SAMPLE: please quote 4 EA SAMPLE-V100"}',
    ),
)

TEMPLATES = {t.template_id: t for t in (PUR_01, PUR_02, PUR_03, PUR_04, PUR_05)}
