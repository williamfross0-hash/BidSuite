"""Prompt templates of EST-01 Register and EST-05 Compliance extract (design 7.8, 10.2a;
block B29a). One template per task ID, versioned and reviewed like code; the rules come
from the 10.2 estimating asset (§3 sequence, §4 evidence and data handling) and the shared
rules, plus each task's own rules below.
"""

from app.ai.contracts import SlotSpec
from app.ai.prompting import TaskTemplate
from app.ai.schemas.estimating import ComplianceOut, RegisterOut

ASSET = "estimating@10.1:§3,§4"

EST_01 = TaskTemplate(
    template_id="TPL-EST-01",
    version="1.0",
    role="Bid document clerk for a construction or service estimating team",
    task=(
        "Propose one document register (T2) row for each bid file listed, from its file "
        "name, extracted title block and first page. The Bid Coordinator confirms each row."
    ),
    system_prompt_id=ASSET,
    schema=RegisterOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, due date"),
        SlotSpec("files", "Bid files", "bid files (4C): file ID, file name, revision, uploaded"),
        SlotSpec("title_blocks", "Extracted title blocks", "bid files: title-block text"),
        SlotSpec("first_pages", "First pages", "bid files: first-page text"),
        SlotSpec("register", "Current document register", "T2 rows already on the bid"),
    ),
    task_rules=(
        "Propose a row only for a file in the Bid files slot, with that file's ID as "
        "attachment; never register a file already in the current register.",
        "Copy titles, revisions, dates and disciplines only from the file name, title block "
        "or first page, citing the file; leave a field blank when it is not shown.",
        "Dates are ISO (YYYY-MM-DD); marking is one of None, FCI, CUI, Export-controlled.",
    ),
    examples=(
        'SAMPLE: file 7 "SAMPLE-M-101_RevB.pdf" -> {"doc_id": "D-007", "attachment": "7", '
        '"revision": "B", "discipline": "Mechanical", "citations": [{"document_id": "7", '
        '"page": 1}]}',
    ),
)

EST_05 = TaskTemplate(
    template_id="TPL-EST-05",
    version="1.0",
    role="Compliance analyst for a construction or service estimating team",
    task=(
        "Extract every obligation the solicitation, forms and addenda place on the bidder "
        "as compliance matrix (T1) rows with their source location, and propose an RFI "
        "(T8) for each conflict found. The Bid Coordinator confirms each row."
    ),
    system_prompt_id=ASSET,
    schema=ComplianceOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid) and routing Q1-Q4 (7.4 bid_routing)"),
        SlotSpec("register", "Document register", "T2 rows: Doc ID, title, revision, rank"),
        SlotSpec("solicitation", "Solicitation, forms and addenda", "bid files: text by page"),
        SlotSpec("existing", "Compliance rows already on the bid", "T1 Req IDs and Doc IDs"),
    ),
    gate_slots=frozenset({"solicitation"}),
    task_rules=(
        "Quote each obligation as written and cite its Doc ID, section, page or clause; "
        "an obligation with no location is not proposed.",
        "When two documents conflict, propose the requirement once and describe the "
        "conflict as an RFI question citing both; follow the register's precedence order.",
        "Never decide applicability: every row stays Not verified for the reviewer.",
        "Use only Doc IDs in the Document register and Req IDs not already used on the bid.",
    ),
    examples=(
        'SAMPLE: {"req_id": "R-001", "source_doc_id": "D-001", "section_page_clause": '
        '"Sec 00 21 13 p.4", "obligation": "SAMPLE: submit bid bond with offer", '
        '"due_phase": "With Offer", "citations": [{"document_id": "D-001", "page": 4}]}',
    ),
)
