"""Takeoff workbook export (design 8.5, 8.7 "The downloaded workbook", 7.4b T4; block B38a).

export_workbook(bid, username) gives the .xlsx bytes of the seven-sheet takeoff workbook,
generated for the bid (8.7): Instructions first, then Summary, Sheet Register, Takeoff
Detail, Quote Packages, Assumptions, RFIs and Clarifications and QA Checks (8.5, Takeoff §5),
then Lists and the hidden, protected _bidsuite sheet. The shared writer is
app.exports.xlsx.write_live_workbook().

- Takeoff Detail is the T4 table (7.4b, 25 columns A-Y, 8.2) with every existing line and its
  Item ID; Quantity with Waste (S) and Rounded Purchase Quantity (V) are live formulas on every
  line and on BLANK_ROWS empty rows for hand entry. Known numbers are written as numbers
  (Not verified with a cell note); Unknown and Not applicable stay words, never 0 (5.1).
- Quote Packages looks the quantities up from Takeoff Detail by Item ID (live), with a blank
  Unit Price and an Extended Price formula (8.5).
- Dropdowns: Method, Unit, Confidence, Package and Cost Code (8.7). Header rows and formula
  columns are protected; filters are on; header rows are frozen (8.5).
- _bidsuite records the bid ID, the template version, the download time and user (the
  contract's WorkbookMeta) and a SHA-256 fingerprint of every Takeoff Detail row as it was
  written ("row:<Item ID>"), so the upload can tell what changed (8.7).

Marking (4C; CUI marking guide sent by Bill on 2026-12-09): a bid with CUI, FCI or
export-controlled files carries the bid's marking banner (app.estimating.rawdata.banner, as
Bid Raw Data, B26c1) centred in bold capitals at the top and bottom of every printed sheet,
and on the first row of the Instructions sheet.
TODO(design): the guide's banner form (CUI//SP-CTI/SP-EXPT, Specified categories first,
alphabetised), its designation block ("Controlled by", category, dissemination, POC) and the
ITAR / EAR notices need data BidSuite does not hold (CUI category codes, ITAR vs EAR99) and
a banner wording 4C does not give; the banner here is the 4C category names.

V adds U<>0 to the 7.4b formula: division by zero gives Unknown (5.1), not #DIV/0!.
B109f: app.takeoff.workbookguards adds the 8.3a workbook guards (validations, colours, notes).
TODO(design): 8.7 names a "template version" but no value: TEMPLATE_VERSION is "1".
TODO(design): 8.7 says revised sheets "mark lines for re-measure in the next download" but
names no column: a read-only Re-measure column (Z, "Yes" or blank) follows the 25 T4 columns.
TODO(design): a Known zero is written as the number 0 with a "Known zero: <reason>" note, so
the S and V formulas read it as 0 as BidSuite does; the reason is kept by BidSuite, not the cell.
TODO(design): Takeoff §5 lays Quote Packages out as "one block per package": built as one
table sorted by package (real headers and filters, 8.5); Extended Price =
ROUND(Rounded Purchase Quantity x Unit Price, 2), the unit price being per purchase unit.
"""

import hashlib
from dataclasses import replace
from decimal import Decimal

from django.utils import timezone
from openpyxl.utils import get_column_letter

from app.core.costcodes import cost_codes
from app.estimating import cuidesignation
from app.estimating.models import Bid
from app.estimating.rawdata import banner
from app.exports.contracts import Sheet, WorkbookMeta
from app.exports.live import LiveBook, LiveCell, LiveSheet
from app.exports.xlsx import write_live_workbook
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import (
    checklist,
    columnvalues,
    customcolumns,
    intake,
    qa,
    workbookguards,
    workbooksheets,
)
from app.takeoff.models import CONFIDENCE, METHODS, UNITS, DetailLine, QuotePackage

KIND = "takeoff-workbook"
TEMPLATE_VERSION = "1"
BLANK_ROWS = 200
DETAIL = "Takeoff Detail"
PACKAGES = "Quote Packages"
DETAIL_HEADERS = (
    "Item ID", "Parent Item ID", "Revision", "Package", "Cost Code", "Description", "System",
    "Size", "Material/Spec Ref", "Schedule/Class/Rating", "Sheet", "Detail",
    "Location (Floor/Area/Grid)", "Measurement Method", "Raw Quantity", "Unit",
    "Formula or Dimensions", "Waste %", "Quantity with Waste", "Purchase Unit",
    "Units per Purchase Unit", "Rounded Purchase Quantity", "Confidence", "Linked RFI ID",
    "Notes", "Re-measure",
)  # fmt: skip
TEXTS = (
    "item_id", "parent_item_id", "revision", "package", "cost_code", "description", "system",
    "size", "material_spec", "schedule_class", "sheet_ref", "detail", "location", "method",
    "raw_quantity", "unit", "formula", "waste", "", "purchase_unit", "units_per_purchase", "",
    "confidence", "linked_rfi_id", "notes", "",
)  # fmt: skip
P, S, V, W, Z = 15, 18, 21, 22, 25  # Unit, the two formulas, Confidence, Re-measure
S_FORMULA = '=IF(O{r}="","",IF(COUNT(O{r},R{r})=2,O{r}*(1+R{r}),"Unknown"))'
V_FORMULA = (
    '=IF(S{r}="","",IF(AND(ISNUMBER(S{r}),ISNUMBER(U{r}),U{r}<>0),ROUNDUP(S{r}/U{r},0),"Unknown"))'
)
PACKAGE_HEADERS = (
    "Package", "Scope Description", "Item ID", "Description", "Sheet", "Detail",
    "Quantity with Waste", "Unit", "Purchase Unit", "Rounded Purchase Quantity",
    "Inclusions to Confirm", "Exclusions to Confirm", "Unit Price", "Extended Price",
)  # fmt: skip
PQ, PR, PM, PE = 6, 9, 12, 13  # Quantity with Waste, Rounded, Unit Price, Extended Price


def tracked_cell(t: Tracked) -> tuple[str, LiveCell | None]:
    """A Tracked input as (text, number cell): words for Unknown and Not applicable."""
    if t.marker is Marker.UNKNOWN:
        return "Unknown", None
    if t.marker is Marker.NOT_APPLICABLE:
        return f"Not applicable: {t.reason}", None
    value = t.value if t.value is not None else Decimal(0)
    note = {Marker.NOT_VERIFIED: "Not verified", Marker.KNOWN_ZERO: f"Known zero: {t.reason}"}
    return f"{value.normalize():f}", LiveCell(number=value, note=note.get(t.marker, ""))


def fingerprint(row: tuple[str, ...]) -> str:
    return hashlib.sha256("\x1f".join(row).encode()).hexdigest()


def _lines(bid: Bid) -> list[DetailLine]:
    # Lines marked superseded on an import (B40) are left out of the next download.
    lines = DetailLine.objects.filter(bid=bid, superseded__isnull=True)
    return list(lines.order_by("item_id"))


def _custom(
    bid: Bid, lines: list[DetailLine], sheet: Sheet, live: LiveSheet
) -> tuple[Sheet, LiveSheet]:
    """The bid's custom columns after the fixed ones (8.9.4): export only, so locked, left out
    of the row fingerprints and not read on upload."""
    names, first = tuple(c["name"] for c in customcolumns.of_bid(bid)), len(sheet.headers)
    if not names:
        return sheet, live
    held, cells, rows = columnvalues.rows_for(bid, lines), dict(live.cells), []
    for i, (line, row) in enumerate(zip(lines, sheet.rows, strict=True)):
        texts = []
        for j, cell in enumerate(held[line.pk], start=first):
            text = cell.text
            if cell.value is not None:
                text, number = tracked_cell(cell.value)
                if number is not None:
                    cells[i, j] = number
            texts.append(text)
        rows.append((*row, *texts))
    locked = frozenset(range(first, first + len(names)))
    return (
        replace(sheet, headers=(*sheet.headers, *names), rows=tuple(rows),
                read_only=sheet.read_only | locked),
        replace(live, cells=cells, locked=live.locked | locked),
    )  # fmt: skip


def _detail(lines: list[DetailLine]) -> tuple[Sheet, LiveSheet, tuple[tuple[str, str], ...]]:
    rows, cells, prints = [], {}, []
    for i, line in enumerate(lines):
        row = []
        for j, name in enumerate(TEXTS):
            value = getattr(line, name) if name else ""
            if isinstance(value, Tracked):
                value, number = tracked_cell(value)
                if number is not None:
                    cells[i, j] = number
            row.append(str(value))
        row[Z] = "Yes" if line.remeasure else ""
        cells[i, S] = LiveCell(formula=S_FORMULA.format(r=i + 2))
        cells[i, V] = LiveCell(formula=V_FORMULA.format(r=i + 2))
        rows.append(tuple(row))
        prints.append((f"row:{line.item_id}", fingerprint(tuple(row))))
    sheet = Sheet(key="takeoff-detail", name=DETAIL, headers=DETAIL_HEADERS, rows=tuple(rows),
                  read_only=frozenset({S, V, Z}))  # fmt: skip
    live = LiveSheet(
        cells=cells,
        blank_formulas={S: S_FORMULA, V: V_FORMULA},
        blank_rows=BLANK_ROWS,
        lists={13: "Method", P: "Unit", W: "Confidence", 3: "Package", 4: "CostCode"},
        locked=frozenset({S, V, Z}),
    )
    return sheet, live, tuple(prints)


def _lookup(column: int, r: int, last: int) -> str:
    """Quote Packages: a Takeoff Detail column found by the row's Item ID (column C)."""
    col = get_column_letter(column + 1)
    return (
        f"=IFERROR(INDEX('{DETAIL}'!${col}$2:${col}${last},"
        f"MATCH(C{r},'{DETAIL}'!$A$2:$A${last},0)),\"Unknown\")"
    )


def _packages(bid: Bid, lines: list[DetailLine], last: int) -> tuple[Sheet, LiveSheet]:
    scope = {p.prefix: p for p in QuotePackage.objects.filter(bid=bid)}
    rows, cells = [], {}
    for i, line in enumerate(sorted(lines, key=lambda x: (x.package, x.item_id))):
        r = i + 2
        package = scope.get(line.package)
        rows.append((
            line.package, package.scope_description if package else "", line.item_id,
            line.description, line.sheet_ref, line.detail, "", line.unit, line.purchase_unit,
            "", package.inclusions if package else "", package.exclusions if package else "",
            "", "",
        ))  # fmt: skip
        cells[i, PQ] = LiveCell(formula=_lookup(S, r, last))
        cells[i, PR] = LiveCell(formula=_lookup(V, r, last))
        cells[i, PE] = LiveCell(
            formula=f'=IF(M{r}="","",IF(AND(ISNUMBER(J{r}),ISNUMBER(M{r})),'
            f'ROUND(J{r}*M{r},2),"Unknown"))'
        )
    sheet = Sheet(key="quote-packages", name=PACKAGES, headers=PACKAGE_HEADERS, rows=tuple(rows),
                  read_only=frozenset({PQ, PR, PE}))  # fmt: skip
    return sheet, LiveSheet(cells=cells, locked=frozenset({PQ, PR, PE}))


def _lists(bid: Bid, lines: list[DetailLine]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    packages = {p.prefix for p in intake.packages(bid)} | {ln.package for ln in lines}
    return (
        ("Method", METHODS),
        ("Unit", UNITS),
        ("Confidence", CONFIDENCE),
        ("Package", tuple(sorted(packages))),
        ("CostCode", tuple(c.code for c in cost_codes())),
        ("Answer", tuple(checklist.ANSWERS)),
    )


def export_workbook(bid: Bid, username: str, report: qa.QaReport | None = None) -> bytes:
    """The bid's takeoff workbook (8.5, 8.7) as .xlsx bytes. report: a QA run already made
    for this download (B38b), so the label in the file is the one that was stored."""
    lines = _lines(bid)
    report = report or qa.run(bid)
    detail, detail_live, prints = _detail(lines)
    detail, detail_live = _custom(bid, lines, detail, detail_live)
    packages, packages_live = _packages(bid, lines, len(lines) + 1 + BLANK_ROWS)
    sheets = workbooksheets.sheets(bid, report, detail, packages)
    meta = WorkbookMeta(kind=KIND, bid_ref=str(bid.bid_id), bid_no=bid.bid_no, version=None,
                        exported_at=timezone.now(), exported_by=username)  # fmt: skip
    data = _write(meta, sheets, (detail_live, packages_live), _lists(bid, lines), banner(bid),
                  (*prints, *workbooksheets.answer_prints(bid)),
                  tuple(cuidesignation.lines(bid)))  # fmt: skip
    return workbookguards.guard(data, lines, DETAIL, len(lines) + BLANK_ROWS)


def blank_workbook() -> bytes:
    """The Master Library blank (4C, 8.7 "for takeoffs started before a bid exists"): the
    same seven sheets, lists, formulas and protection, with no bid named in _bidsuite."""
    detail, detail_live, _ = _detail([])
    packages = Sheet(key="quote-packages", name=PACKAGES, headers=PACKAGE_HEADERS, rows=(),
                     read_only=frozenset({PQ, PR, PE}))  # fmt: skip
    lists = (("Method", METHODS), ("Unit", UNITS), ("Confidence", CONFIDENCE),
             ("Package", ()), ("CostCode", ()), ("Answer", tuple(checklist.ANSWERS)))  # fmt: skip
    meta = WorkbookMeta(kind=KIND, bid_ref="", bid_no="", version=None,
                        exported_at=timezone.now(), exported_by="")  # fmt: skip
    sheets = workbooksheets.blank_sheets(detail, packages)
    live = LiveSheet(locked=frozenset({PQ, PR, PE}))
    return workbookguards.guard(_write(meta, sheets, (detail_live, live), lists, "", ()), [],
                                DETAIL, BLANK_ROWS)  # fmt: skip


def _write(
    meta: WorkbookMeta,
    sheets: tuple[Sheet, ...],
    keyed: tuple[LiveSheet, LiveSheet],
    lists: tuple[tuple[str, tuple[str, ...]], ...],
    marking: str,
    prints: tuple[tuple[str, str], ...],
    designation: tuple[tuple[str, str], ...] = (),
) -> bytes:
    live = LiveBook(
        lists=lists,
        sheets={"takeoff-detail": keyed[0], "quote-packages": keyed[1],
                "qa-checks": workbooksheets.qa_live(sheets[-1]),
                **{s.key: LiveSheet(read_only=True) for s in sheets if s.key in
                   workbooksheets.READ_ONLY}},
        front=(workbooksheets.instructions(marking, designation),),
        banner=marking.upper(),
        protect=True,
        filters=True,
        meta=(("template_version", TEMPLATE_VERSION), *prints),
    )  # fmt: skip
    return write_live_workbook(meta, sheets, live)
