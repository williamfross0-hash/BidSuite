"""Prompt templates of the takeoff AI tasks TKO-01 (read title blocks), TKO-02 (read
notes, legends and schedules, template 1.1), TKO-03 (count one legend symbol, template
1.1), TKO-04 (easy-to-miss scan), TKO-05 (specification sections) and TKO-06 (sheet
changes) (design 8.1 steps 3, 5 and 6, 8.4a.3 rule 5, 8.4b, 8.3c, 10.2a; blocks B41a, B41b,
B64b, B80a and B80b). The rules come from
the 10.2 takeoff asset (Takeoff §2 read and register the set, §3 perform the takeoff for
TKO-03, §7 working rules) and the shared rules, plus each task's own rules below.

Every takeoff call sends the drawing page with the bid's data for that sheet (8.1 note):
the register entry, scale and scale-check result, governing specification sections, the
addenda and revisions that affect it, the intake answers and the open takeoff RFIs (10.2a).

TODO(design): 10.2a sets TKO-02 and TKO-03 at template version 1.1 and gives no version for
TKO-01: 1.0. It gives none for TKO-04 either: 1.0 (B64b), nor for TKO-05: 1.0 (B80a), nor
for TKO-06: 1.0 (B80b; 8.3c sheet change list, asset takeoff@10.1:§2,§7).
TODO(design): 8.3c "TKO-05 reads them": the specification pages go as their text layer, one
entry per page with its page number; a page with no text layer goes as Unknown (no OCR step
is built), never guessed.
"""

from app.ai.contracts import SlotSpec
from app.ai.prompting import TaskTemplate
from app.ai.schemas.takeoff import (
    CountOut,
    EasyScanOut,
    LegendOut,
    SheetChangeOut,
    SheetReadOut,
    SpecOut,
)

ASSET = "takeoff@10.1:§2,§7"
COUNT_ASSET = "takeoff@10.1:§3,§7"
SCAN_ASSET = "takeoff@10.1:§2,§3,§7"  # §3 "work shown but easy to miss" (8.4a.1)

# The 8.1 note slots every takeoff template carries (10.2a worked example).
SHEET_SLOTS = (
    SlotSpec("bid", "Bid record", "bid record (7.4 bid) and routing Q1-Q4 (7.4 bid_routing)"),
    SlotSpec("scaling", "Scale and scale check", "sheet register scales found; 8.1 step 4 check"),
    SlotSpec("specs", "Governing specification sections", "specification register (8.3c)"),
    SlotSpec(
        "addenda",
        "Addenda, amendments and revisions",
        "T2 register with precedence; sheets this sheet replaces (8.3 Revisions)",
    ),  # fmt: skip
    SlotSpec(
        "intake",
        "Takeoff intake answers and assumptions",
        "Takeoff §1 intake (8.1 step 1); takeoff Assumptions sheet",
    ),  # fmt: skip
    SlotSpec("rfis", "Open takeoff RFIs", "T8 RFIs with origin Takeoff and no response"),
)

TKO_01 = TaskTemplate(
    template_id="TPL-TKO-01",
    version="1.0",
    role="Drawing set clerk for a mechanical construction takeoff",
    task=(
        "Read the title block of each supplied drawing page and propose its sheet register "
        "row: sheet number, title, discipline, revision and date, citing the page. The "
        "estimator confirms each row."
    ),
    system_prompt_id=ASSET,
    schema=SheetReadOut,
    slots=(
        SlotSpec(
            "sheets",
            "Sheets to read",
            "sheet register rows (8.1 step 3): sheet_id, "
            "document ID, page, label, vector or raster; one page image each, in order",
        ),  # fmt: skip
        *SHEET_SLOTS,
    ),
    task_rules=(
        "Return one row per supplied sheet, with its sheet_id, and cite its document ID and page.",
        "Copy the title block text as printed; leave a field blank, or sheet_date null, "
        "when the title block does not show it.",
        "Give sheet_date as an ISO date (YYYY-MM-DD) only when the title block shows the "
        "full date.",
    ),
    examples=(
        'SAMPLE: {"sheet_id": 7, "sheet_number": "M-101", "title": "SAMPLE FIRST FLOOR '
        'MECHANICAL PLAN", "discipline": "Mechanical", "revision": "1", "sheet_date": '
        '"2026-01-15", "citations": [{"document_id": "SAMPLE-DOC", "page": 1}]}',
    ),
)

TKO_02 = TaskTemplate(
    template_id="TPL-TKO-02",
    version="1.1",
    role="Takeoff estimator reading a drawing sheet before measuring",
    task=(
        "Read the general notes, legends, symbol keys, schedules and keynotes on the "
        "supplied drawing sheet and propose each as a row: a legend, symbol key or keynote "
        "row (tag and description), a schedule row (schedule title, tag and quantity), or a "
        "note that changes scope, proposed as an assumption or an RFI. The estimator "
        "accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=LegendOut,
    slots=(
        SlotSpec(
            "sheet",
            "Sheet",
            "sheet register entry (8.1 step 3): document ID, page, "
            "number, title, discipline, revision, date, vector or raster",
        ),  # fmt: skip
        *SHEET_SLOTS,
        SlotSpec(
            "recorded",
            "Rows already recorded",
            "legends table, schedule rows, takeoff assumptions and RFIs of this bid",
        ),  # fmt: skip
    ),
    task_rules=(
        "Do not return items already recorded: a legend row, schedule row, RFI or "
        "assumption in Rows already recorded is left out.",
        "Quote each tag and description as printed and cite the document ID and page; an "
        "item you cannot find on the sheet is not proposed.",
        "A schedule quantity is the number printed in the schedule; when none is printed "
        "it is null with marker Unknown, never 0.",
        "A note that changes scope (owner-furnished, existing, by others, not in contract) "
        "is a Scope note with either an assumption or an RFI, never both.",
    ),
    examples=(
        'SAMPLE: {"kind": "Legend", "tag": "V1", "description": "SAMPLE BALL VALVE", '
        '"citations": [{"document_id": "SAMPLE-DOC", "page": 1}]}',
    ),
)

TKO_03 = TaskTemplate(
    template_id="TPL-TKO-03",
    version="1.1",
    role="Takeoff estimator counting one legend symbol on a drawing sheet",
    task=(
        "Count every item of the one legend symbol named in Symbol to count on the supplied "
        "drawing sheet, drawing one bounding box per item on the page image, and propose the "
        "count with its boxes and its citation. The program counts the boxes; the estimator "
        "accepts or corrects the count."
    ),
    system_prompt_id=COUNT_ASSET,
    schema=CountOut,
    slots=(
        SlotSpec(
            "sheet",
            "Sheet",
            "sheet register entry (8.1 step 3): document ID, page, "
            "number, title, discipline, revision, date, vector or raster",
        ),  # fmt: skip
        SlotSpec("symbol", "Symbol to count", "the legend row chosen on the viewer (8.1 step 6)"),
        SlotSpec(
            "legends",
            "Legend, symbol keys and schedules",
            "legends table and schedule rows for this sheet, from TKO-02 (8.1 step 5)",
        ),  # fmt: skip
        SlotSpec(
            "image",
            "Page image",
            "the supplied page image: width and height in pixels, origin top-left",
        ),  # fmt: skip
        *SHEET_SLOTS,
    ),
    task_rules=(
        "Count only the symbol in Symbol to count: return one row with its tag, and one box "
        "per item, in page image pixels (x0, y0 top-left corner; x1, y1 bottom-right).",
        "Count new work only: leave out items marked existing, (E) or to be demolished, and "
        "say in notes how many you left out and why.",
        "Do not count the symbol where it appears in a legend, symbol key, schedule or note.",
        "count is the number of boxes; cite the document ID and page. When the symbol is not "
        "on the sheet, return no boxes and say so in notes.",
    ),
    examples=(
        'SAMPLE: {"tag": "V1", "description": "SAMPLE BALL VALVE", "count": 2, "boxes": '
        '[{"x0": 100, "y0": 200, "x1": 120, "y1": 220}, {"x0": 300, "y0": 200, "x1": 320, '
        '"y1": 220}], "notes": "1 left out: marked (E)", "citations": [{"document_id": '
        '"SAMPLE-DOC", "page": 1}]}',
    ),
)

TKO_04 = TaskTemplate(
    template_id="TPL-TKO-04",
    version="1.0",
    role="Takeoff estimator checking one quote package for work that is easy to miss",
    task=(
        "Read the supplied drawing sheets of the package and the notes and keynotes already "
        "read from them, and propose candidates the takeoff may have missed, each under one "
        "easy-to-miss category (EM-01 to EM-09), with its page citation. Propose a candidate "
        "as a takeoff line (description, method, unit, quantity) or, when the documents do "
        "not settle it, as an RFI. The estimator accepts, raises an RFI or dismisses each "
        "candidate; you never answer the checklist."
    ),
    system_prompt_id=SCAN_ASSET,
    schema=EasyScanOut,
    slots=(
        SlotSpec("package", "Quote package", "takeoff intake quote package (Item ID prefix)"),
        SlotSpec(
            "categories",
            "Easy-to-miss categories",
            "easy_to_miss_category EM-01 to EM-09 with their hints (8.4a.2)",
        ),  # fmt: skip
        SlotSpec(
            "sheets",
            "Sheets of the package",
            "sheet register entries with a current line or measurement in the package; one "
            "page image each, in order",
        ),  # fmt: skip
        SlotSpec(
            "notes",
            "Notes and keynotes",
            "legends table rows read by TKO-02 on these sheets, with any disposition (8.4a.3 "
            "rule 4); takeoff assumptions",
        ),  # fmt: skip
        SlotSpec(
            "lines",
            "Lines already taken off",
            "current Takeoff Detail lines of the package: Item ID, description, unit",
        ),  # fmt: skip
        SlotSpec(
            "answers",
            "Checklist answers so far",
            "easy_to_miss_answer rows of the package (8.4a.3 rule 3)",
        ),  # fmt: skip
        *SHEET_SLOTS,
    ),
    task_rules=(
        "Check every category in Easy-to-miss categories: blocking, sleeves, penetrations, "
        "terminations, trim, accessories, temporary works the drawings require, testing, "
        "and items called out only in notes or keynotes (Takeoff §3).",
        "Propose only work shown or called out in the supplied sheets or notes, and cite the "
        "document ID and page; leave out anything already in Lines already taken off.",
        "Give package as in Quote package and code as one EM code; quote the description "
        "from the drawing or note.",
        "A quantity the sheets do not give is null with marker Unknown, never 0; when the "
        "documents conflict or are unclear, propose an RFI instead of a quantity.",
        "Never give a checklist answer: the estimator answers each category.",
    ),
    examples=(
        'SAMPLE: {"package": "MECH", "code": "EM-02", "description": "SAMPLE PIPE SLEEVE '
        'AT RATED WALL (KEYNOTE 4)", "method": "Counted", "unit": "EA", "quantity": '
        '{"value": "3", "marker": "Not verified"}, "rfi": null, "citations": '
        '[{"document_id": "SAMPLE-DOC", "page": 1}]}',
    ),
)

TKO_05 = TaskTemplate(
    template_id="TPL-TKO-05",
    version="1.0",
    role="Takeoff estimator reading the project specifications before the takeoff",
    task=(
        "Read the supplied specification document and propose one Section row per section: "
        "section number, title, the products and materials it names, and its testing, "
        "inspection and submittal requirements, each with its page. For each takeoff line in "
        "Lines with no specification reference whose section the register or the document "
        "settles, propose a Line row with the line's Item ID and the section number, citing "
        "the section text. The estimator accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=SpecOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid) and routing Q1-Q4 (7.4 bid_routing)"),
        SlotSpec(
            "document",
            "Specification document",
            "T2 document register row: Document ID, title, revision, file ID",
        ),  # fmt: skip
        SlotSpec(
            "pages",
            "Specification pages",
            "the document's text layer, one entry per page with its page number",
        ),  # fmt: skip
        SlotSpec(
            "register",
            "Specification register so far",
            "spec_section rows already accepted on this bid (8.3c)",
        ),  # fmt: skip
        SlotSpec(
            "lines",
            "Lines with no specification reference",
            "current Takeoff Detail lines whose Material/Spec Ref is blank: Item ID, package, "
            "description, system, size",
        ),  # fmt: skip
    ),
    gate_slots=frozenset({"pages"}),
    task_rules=(
        "Propose only sections printed in Specification pages; give the section number and "
        "title as printed and cite the document ID and every page the section is on.",
        "List each product or material, and each testing, inspection or submittal "
        "requirement, with the page it is printed on; leave out what the section does not "
        "say.",
        "Do not return a section already in Specification register so far.",
        "Propose a Line row only for an Item ID in Lines with no specification reference, "
        "only when the section text names that kind of work, and cite the page of that text.",
    ),
    examples=(
        'SAMPLE: {"kind": "Section", "section_number": "SAMPLE 23 05 23", "title": "SAMPLE '
        'VALVES", "products": [{"text": "SAMPLE bronze ball valve", "page": 2}], '
        '"requirements": [{"kind": "Submittal", "text": "SAMPLE product data", "page": 2}], '
        '"citations": [{"document_id": "SAMPLE-DOC", "page": 2}]}',
    ),
)

TKO_06 = TaskTemplate(
    template_id="TPL-TKO-06",
    version="1.0",
    role="Takeoff estimator checking a revised drawing sheet against the sheet it replaces",
    task=(
        "Compare the two supplied page images: the first is the old sheet, the second the new "
        "revision. Describe each clouded or redrawn change that Text changes found does not "
        "already list, with its location on the new sheet, its box on the new sheet's image, "
        "and the Item IDs in Lines on the new sheet it may affect. The estimator accepts, "
        "edits or dismisses each row."
    ),
    system_prompt_id=ASSET,
    schema=SheetChangeOut,
    slots=(
        SlotSpec("old_sheet", "Old sheet", "sheet register row of the replaced sheet (image 1)"),
        SlotSpec("new_sheet", "New sheet", "sheet register row of the revision (image 2)"),
        SlotSpec("revision", "Revision tag", "the revision recorded for the new sheet (8.3)"),
        SlotSpec(
            "text_changes",
            "Text changes found",
            "sheet_change rows from the program's word-by-word text comparison (8.3c); "
            "image_only when a sheet has no text layer",
        ),  # fmt: skip
        SlotSpec(
            "lines",
            "Lines on the new sheet",
            "Takeoff Detail lines moved to the revised sheet: Item ID, package, description",
        ),  # fmt: skip
        SlotSpec("image", "New sheet image", "pixel size and origin of image 2"),
        *SHEET_SLOTS,
    ),
    task_rules=(
        "List only changes you can see between the two images: revision clouds, added, "
        "removed or redrawn work; leave out anything already in Text changes found.",
        "Give location in words as it reads on the new sheet (grid, room or note) and box in "
        "pixels of image 2 from its top-left corner, and cite the new sheet's document ID and "
        "page.",
        "Name only Item IDs listed in Lines on the new sheet; when you cannot tell, give none.",
        "Never give a quantity, a price or a re-measure decision: every line on a revised "
        "sheet stays flagged for re-measure.",
    ),
    examples=(
        'SAMPLE: {"kind": "Changed", "text_before": "SAMPLE 2 IN BALL VALVE", "text_after": '
        '"SAMPLE 3 IN BALL VALVE, CLOUDED", "location": "SAMPLE grid C-4", "box": {"x0": 100, '
        '"y0": 200, "x1": 160, "y1": 240}, "item_ids": ["MECH-0001"], "citations": '
        '[{"document_id": "SAMPLE-DOC", "page": 1}]}',
    ),
)
