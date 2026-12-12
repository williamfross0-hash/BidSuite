"""Prompt templates of the Purchasing extraction tasks PUR-01 (item requirements) and PUR-02
(flowdown clauses) (design 9.1, 9.2a, 9.4, 10.2a; block B46a). The rules come from the 10.2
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
from app.ai.schemas.purchasing import FlowdownOut, ItemReqOut
from app.purchasing.contracts import RecipientType, SourceRestriction

ITEM_ASSET = "purchasing@10.1:§2,§3,§4,§8"
FLOWDOWN_ASSET = "purchasing@10.1:§2,§12"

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
    slots=(*PURCHASING_SLOTS, SlotSpec("packages", "Packages", "po_package rows (9.2b)")),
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

TEMPLATES = {PUR_01.template_id: PUR_01, PUR_02.template_id: PUR_02}
