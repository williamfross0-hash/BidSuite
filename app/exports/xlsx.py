"""The shared Excel writer and reader (design 7.9, 7.4b; block B26a).

write_workbook() writes each Sheet with its header row, every cell as text (a value that
starts with = + - or @ is kept as text, never a formula: no formula injection), dropdowns
from a visible Lists sheet (7.4b "Lists"), BidSuite-worked-out columns shaded, and a hidden
_bidsuite sheet naming the bid, version, export date and the key of every sheet (6.2: rows
are matched by header name and ID, never by row number).

read_workbook() reads only what write_workbook() wrote: the _bidsuite sheet and the sheets
it names. Uploaded files are untrusted: the zip is checked for size before openpyxl opens
it, and openpyxl parses through defusedxml.

write_live_workbook() (B26b) adds what live.LiveBook gives: live formulas made by BidSuite,
number cells, cell notes, formula rows pre-filled below the data, named Lists columns
(Product 3 Lists, 7.4b) that dropdowns point at, and read-only extra sheets. A formula
cell is read back by read_workbook() as its cached value (blank until Excel saves it).

B38a (takeoff workbook, 8.5, 8.7): LiveBook.protect protects every sheet, leaving only the
input cells of keyed sheets unlocked (header rows, LiveSheet.locked formula columns and
LiveSheet.read_only sheets stay locked; filters, sorting and column widths still work), and
the hidden _bidsuite sheet is protected too. LiveBook.filters puts a filter on each keyed
sheet's header row; LiveBook.meta adds rows to _bidsuite after the sheet keys.
B64c: LiveSheet.first_input keeps the rows above it locked (the takeoff QA Checks sheet's
fourteen check rows stay locked; its easy-to-miss answer rows below them are input cells).
TODO(design): 8.7 gives no protection password; a password kept in code would be a shared
secret, so sheets are protected without one (protection guards against typing slips, 8.7).

B26c1 (Bid Raw Data, 7.9a): LiveBook.front sheets come first (read-only, never named in
_bidsuite), and LiveBook.banner is printed in the centre header and footer of every sheet.
TODO(design): 4C/7.9a give no banner wording or placement; a banner row on every sheet
would move B26b's formula rows, so the banner is the print header and footer here.

TODO(design): 11.6 and 7.9 give no size limit for an imported workbook; MAX_FILE_BYTES,
MAX_UNZIPPED_BYTES, MAX_SHEETS and MAX_ROWS below are this block's.

B45c1 (purchasing workbook, 9.2a): LiveSheet.top rows are written above a keyed sheet's
header (the Purchasing control block, Vendors A2/B2 Search_Mode); _bidsuite records
"top:<sheet>" = their count and read_workbook() skips them, so the header is still found by
name. LiveBook.hidden sheets are written hidden (the Agent Baseline) and LiveBook.hide_lists
hides the Lists sheet the dropdowns point at.
"""

import io
import zipfile
from collections.abc import Iterable
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill, Protection
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from app.exports.contracts import ReadBook, ReadSheet, Sheet, WorkbookMeta, WorkbookUnreadable
from app.exports.live import LiveBook, LiveCell, LiveSheet

META_SHEET = "_bidsuite"
LISTS_SHEET = "Lists"
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_UNZIPPED_BYTES = 200 * 1024 * 1024
MAX_SHEETS = 40
MAX_ROWS = 50_000
SHADE = PatternFill("solid", start_color="F2F2F2", end_color="F2F2F2")


def _text_cell(ws: Any, row: int, col: int, value: str, bold: bool = False) -> None:
    cell = ws.cell(row=row, column=col, value=value)
    cell.data_type = "s"  # never a formula, whatever the first character is
    if bold:
        cell.font = Font(bold=True)


def write_workbook(meta: WorkbookMeta, sheets: tuple[Sheet, ...], /) -> bytes:
    """The .xlsx bytes for these sheets, in order, then Lists and _bidsuite."""
    return write_live_workbook(meta, sheets, LiveBook())


class _Lists:
    """The Lists sheet: named columns first (Product 3, B26b), then any other list."""

    def __init__(self, ws: Any, named: tuple[tuple[str, tuple[str, ...]], ...]) -> None:
        self.ws = ws
        self.columns: dict[str, tuple[str, tuple[str, ...]]] = {}
        for name, choices in named:
            self.add(name, choices)

    def add(self, name: str, choices: tuple[str, ...]) -> str:
        col = len(self.columns) + 1
        _text_cell(self.ws, 1, col, name, bold=True)
        for r, choice in enumerate(choices, start=2):
            _text_cell(self.ws, r, col, choice)
        self.columns[name] = (get_column_letter(col), choices)
        return name

    def find(self, choices: tuple[str, ...]) -> str | None:
        return next((n for n, (_, c) in self.columns.items() if set(c) == set(choices)), None)

    def bind(self, ws: Any, column: int, name: str, last: int, first: int = 2) -> None:
        letter, choices = self.columns[name]
        if not choices:
            return  # an empty list (no business units yet): no dropdown
        rule = DataValidation(
            type="list",
            formula1=f"{LISTS_SHEET}!${letter}$2:${letter}${len(choices) + 1}",
            allow_blank=True,
        )
        ws.add_data_validation(rule)
        col = get_column_letter(column + 1)
        rule.add(f"{col}{first}:{col}{last}")


def _live_cell(ws: Any, row: int, col: int, live: LiveCell) -> None:
    cell = ws.cell(row=row, column=col)
    if live.formula:
        cell.value = live.formula  # BidSuite's own template: a live formula
    elif live.number is not None:
        cell.value = Decimal(f"{live.number:f}")
        cell.data_type = "n"
    if live.note:
        cell.comment = Comment(live.note, "BidSuite")


def _write_sheet(ws: Any, sheet: Sheet, live: LiveSheet) -> None:
    o = len(live.top)  # rows above the header (B45c1)
    for r, line in enumerate(live.top, start=1):
        for c, value in enumerate(line, start=1):
            _text_cell(ws, r, c, value, bold=c == 1)
    for c, header in enumerate(sheet.headers, start=1):
        _text_cell(ws, o + 1, c, header, bold=True)
        ws.column_dimensions[get_column_letter(c)].width = max(12, min(40, len(header) + 2))
    for r, line in enumerate(sheet.rows, start=o + 2):
        for c, value in enumerate(line, start=1):
            _text_cell(ws, r, c, value)
            if c - 1 in sheet.read_only:
                ws.cell(row=r, column=c).fill = SHADE
    for (r, c), cell in live.cells.items():
        _live_cell(ws, o + r + 2, c + 1, cell)
    for r in range(o + len(sheet.rows) + 2, o + len(sheet.rows) + 2 + live.blank_rows):
        for c, template in live.blank_formulas.items():
            ws.cell(row=r, column=c + 1, value=template.format(r=r)).fill = SHADE
    ws.freeze_panes = f"B{o + 2}"


UNLOCKED = Protection(locked=False)


def _protect(ws: Any) -> None:
    ws.protection.sheet = True
    ws.protection.autoFilter = False  # False = allowed while protected
    ws.protection.sort = False
    ws.protection.formatColumns = False


def _unlock_inputs(ws: Any, sheet: Sheet, part: LiveSheet, last: int) -> None:
    """Unlock every data cell of the keyed sheet except its locked (formula) columns."""
    for r, c in part.top_lists:
        ws.cell(row=r + 1, column=c + 1).protection = UNLOCKED
    if part.read_only:
        return
    for c in range(max(len(sheet.headers), max((len(row) for row in sheet.rows), default=0))):
        if c in part.locked:
            continue
        for r in range(2 + len(part.top) + part.first_input, last + 1):
            ws.cell(row=r, column=c + 1).protection = UNLOCKED


def write_live_workbook(meta: WorkbookMeta, sheets: tuple[Sheet, ...], live: LiveBook) -> bytes:
    """As write_workbook(), plus live formulas, numbers, notes and named Lists (B26b).
    Extra sheets follow the keyed sheets; they are not named in _bidsuite, so an import
    never reads them."""
    book = Workbook()
    book.remove(book.active)  # type: ignore[arg-type]
    wanted = (
        live.lists
        or any(s.choices for s in sheets)
        or any(p.top_lists for p in live.sheets.values())
    )
    lists = _Lists(book.create_sheet(LISTS_SHEET), live.lists) if wanted else None
    info = book.create_sheet(META_SHEET)
    values = [
        ("kind", meta.kind),
        ("bid_ref", meta.bid_ref),
        ("bid_no", meta.bid_no),
        ("version", "" if meta.version is None else str(meta.version)),
        ("exported_at", meta.exported_at.isoformat()),
        ("exported_by", meta.exported_by),
    ]
    for index, front in enumerate(live.front):
        _write_sheet(book.create_sheet(front.name, index), front, LiveSheet())
    for index, sheet in enumerate(sheets, start=len(live.front)):
        ws = book.create_sheet(sheet.name, index)
        values.append((f"sheet:{sheet.name}", sheet.key))
        part = live.sheets.get(sheet.key, LiveSheet())
        o = len(part.top)
        if o:
            values.append((f"top:{sheet.name}", str(o)))
        _write_sheet(ws, sheet, part)
        last = o + max(len(sheet.rows) + 1, 2) + max(500, part.blank_rows)
        if live.filters:
            right = get_column_letter(len(sheet.headers))
            ws.auto_filter.ref = f"A{o + 1}:{right}{max(ws.max_row, o + 1)}"
        if live.protect:
            _unlock_inputs(ws, sheet, part, last)
        if lists is None:
            continue
        for c, name in part.lists.items():
            lists.bind(ws, c, name, last, o + 2)
        for c, choices in sheet.choices.items():
            if c in part.lists or not choices:
                continue
            name = lists.find(choices) or lists.add(f"{sheet.name}: {sheet.headers[c]}", choices)
            lists.bind(ws, c, name, last, o + 2)
        for (r, c), choices in part.top_lists.items():
            name = lists.find(choices) or lists.add(f"{sheet.name}: row {r + 1}", choices)
            lists.bind(ws, c, name, r + 1, r + 1)
    for index, (sheet, part) in enumerate(live.extra, start=len(live.front) + len(sheets)):
        _write_sheet(book.create_sheet(sheet.name, index), sheet, part)
    for sheet in live.hidden:
        hidden = book.create_sheet(sheet.name)
        _write_sheet(hidden, sheet, LiveSheet())
        hidden.sheet_state = "hidden"
    if lists is not None and live.hide_lists:
        lists.ws.sheet_state = "hidden"
    if live.banner:
        for ws in book.worksheets:
            for edge in (ws.oddHeader, ws.oddFooter):
                if edge is not None:
                    edge.center.text = live.banner
                    edge.center.font = "-,Bold"  # bold, centred (CUI marking guide; B38a)
    for r, (name, value) in enumerate([*values, *live.meta], start=1):
        _text_cell(info, r, 1, name)
        _text_cell(info, r, 2, value)
    info.sheet_state = "hidden"
    if live.protect:
        for ws in book.worksheets:
            _protect(ws)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def as_text(value: object) -> str:
    """A cell value read back as the text the grid takes (Excel may have typed it)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{Decimal(repr(value)).normalize():f}"
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value).strip()


def _check_zip(data: bytes) -> None:
    if len(data) > MAX_FILE_BYTES:
        raise WorkbookUnreadable("the file is larger than 20 MB")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            unzipped = sum(i.file_size for i in archive.infolist())
    except zipfile.BadZipFile:
        raise WorkbookUnreadable("not an .xlsx file") from None
    if unzipped > MAX_UNZIPPED_BYTES:
        raise WorkbookUnreadable("the file unpacks to more than 200 MB")


def _lines(ws: Any) -> Iterable[tuple[str, ...]]:
    for count, row in enumerate(ws.iter_rows(values_only=True)):
        if count > MAX_ROWS:
            raise WorkbookUnreadable(f"sheet {ws.title} has more than {MAX_ROWS} rows")
        yield tuple(as_text(v) for v in row)


def read_workbook(data: bytes, /) -> ReadBook:
    """The _bidsuite values and every sheet it names; raises WorkbookUnreadable."""
    _check_zip(data)
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many kinds for a damaged file
        raise WorkbookUnreadable(f"the workbook cannot be read: {type(exc).__name__}") from None
    try:
        if META_SHEET not in book.sheetnames or len(book.sheetnames) > MAX_SHEETS:
            raise WorkbookUnreadable("not a BidSuite workbook (no _bidsuite sheet)")
        meta = {k: v for k, v, *_ in _lines(book[META_SHEET]) if k}
        sheets = []
        for name, key in meta.items():
            if not name.startswith("sheet:"):
                continue
            title = name.removeprefix("sheet:")
            if title not in book.sheetnames:
                continue  # a sheet the user removed: its rows are left as they are
            lines = iter(_lines(book[title]))
            top = meta.get(f"top:{title}", "0")
            for _ in range(int(top) if top.isdigit() else 0):
                next(lines, ())  # rows above the header (B45c1)
            headers = next(lines, ())
            while headers and not headers[-1]:
                headers = headers[:-1]
            rows = tuple(
                (line + ("",) * len(headers))[: len(headers)]
                for line in lines
                if any(line[: len(headers)])
            )
            sheets.append(ReadSheet(key=key, name=title, headers=headers, rows=rows))
        return ReadBook(meta=meta, sheets=tuple(sheets))
    finally:
        book.close()
