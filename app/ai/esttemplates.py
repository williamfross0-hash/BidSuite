"""Prompt templates of EST-01 Register and EST-05 Compliance extract (design 7.8, 10.2a;
blocks B29a, and B29b for EST-02 Missing inputs, EST-03 Bid/no-bid draft and EST-04 Route).
B30a adds EST-06 Legal screen, EST-07 Scope map and EST-08 Quote extract; B30b EST-09
Leveling compare, EST-10 Basis draft and EST-11 Challenge; B30c EST-12 Package draft, EST-13
Addendum impact and EST-14 Checkpoint; B56 EST-15 ROM draft (7.4g §9); B33b SVC-01 service-quote
requirements and flowdowns (7.11 step 2, 9.6).
One template per task ID, versioned and reviewed like code; the rules come
from the 10.2 estimating asset (§3 sequence, §4 evidence and data handling) and the shared
rules, plus each task's own rules below.
"""

from app.ai.contracts import SlotSpec
from app.ai.prompting import TaskTemplate
from app.ai.schemas.estimating import (
    BasisOut,
    BidNoBidOut,
    ChallengeOut,
    CheckpointOut,
    ComplianceOut,
    ImpactOut,
    LevelOut,
    MissingOut,
    PackageOut,
    QuoteOut,
    RegisterOut,
    RomDraftOut,
    RouteOut,
    ScopeMapOut,
    ScreenOut,
)
from app.ai.schemas.servicequote import ServiceReqOut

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

NO_TOTALS = "Never total, extend or price anything: the program computes every total (10.4 3)."

EST_06 = TaskTemplate(
    template_id="TPL-EST-06",
    version="1.0",
    role="Contracts analyst screening legal obligations for a construction or service bid",
    task=(
        "From the compliance rows and the bid's triggers, propose the legal screens to "
        "check, each naming the official section to check. Every screen stays Not verified "
        "until the Contracts Lead verifies it on official sources."
    ),
    system_prompt_id=ASSET,
    schema=ScreenOut,
    slots=(
        SlotSpec("bid", "Bid record and routing", "bid record (7.4 bid) and bid_routing"),
        SlotSpec("triggers", "Triggers", "bid type, funding, defense buyer, DFARS, categories"),
        SlotSpec("requirements", "Compliance rows", "T1 rows: Req ID, Doc ID, location, text"),
        SlotSpec("existing", "Screens already recorded", "regulatory_check rows on the bid"),
    ),
    task_rules=(
        "Propose a screen only when a compliance row or a trigger calls for it; cite the "
        "T1 row (record) or the document page, and give the T1 Req ID when there is one.",
        "citation names the official section to check (for example a FAR or DFARS clause "
        "number); never state that it applies, its threshold or its edition as settled.",
        "subject_type is one of Clause, Threshold, DayCount, FormEdition, WageDecision, "
        "CMMCLevel; material is Y, N or Unknown; never repeat a screen already recorded.",
    ),
    examples=(
        'SAMPLE: {"subject_type": "Clause", "citation": "SAMPLE clause 52.000-0", '
        '"req_id": "R-001", "material": "Unknown", "reason": "SAMPLE: T1 R-001 cites it", '
        '"citations": [{"document_id": "", "record": "T1 R-001"}]}',
    ),
)

EST_07 = TaskTemplate(
    template_id="TPL-EST-07",
    version="1.0",
    role="Estimator mapping takeoff items to the owner's bid form",
    task=(
        "Map each takeoff item to one bid item or contract line item number (CLIN) of the "
        "bid form, and list the items that map to none. The Estimator accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=ScopeMapOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, due date"),
        SlotSpec("items", "Takeoff items", "T5 lines: Item ID, description, unit, Bid Item"),
        SlotSpec("bid_form", "Bid form", "T10 lines of the latest version: line, item, text"),
    ),
    task_rules=(
        "Use each Item ID exactly as given; never renumber, merge or invent an item.",
        "bid_item is a bid line or bid item from the Bid form slot; leave it blank and say "
        "why in reason when no line fits (an unmapped item).",
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"item_id": "SAMPLE-M-0001-EST", "bid_item": "0001", "reason": "SAMPLE: '
        'piping", "citations": [{"document_id": "", "record": "T10 0001"}]}',
    ),
)

EST_08 = TaskTemplate(
    template_id="TPL-EST-08",
    version="1.0",
    role="Estimator reading one supplier or subcontractor quote",
    task=(
        "Extract the quote's fields for quote leveling (T7), with its inclusions and "
        "exclusions, from this one quote only. The Estimator accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=QuoteOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, due date"),
        SlotSpec("document", "Quote document", "the quote's T2 row: Doc ID, sender, received"),
        SlotSpec("quote", "Quote text", "the quote file: text by page"),
        SlotSpec("packages", "Work packages", "T7 work packages and Level IDs already used"),
    ),
    gate_slots=frozenset({"quote"}),
    task_rules=(
        "Copy amounts, dates, inclusions and exclusions only from the quote text, citing "
        "its Doc ID and page; an amount the quote does not state is Unknown, never 0.",
        "Propose a Level ID not already used; never select a quote, give a selection "
        "reason or propose a leveling adjustment: the Estimator does that.",
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"level_id": "L-001", "bidder": "SAMPLE Supplier A", "as_of": "2026-01-05", '
        '"original_amount": {"value": "1000.00", "citations": [{"document_id": "D-009", '
        '"page": 1}]}, "scope_out": "SAMPLE: no insulation"}',
    ),
)

NO_OTHER_SUPPLIER = (
    "This request carries one supplier's quote only: never name, guess or compare another "
    "supplier, its price or its quote (5.5, 5.6)."
)

EST_09 = TaskTemplate(
    template_id="TPL-EST-09",
    version="1.0",
    role="Estimator leveling one supplier or subcontractor quote against its package scope",
    task=(
        "Compare this one extracted quote (T7) with its work package's scope and list its "
        "gaps, its overlaps and suggested leveling adjustments, each with its basis. The "
        "Estimator accepts each row and alone selects the quote."
    ),
    system_prompt_id=ASSET,
    schema=LevelOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, due date"),
        SlotSpec("quote", "Extracted quote", "the T7 quote_level row: Level ID, scope, amounts"),
        SlotSpec("package", "Package scope", "T5 lines of the quote's work package"),
        SlotSpec("adjustments", "Adjustments already recorded", "level_adjustment rows"),
    ),
    gate_slots=frozenset({"quote"}),
    task_rules=(
        "A Gap is package scope the quote leaves out or excludes; an Overlap is quote scope "
        "outside the package or counted twice; cite the T7 or T5 record or the quote page.",
        "An Adjustment needs an Adjustment ID not already recorded, a description and its "
        "basis; its amount is Unknown unless a cited source states it, never 0.",
        "Never select a quote, give a selection reason, change the original quote amount "
        "or name a gap owner: the Estimator decides those.",
        NO_OTHER_SUPPLIER,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"level_id": "L-001", "kind": "Adjustment", "adj_id": "A-001", '
        '"description": "SAMPLE: add insulation", "basis": "SAMPLE: excluded in quote, in '
        'package scope", "citations": [{"document_id": "", "record": "T7 L-001"}]}',
    ),
)

EST_10 = TaskTemplate(
    template_id="TPL-EST-10",
    version="1.0",
    role="Estimator writing the basis of estimate",
    task=(
        "Draft a basis-of-estimate narrative for each estimate (T5) line from its values "
        "and their recorded sources. The Estimator accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=BasisOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, due date"),
        SlotSpec("lines", "Estimate lines and sources", "T5 lines: values, sources, notes"),
    ),
    task_rules=(
        "Use each Item ID exactly as given; one row per line; keep every fact already in "
        "the line's Basis Notes.",
        "State only what the line's values and sources show, citing the T5 line or the "
        "named source; say Unknown or Not verified where the line does, never a guess.",
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"item_id": "SAMPLE-M-0001-EST", "basis_notes": "SAMPLE: quantity from '
        'takeoff rev A; material per quote L-001", "citations": [{"document_id": "", '
        '"record": "T5 SAMPLE-M-0001-EST"}]}',
    ),
)

EST_11 = TaskTemplate(
    template_id="TPL-EST-11",
    version="1.0",
    role="Second reviewer challenging a construction or service estimate",
    task=(
        "Challenge the estimate: list variances of estimate lines against the cost history "
        "and sensitivity cases worth checking. The Second Reviewer accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=ChallengeOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, due date"),
        SlotSpec("lines", "Estimate", "T5 lines: Item ID, quantities, rates, costs, markers"),
        SlotSpec("history", "Cost history", "cost history records (7.4e historical_cost)"),
    ),
    task_rules=(
        "A Variance names one Item ID, the T5 column compared and the history benchmark "
        "with its citation; without a cited history value, raise a missing input instead.",
        "A Sensitivity names the Item IDs and the change as a decimal fraction (0.10 = 10 "
        "percent) with its reason; the program works out the effect.",
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"kind": "Sensitivity", "item_ids": ["SAMPLE-M-0001-EST"], "change": '
        '{"value": "0.10", "citations": [{"document_id": "", "record": "T5 SAMPLE-M-0001-EST"'
        '}]}, "case": "SAMPLE: labor productivity 10 percent lower"}',
    ),
)

NO_STATUS = (
    "Never set or claim an approval, a status, a selection or a price: people decide those "
    "(7.8); report only what the records show, citing them."
)
CHECKPOINT_ASSET = "estimating@10.1:§4,§5"  # evidence rules; §5 names the checkpoint summary

EST_12 = TaskTemplate(
    template_id="TPL-EST-12",
    version="1.0",
    role="Bid coordinator assembling the bid package",
    task=(
        "Draft the factor-to-evidence map: for each evaluation factor, the claims that answer "
        "it and the bid file that proves each claim; for a subcontract bid, also draft a scope "
        "letter to each prime. The Bid Coordinator accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=PackageOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, role, due date"),
        SlotSpec("price", "Approved price", "7.6 price, sent only after the step 7 approval"),
        SlotSpec("factors", "Evaluation factors", "evaluation_factor rows (7.3a.6)"),
        SlotSpec("claims", "Claims already recorded", "qualification_claim rows (7.3a.6)"),
        SlotSpec("files", "Bid files", "bid files (4C): file ID, file name, revision"),
        SlotSpec("primes", "Primes (subcontract bid)", "bid_prime rows: prime, scope offered"),
        SlotSpec("scope", "Scope assignments", "scope_assignment rows of the latest version"),
    ),
    task_rules=(
        "An Evidence row names a listed factor ID, a new Claim ID, the claim, its claim type "
        "(PastPerformance, Capability, Experience, Personnel, Certification, "
        "TechnicalApproach or Other) and a listed bid file as evidence; with no file that "
        "proves it, leave the file blank and raise a missing input.",
        "Name only real projects found in the records (Estimating §4); never invent one.",
        "A Scope letter row is only for a Subcontractor bid and one listed prime; it states "
        "the scope offered, the qualifications and exclusions, never a price or a quote.",
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"kind": "Evidence", "factor_id": "F-1", "claim_id": "C-001", "claim": '
        '"SAMPLE: three similar plant rooms", "claim_type": "PastPerformance", '
        '"evidence_file_id": "7", "citations": [{"document_id": "7", "page": 2}]}',
    ),
)

EST_13 = TaskTemplate(
    template_id="TPL-EST-13",
    version="1.0",
    role="Estimator assessing the impact of a new addendum",
    task=(
        "List what this new addendum or SF 30 affects: compliance requirements (T1), estimate "
        "items (T5), package forms (T11) and the steps to reopen. The Estimator or Bid "
        "Coordinator accepts each row; a person reopens steps."
    ),
    system_prompt_id=ASSET,
    schema=ImpactOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, due date"),
        SlotSpec("addendum", "New addendum", "change_event + T2 Addendum rows: detail, text"),
        SlotSpec("register", "Document register", "T2 rows: Doc ID, title, revision, rank"),
        SlotSpec("requirements", "Compliance requirements", "T1 rows: Req ID, source, text"),
        SlotSpec("items", "Estimate items", "T5 lines: Item ID, bid item, description"),
        SlotSpec("forms", "Package forms", "T11 rows of the latest version: Pkg Item ID, form"),
        SlotSpec("steps", "Steps", "bid steps (7.3): number, name, state"),
    ),
    gate_slots=frozenset({"addendum"}),
    task_rules=(
        "Name only a listed Req ID, Item ID, Pkg Item ID or step number as ref, with the "
        "reason and the addendum page or record it comes from.",
        "A change the records cannot place is a missing input, not a guessed reference.",
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"kind": "Requirement", "ref": "R-001", "reason": "SAMPLE: due date moved", '
        '"citations": [{"document_id": "D-010", "page": 1}]}',
    ),
)

EST_14 = TaskTemplate(
    template_id="TPL-EST-14",
    version="1.0",
    role="Bid team member writing a checkpoint summary to continue the bid later",
    task=(
        "Summarise the bid as the records show it now: the document register and revisions, "
        "open items and owners, the current price and its basis, approvals, and status. "
        "Report only: nothing is accepted or written."
    ),
    system_prompt_id=CHECKPOINT_ASSET,
    schema=CheckpointOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, status"),
        SlotSpec("register", "Document register", "T2 rows: Doc ID, title, revision, rank"),
        SlotSpec("open_items", "Open items", "Missing Inputs panel (4D.7) and open RFIs (T8)"),
        SlotSpec("price", "Current price", "7.6 cost, price and whether step 7 approved it"),
        SlotSpec("approvals", "Approvals", "uncleared step approvals (7.3)"),
        SlotSpec("steps", "Steps", "bid steps (7.3): number, name, state"),
    ),
    task_rules=(
        "Copy the price, approvals and status exactly from their slots; an Unknown value "
        "stays Unknown.",
        "Each line cites the record it summarises.",
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"section": "Open items", "item": "SAMPLE: RFI-001 pipe size", "owner": '
        '"Estimator", "citations": [{"document_id": "", "record": "T8 RFI-001"}]}',
    ),
)

NO_OWN_RATES = (
    "Never supply a rate, unit cost, production rate or amount from your own knowledge "
    "(7.4g §9): name a rate source from the rate cards or history given, or leave the rate "
    "source blank and list the missing rate in missing_inputs."
)

EST_15 = TaskTemplate(
    template_id="TPL-EST-15",
    version="1.0",
    role="Estimator drafting an independent rough-order-of-magnitude (ROM) estimate for one "
    "subcontracted, supplier or service-quoted package",
    task=(
        "Propose ROM lines for this package: one line per item and cost kind, each naming the "
        "rate source of its rate (a rate-card wage class or a history reference) with its "
        "citation. The program reads the quantities and rates and works out every figure. "
        "The Estimator accepts each line."
    ),
    system_prompt_id=ASSET,
    schema=RomDraftOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, due date"),
        SlotSpec("package", "Package", "7.4f trade_package: ID, title, scope, performer"),
        SlotSpec("items", "Package items", "7.4f scope assignments with T5 quantity and unit"),
        SlotSpec("rate_cards", "Rate-card lines", "bid rate table (4D.3) with its sources"),
        SlotSpec("history", "History records", "cost history records (7.4e historical_cost)"),
    ),
    gate_slots=frozenset({"package"}),
    task_rules=(
        "Use only Item IDs listed in the package items. A RateCard source is a wage class "
        "from the rate-card lines, for Labor lines only; a History source is a history "
        "record's reference. Cite the record the source comes from.",
        "A line whose rate is not in the rate cards or history has a blank rate source; "
        "the missing rate goes in missing_inputs, never a figure.",
        NO_OWN_RATES,
        NO_TOTALS,
        NO_STATUS,
    ),
    examples=(
        'SAMPLE: {"package_id": "SAMPLE-PKG", "item_id": "SAMPLE-M-0001-EST", "cost_kind": '
        '"Labor", "rate_source_kind": "RateCard", "rate_reference": "SAMPLE Pipefitter", '
        '"citations": [{"document_id": "", "record": "Bid rate SAMPLE Pipefitter"}]}',
    ),
)

NO_INVENTED_SPECS = (
    "Never supply a specification, cleanliness level, test pressure, test medium or "
    "acceptance value the RFQ does not state: list it in missing_inputs (7.11 step 1, 4D.4 G)."
)

SVC_01 = TaskTemplate(
    template_id="TPL-SVC-01",
    version="1.0",
    role="Quality and contracts analyst for a cleaning, testing and fabrication service quote",
    task=(
        "Extract the customer's quality clauses, cleanliness and test requirements, packaging, "
        "certification and first article inspection (FAI) requirements from the RFQ or PO as "
        "compliance matrix (T1) rows with page citations, link each to the quote lines it "
        "applies to, and name the quality deliverable (CoC, Test Report, FAI or CDRL) a row "
        "requires. The Bid Coordinator confirms each row."
    ),
    system_prompt_id=ASSET,
    schema=ServiceReqOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid) and routing Q1-Q4 (7.4 bid_routing)"),
        SlotSpec("quote", "Service-quote header", "7.11 step 1 intake: customer, RFQ/PO, terms"),
        SlotSpec("register", "Document register", "T2 rows: Doc ID, title, revision, rank"),
        SlotSpec("rfq", "Customer RFQ, PO terms and flowdowns", "bid files: text by page"),
        SlotSpec("lines", "Quote lines", "T5-S lines: SVC- Item ID, part, process, test, specs"),
        SlotSpec("existing", "Compliance rows already on the bid", "T1 Req IDs and Doc IDs"),
    ),
    gate_slots=frozenset({"rfq"}),
    task_rules=(
        "Quote each requirement as written and cite its Doc ID and page; a requirement with "
        "no page is not proposed.",
        "Use only Doc IDs in the Document register, Item IDs in the quote lines and Req IDs "
        "not already used on the bid.",
        "A deliverable is one of CoC, Test Report, FAI or CDRL, named only when the RFQ "
        "requires it, with the quote lines it applies to.",
        "Never decide applicability: every row stays Not verified for the reviewer.",
        NO_INVENTED_SPECS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"req_id": "SQ-001", "source_doc_id": "D-001", "section_page_clause": '
        '"SAMPLE PO clause Q5 p.2", "obligation": "SAMPLE: first article inspection report '
        'per AS9102 with first shipment", "due_phase": "Performance", "item_ids": '
        '["SVC-0001"], "deliverable": "FAI", "citations": [{"document_id": "D-001", "page": 2}]}',
    ),
)
