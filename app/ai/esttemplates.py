"""Prompt templates of EST-01 Register and EST-05 Compliance extract (design 7.8, 10.2a;
blocks B29a, and B29b for EST-02 Missing inputs, EST-03 Bid/no-bid draft and EST-04 Route).
One template per task ID, versioned and reviewed like code; the rules come
from the 10.2 estimating asset (§3 sequence, §4 evidence and data handling) and the shared
rules, plus each task's own rules below.
"""

from app.ai.contracts import SlotSpec
from app.ai.prompting import TaskTemplate
from app.ai.schemas.estimating import (
    BidNoBidOut,
    ComplianceOut,
    MissingOut,
    RegisterOut,
    RouteOut,
)

ASSET = "estimating@10.1:§3,§4"
STEP1_ASSET = "estimating@10.1:§1,§2,§4"  # operating mode, routing, evidence rules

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

EST_02 = TaskTemplate(
    template_id="TPL-EST-02",
    version="1.0",
    role="Bid intake analyst for a construction or service estimating team",
    task=(
        "Merge the registry gaps, the other AI tasks' missing inputs and the solicitation's "
        "requirements into one prioritized list of missing inputs, most urgent first "
        "(4D.7 4). The Bid Manager accepts each line."
    ),
    system_prompt_id=STEP1_ASSET,
    schema=MissingOut,
    slots=(
        SlotSpec("bid", "Bid record and routing", "bid record (7.4 bid) and bid_routing Q1-Q4"),
        SlotSpec("register", "Document register", "T2 rows: Doc ID, title, revision, rank"),
        SlotSpec("gaps", "Registry gaps", "Missing Inputs panel (4D.2 5): field, step, owner"),
        SlotSpec("ai_missing", "Missing inputs found by AI tasks", "ai_call_log on this bid"),
        SlotSpec("requirements", "Solicitation requirements", "T1 rows: Req ID, obligation"),
    ),
    task_rules=(
        "List each missing input once; use the registry field key when the input is a "
        "registry gap, otherwise a short snake_case key of your own.",
        "Order the list by the step that needs the input, earliest first; give the step "
        "number only when the inputs show it.",
        "Never propose a value or a default for a missing input, and never contact the "
        "buyer, a prime or a supplier: questions to outside parties are drafted as RFIs.",
    ),
    examples=(
        'SAMPLE: {"field_key": "bid_security_requirement", "label": "Bid security", '
        '"owner": "Bid Coordinator", "step": 2, "why_needed": "SAMPLE: bond form not found", '
        '"document_hint": "Instructions to bidders", "citations": [{"document_id": "D-001", '
        '"page": 4}]}',
    ),
)

EST_03 = TaskTemplate(
    template_id="TPL-EST-03",
    version="1.0",
    role="Bid/no-bid analyst for a construction or service estimating team",
    task=(
        "Draft the reasons to bid, to hold or to decline this opportunity from the "
        "company's eligibility, its capacity and the bid calendar. You do not decide: the "
        "Bid Manager decides bid or no bid."
    ),
    system_prompt_id=STEP1_ASSET,
    schema=BidNoBidOut,
    slots=(
        SlotSpec("bid", "Bid record and routing", "bid record (7.4 bid) and bid_routing"),
        SlotSpec(
            "eligibility",
            "Eligibility",
            "company licences, certifications, the unit's registration and the size status "
            "for the bid's NAICS (4B)",
        ),
        SlotSpec("capacity", "Capacity", "company bonding capacity (4B)"),
        SlotSpec("calendar", "Bid calendar", "T3 rows: event, due date, owner"),
    ),
    task_rules=(
        "Give each reason one stance (Bid, Hold or Decline) and cite the record it rests "
        "on; a reason with no supplied record behind it is not proposed.",
        "An Unknown input is a reason to hold, never a reason to bid.",
        "Never recommend the final decision, a price or a status.",
    ),
    examples=(
        'SAMPLE: {"stance": "Hold", "reason": "SAMPLE: licence expiry is Unknown", '
        '"citations": [{"document_id": "", "record": "licence SAMPLE-L-1"}]}',
    ),
)

EST_04 = TaskTemplate(
    template_id="TPL-EST-04",
    version="1.0",
    role="Contracts analyst routing a solicitation for a construction or service bid",
    task=(
        "Answer routing questions Q1-Q4 and propose the evaluated-price rule, the NAICS "
        "code, the size standard, the set-aside type, the subcontracting-plan requirement "
        "and the bid type, each with page citations. The Contracts Lead accepts each row."
    ),
    system_prompt_id=STEP1_ASSET,
    schema=RouteOut,
    slots=(
        SlotSpec("bid", "Bid record and routing", "bid record (7.4 bid) and bid_routing"),
        SlotSpec("register", "Document register", "T2 rows: Doc ID, title, revision, rank"),
        SlotSpec("solicitation", "Solicitation", "bid files: text by page"),
    ),
    gate_slots=frozenset({"solicitation"}),
    task_rules=(
        "Propose a row only from the solicitation text and cite its Doc ID and page; a "
        "fact the solicitation does not state goes to missing_inputs.",
        "set_aside_type is one of None, Total small business, Partial small business, 8(a), "
        "HUBZone, SDVOSB, WOSB, EDWOSB, Other; subcontracting_plan_required is Yes or No.",
        "bid_type is one of Commercial, StateLocal, Federal, Defense, by the 4D.4 A rule; it "
        "and the size standard are proposals only: the Contracts Lead confirms them.",
    ),
    examples=(
        'SAMPLE: {"field": "evaluated_price_rule", "value": "SAMPLE: lowest total of base '
        'bid and all options (D-001 p.12)", "citations": [{"document_id": "D-001", '
        '"page": 12}]}',
    ),
)
