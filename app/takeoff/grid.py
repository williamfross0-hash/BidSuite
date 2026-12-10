"""Manual takeoff grid (design 8.7a "Grid", 8.7 row checks; block B39c).

Spreadsheet-style rows for keying or pasting many manual lines at once. The grid has the
Takeoff Detail input columns of the takeoff workbook, in the workbook's order (8.7), and
each row goes through the same row checks as the workbook upload (B39a upload._Checker), so
the two can never drift apart. A row with no error is then saved through B39b
manual.save_manual (its own transaction: permanent Item ID, LineEntry "Manual entry", change
log with source Manual entry and the user). A row with an error is not saved and keeps its
bad cells marked; correct rows save whatever happens to the others (8.7a).

Grid-only steps, all from 8.7a:
- a blank Raw Quantity with a Formula or Dimensions text is worked out by the dimension
  calculator (dimcalc) before the checks; a formula it cannot read marks the Formula cell;
- every manual line cites its source: a sheet of the Sheet Register, or another document of
  the bid with a short reason (the two Source columns);
- a pasted block of tab-separated rows (as copied from Excel) fills grid rows in column
  order; a first row repeating the headers is skipped.

TODO(design): 8.7a says the grid has "the same columns ... as the takeoff workbook upload";
the workbook has no column for "another document of the bid with a short reason", so the
grid adds Source Document and Source Reason after the workbook columns. Item ID, Quantity
with Waste, Rounded Purchase Quantity and Re-measure are not typed (the Item ID is shown
once a row is saved).
TODO(design): 8.7a does not say whether a row may change a saved line; the grid only adds
lines (a saved manual line is changed on the line form, B39b).
"""

from dataclasses import dataclass, field, replace

from app.core.models import User
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import aids, intake
from app.takeoff.detail import LineRefused
from app.takeoff.dimcalc import FormulaRefused, work_out
from app.takeoff.manual import save_manual
from app.takeoff.models import TEXT_COLUMNS, DetailLine, Sheet, TakeoffIntake
from app.takeoff.upload import ERROR, Problem, UploadReport, _Checker
from app.takeoff.workbook import DETAIL_HEADERS

NOT_TYPED = ("Item ID", "Quantity with Waste", "Rounded Purchase Quantity", "Re-measure")
DOCUMENT, REASON = "Source Document", "Source Reason"
HEADERS = tuple(h for h in DETAIL_HEADERS if h not in NOT_TYPED) + (DOCUMENT, REASON)
GRID = "Grid"
TYPED = "typed on the takeoff grid"
NOT_SAVED_HERE = ("package", "description", "formula", "sheet_ref")
SAVED_TEXTS = frozenset(TEXT_COLUMNS + ("parent_item_id",)) - frozenset(NOT_SAVED_HERE)


@dataclass
class GridRow:
    """One grid row: cells in HEADERS order; marks = {column (1-based) or 0: messages}."""

    number: int
    cells: list[str]
    marks: dict[int, list[str]] = field(default_factory=dict)
    line: DetailLine | None = None

    def text(self, header: str) -> str:
        return self.cells[HEADERS.index(header)].strip()

    @property
    def blank(self) -> bool:
        return not any(c.strip() for c in self.cells)

    def mark(self, header: str | None, message: str) -> None:
        self.marks.setdefault(HEADERS.index(header) + 1 if header else 0, []).append(message)


def row_of(number: int, cells: list[str]) -> GridRow:
    cells = [c.replace("\r", "").replace("\n", " ") for c in cells[: len(HEADERS)]]
    return GridRow(number, cells + [""] * (len(HEADERS) - len(cells)))


def paste(text: str, start: int = 1) -> list[GridRow]:
    """Tab-separated rows (as copied from Excel) in HEADERS order; blank lines dropped."""
    lines = [ln for ln in text.replace("\r\n", "\n").split("\n") if ln.strip()]
    if lines and [c.strip() for c in lines[0].split("\t")][:3] == list(HEADERS[:3]):
        lines = lines[1:]
    return [row_of(start + i, ln.split("\t")) for i, ln in enumerate(lines)]


def _sheets(bid: Bid) -> dict[str, Sheet]:
    return {k: s for s in aids.register_sheets(bid.bid_id) for k in (s.sheet_number, s.label) if k}


def _worked(bid: Bid, row: GridRow) -> str:
    """The Raw Quantity text the row checks see: typed, or worked out from the formula."""
    typed, formula = row.text("Raw Quantity"), row.text("Formula or Dimensions")
    if typed or not formula:
        return typed
    if not TakeoffIntake.objects.filter(bid=bid).exists():
        row.mark("Formula or Dimensions", "open the takeoff intake first, so the units are known")
        return ""
    try:
        q = work_out(formula, row.text("Unit"), metric=intake.is_metric(bid)).quantity
    except FormulaRefused as e:
        row.mark("Formula or Dimensions", f"formula refused: {e}")
        return ""
    return "Unknown" if q.value is None else f"{q.value}"


def _check(bid: Bid, row: GridRow, checker: _Checker, sheets: dict[str, Sheet]) -> Sheet | None:
    raw = _worked(bid, row)
    cells = {h: (i + 1, raw if h == "Raw Quantity" else row.text(h)) for i, h in enumerate(HEADERS)}
    before = len(checker.report.problems)
    checker.row(row.number, cells)
    for p in checker.report.problems[before:]:
        if p.severity == ERROR:
            row.marks.setdefault(p.column, []).append(p.message)
    sheet = sheets.get(row.text("Sheet"))
    if row.text("Sheet") and sheet is None and row.text("Measurement Method") != "Scaled":
        row.mark("Sheet", f"{row.text('Sheet')} is not a sheet of this bid's Sheet Register")
    if not row.text("Sheet") and not (row.text(DOCUMENT) and row.text(REASON)):
        for header in (DOCUMENT, REASON):
            if not row.text(header):
                row.mark(header, "with no sheet, cite another document of the bid and a short "
                                 "reason (8.7a Source)")  # fmt: skip
    return sheet


def _typed(t: Tracked) -> Tracked:
    return replace(t, source_ref=TYPED) if t.marker is Marker.NONE else t


def save_rows(bid: Bid, rows: list[GridRow], *, by: User) -> list[GridRow]:
    """Check every filled row; save the correct ones (row.line set) and mark the others."""
    report = UploadReport(file_id=0, file_name=GRID, sha256="")
    checker = _Checker(bid, report, {}, GRID)
    sheets = _sheets(bid)
    filled = [r for r in rows if not r.blank]
    for row in filled:
        row.marks.clear()
        sheet = _check(bid, row, checker, sheets)
        if row.marks:
            continue
        parsed = report.rows[-1]
        texts = {k: v for k, v in parsed.texts.items() if v and k in SAVED_TEXTS}
        formula = row.text("Formula or Dimensions")
        try:
            row.line = save_manual(
                bid, by=by, package=row.text("Package"), description=row.text("Description"),
                method=row.text("Measurement Method"), unit=row.text("Unit"),
                confidence=row.text("Confidence"),
                quantity=None if formula and not row.text("Raw Quantity") else _typed(
                    parsed.raw_quantity),
                formula=formula, sheet=sheet, source_document=row.text(DOCUMENT),
                source_reason=row.text(REASON),
                waste=_typed(parsed.waste) if row.text("Waste %") else None,
                units_per_purchase=_typed(parsed.units_per_purchase), texts=texts,
            )  # fmt: skip
        except LineRefused as e:
            row.mark(None, str(e))
    return filled


def problems(rows: list[GridRow]) -> list[Problem]:
    """Every mark as a Problem (sheet Grid, grid row and column), for the page and tests."""
    return [Problem(ERROR, m, GRID, r.number, c) for r in rows
            for c, ms in sorted(r.marks.items()) for m in ms]  # fmt: skip
