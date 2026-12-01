"""The shared Excel writer and reader (design 7.9, 7.4b; block B26a).

write_workbook() writes each Sheet with its header row, every cell as text (a value that
starts with = + - or @ is kept as text, never a formula: no formula injection), dropdowns
from a visible Lists sheet (7.4b "Lists"), BidSuite-worked-out columns shaded, and a hidden
_bidsuite sheet naming the bid, version, export date and the key of every sheet (6.2: rows
are matched by header name and ID, never by row number).

read_workbook() reads only what write_workbook() wrote: the _bidsuite sheet and the sheets
it names. Uploaded files are untrusted: the zip is checked for size before openpyxl opens
it, and openpyxl parses through defusedxml.

TODO(design): 11.6 and 7.9 give no size limit for an imported workbook; MAX_FILE_BYTES,
MAX_UNZIPPED_BYTES, MAX_SHEETS and MAX_ROWS below are this block's.
"""

import io
import zipfile
from collections.abc import Iterable
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from app.exports.contracts import ReadBook, ReadSheet, Sheet, WorkbookMeta, WorkbookUnreadable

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
    book = Workbook()
    book.remove(book.active)  # type: ignore[arg-type]
    lists = book.create_sheet(LISTS_SHEET) if any(s.choices for s in sheets) else None
    list_col = 0
    info = book.create_sheet(META_SHEET)
    values = [
        ("kind", meta.kind),
        ("bid_ref", meta.bid_ref),
        ("bid_no", meta.bid_no),
        ("version", "" if meta.version is None else str(meta.version)),
        ("exported_at", meta.exported_at.isoformat()),
        ("exported_by", meta.exported_by),
    ]
    for index, sheet in enumerate(sheets):
        ws = book.create_sheet(sheet.name, index)
        values.append((f"sheet:{sheet.name}", sheet.key))
        for c, header in enumerate(sheet.headers, start=1):
            _text_cell(ws, 1, c, header, bold=True)
            ws.column_dimensions[get_column_letter(c)].width = max(12, min(40, len(header) + 2))
        for r, line in enumerate(sheet.rows, start=2):
            for c, value in enumerate(line, start=1):
                _text_cell(ws, r, c, value)
                if c - 1 in sheet.read_only:
                    ws.cell(row=r, column=c).fill = SHADE
        ws.freeze_panes = "B2"
        for c, choices in sheet.choices.items():
            if lists is None or not choices:
                continue
            list_col += 1
            letter = get_column_letter(list_col)
            _text_cell(lists, 1, list_col, f"{sheet.name}: {sheet.headers[c]}", bold=True)
            for r, choice in enumerate(choices, start=2):
                _text_cell(lists, r, list_col, choice)
            rule = DataValidation(
                type="list",
                formula1=f"{LISTS_SHEET}!${letter}$2:${letter}${len(choices) + 1}",
                allow_blank=True,
            )
            ws.add_data_validation(rule)
            column = get_column_letter(c + 1)
            rule.add(f"{column}2:{column}{max(len(sheet.rows) + 1, 2) + 500}")
    for r, (name, value) in enumerate(values, start=1):
        _text_cell(info, r, 1, name)
        _text_cell(info, r, 2, value)
    info.sheet_state = "hidden"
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
