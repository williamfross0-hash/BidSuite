"""The estimate workbook export and import, T1–T12 (design 7.9, 7.4b, 7.4c, 6.2; B26a).

export_workbook() writes one sheet per T1–T12 grid, in template order, with the grid's
Word or Product 3 headers in column order and each cell as the grid's row form takes it,
so a marker is never turned into a number (5.1). Columns BidSuite works out (formula
columns) are written for reading and shaded; they are never imported.

import_workbook() is the only Excel import (CLAUDE.md 5, 7.9). It reads an .xlsx that was
uploaded to the bid's Documents (so it was scanned and logged, 4C) and:
- refuses a workbook made for another bid, another bid version, or not by BidSuite;
- matches sheets by the key in the _bidsuite sheet, columns by header name and rows by
  their ID (Item ID on T5), never by row or column position (6.2);
- leaves unchanged rows alone, saves changed rows and adds new rows through the grid's own
  save (grids.save_row), so every grid rule, the change log and the bid revision apply;
  columns not in the file keep their saved values (user edits preserved, 9.5);
- never deletes a row and never renumbers an ID: a row left out of the file is kept;
- runs in one transaction: one refused row refuses the whole file, with every error listed.

TODO(design): 7.9 does not say whether one refused row refuses the whole import (all or
nothing here) or whether a row left out of the file is kept (kept: rows are never deleted).
TODO(design): T4 (takeoff, Section 8) and T5-S (service quotes, 7.11) have no grid yet, so
they are not in the workbook; T7's invitations grid (B3) is not a T1–T12 template.
B26b: live Excel formulas, cross-sheet links, the Price Check sheet and the Product 3 Lists
come from app.estimating.workbooklive; formula cells are still never imported.
TODO(design): a person column is written as the username (the row form takes the user ID);
a file column as the file ID. 7.4c names no display form for either.
TODO(design): 4C "Documents page: every upload and output": the exported workbook is
logged as a download ("workbook:estimate:<bid>") but not stored as a bid file (B13b TODO).
"""

import hashlib
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.core.files import files_root
from app.core.models import BidFile
from app.estimating import grids
from app.estimating.grids import Column, Grid, GridInputError, raw
from app.estimating.models import Bid
from app.estimating.release import latest_version
from app.estimating.workbooklive import live_book
from app.exports.contracts import ReadBook, ReadSheet, Sheet, WorkbookMeta, WorkbookUnreadable
from app.exports.xlsx import read_workbook, write_live_workbook

KIND = "estimate-workbook"
UNKNOWN = "Unknown"
UNKNOWN_KINDS = frozenset({"tracked", "money", "days", "rank"})  # blank input = Unknown
TEMPLATE = re.compile(r"T(\d+)")


class ImportRefused(Exception):
    """The workbook was not imported; nothing was saved. `report` lists why."""

    def __init__(self, report: ImportReport) -> None:
        super().__init__("; ".join(report.errors()))
        self.report = report


@dataclass
class SheetReport:
    key: str
    name: str
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    unchanged: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass
class ImportReport:
    sheets: list[SheetReport] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # about the whole file

    def errors(self) -> list[str]:
        return self.problems + [f"{s.name}: {e}" for s in self.sheets for e in s.errors]


def workbook_grids() -> list[Grid]:
    """The T1–T12 grids in template order (two T7 grids keep their registration order)."""
    found = [(TEMPLATE.fullmatch(g.template), g) for g in grids.GRIDS.values()]
    return [g for m, g in sorted(((m, g) for m, g in found if m), key=lambda p: int(p[0][1]))]


def _columns(grid: Grid) -> list[Column]:
    return [c for c in grid.columns if c.export]


def _sheet_name(grid: Grid) -> str:
    return f"{grid.template} {grid.title}"[:31]


def _out(row: Any, col: Column) -> str:
    """A cell as written to the workbook: the row form's text (a person by username)."""
    if col.kind == "person":
        person = getattr(row, col.name)
        return "" if person is None else str(person.username)
    text = raw(row, col)
    if not text and col.kind in UNKNOWN_KINDS and col.read is None:
        return UNKNOWN  # the marker in words, never a blank that reads as nothing (5.1)
    return text


def _typed(col: Column, text: str, people: dict[str, str]) -> str:
    """A workbook cell as the row form takes it (the inverse of _out)."""
    if col.kind == "person":
        return people.get(text, text)
    if col.kind in UNKNOWN_KINDS and text.lower() == UNKNOWN.lower():
        return ""
    return text


def _meta(bid: Bid, username: str) -> WorkbookMeta:
    version = latest_version(bid)
    return WorkbookMeta(
        kind=KIND,
        bid_ref=str(bid.bid_id),
        bid_no=bid.bid_no,
        version=None if version is None else version.seq,
        exported_at=timezone.now(),
        exported_by=username,
    )


def _grid_data(bid: Bid) -> dict[str, tuple[list[Column], list[Any]]]:
    """Each T1–T12 grid's exported columns and the bid's current rows (latest version
    where the grid is per version), by grid key, in template order."""
    return {
        g.key: (_columns(g), list(grids.rows(g, bid, {}).iterator(chunk_size=500)))
        for g in workbook_grids()
    }


def _sheets(data: dict[str, tuple[list[Column], list[Any]]]) -> tuple[Sheet, ...]:
    grid_of = grids.GRIDS
    return tuple(
        Sheet(
            key=key,
            name=_sheet_name(grid_of[key]),
            headers=tuple(c.header for c in cols),
            rows=tuple(tuple(_out(r, c) for c in cols) for r in rows),
            choices={i: c.choices for i, c in enumerate(cols) if c.choices},
            read_only=frozenset(i for i, c in enumerate(cols) if c.kind == "formula"),
        )
        for key, (cols, rows) in data.items()
    )


def sheets_for(bid: Bid) -> tuple[Sheet, ...]:
    """One Sheet per T1–T12 grid with the bid's current rows, as text."""
    return _sheets(_grid_data(bid))


def export_workbook(bid: Bid, username: str) -> bytes:
    """The estimate workbook (.xlsx) for the bid's current data, with the live formulas,
    cross-sheet links, Price Check sheet and Product 3 Lists of B26b."""
    data = _grid_data(bid)
    sheets = _sheets(data)
    live = live_book(bid, data, {s.key: s for s in sheets})
    return write_live_workbook(_meta(bid, username), sheets, live)


def file_name(bid: Bid) -> str:
    version = latest_version(bid)
    seq = "" if version is None else f"_v{version.seq}"
    day = timezone.localdate().isoformat()
    return re.sub(r"[^A-Za-z0-9._-]", "_", f"Estimate_Workbook_{bid.bid_no}_{day}{seq}.xlsx")


def workbook_files(bid: Bid) -> list[BidFile]:
    """The bid's current .xlsx uploads, newest first (the files an import may read)."""
    files = BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False)
    return [f for f in files.order_by("-uploaded_at") if f.name.lower().endswith(".xlsx")]


def _file_bytes(bid: Bid, file_id: int) -> bytes:
    row = next((f for f in workbook_files(bid) if f.file_id == file_id), None)
    if row is None:
        raise ValueError("not a current .xlsx file of this bid")
    root = files_root().resolve()
    path = (root / row.path).resolve()
    if root not in path.parents:
        raise ValueError("the stored file is outside the file store")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != row.sha256:
        raise ValueError("the stored file does not match its recorded hash")
    return data


def _same(a: str, b: str) -> bool:
    if a == b:
        return True
    try:
        return Decimal(a.replace(",", "")) == Decimal(b.replace(",", ""))
    except InvalidOperation:
        return False


def _apply_sheet(grid: Grid, bid: Bid, user: Any, sheet: ReadSheet, report: SheetReport) -> None:
    by_header = {c.header: c for c in _columns(grid)}
    unknown = [h for h in sheet.headers if h and h not in by_header]  # blank: ignored
    if unknown:
        report.errors.append(f"columns not in {grid.template}: {', '.join(unknown)}")
    id_col = grid.id_column
    if id_col.header not in sheet.headers:
        report.errors.append(f"the {id_col.header} column is missing")
    if report.errors:
        return
    index = {h: i for i, h in enumerate(sheet.headers) if h}
    inputs = [by_header[h] for h in index if by_header[h].kind != "formula"]
    people = {u.username: str(u.pk) for u in grids.team_people(bid)}
    existing = {getattr(r, id_col.name): r for r in grid.of(bid)}
    seen: set[str] = set()
    for line in sheet.rows:
        row_id = line[index[id_col.header]]
        if not row_id:
            report.errors.append(f"a row has no {id_col.header}")
            continue
        if row_id in seen:
            report.errors.append(f"{row_id} appears twice")
            continue
        seen.add(row_id)
        row = existing.get(row_id)
        typed = {c.name: line[index[c.header]] for c in inputs}
        if row is not None and all(_same(typed[c.name], _out(row, c)) for c in inputs):
            report.unchanged += 1
            continue
        data = grid.initial(bid) if row is None else {c.name: raw(row, c) for c in grid.columns}
        for col in inputs:
            data[col.name] = _typed(col, typed[col.name], people)
        try:
            grids.save_row(grid, bid, user, data, row)
        except GridInputError as exc:
            for name, message in exc.errors.items():
                where = grid.column(name)
                report.errors.append(f"{row_id} {where.header if where else ''}: {message}")
            continue
        (report.added if row is None else report.changed).append(row_id)


def apply_book(bid: Bid, book: ReadBook, user: Any) -> ImportReport:
    """Checks and applies a read workbook in one transaction; raises ImportRefused."""
    report = ImportReport()
    meta = book.meta
    version = latest_version(bid)
    if meta.get("kind") != KIND:
        report.problems.append("not a BidSuite estimate workbook")
    elif meta.get("bid_ref") != str(bid.bid_id):
        report.problems.append(f"this workbook is for bid {meta.get('bid_no', '')}, not this bid")
    elif meta.get("version", "") != ("" if version is None else str(version.seq)):
        report.problems.append(
            f"this workbook was exported from version {meta.get('version') or 'none'}; "
            "export the current version and make the changes there"
        )
    if report.problems:
        raise ImportRefused(report)
    keyed = {g.key: g for g in workbook_grids()}
    with transaction.atomic():
        for sheet in book.sheets:
            sheet_report = SheetReport(key=sheet.key, name=sheet.name)
            report.sheets.append(sheet_report)
            grid = keyed.get(sheet.key)
            if grid is None:
                sheet_report.errors.append("not a T1–T12 sheet of this workbook")
                continue
            _apply_sheet(grid, bid, user, sheet, sheet_report)
        if report.errors():
            transaction.set_rollback(True)
    if report.errors():
        raise ImportRefused(report)
    return report


def import_workbook(bid: Bid, file_id: int, *, by: Any) -> ImportReport:
    """Imports an uploaded estimate workbook (a current .xlsx file of the bid)."""
    try:
        book = read_workbook(_file_bytes(bid, file_id))
    except (ValueError, WorkbookUnreadable) as exc:
        raise ImportRefused(ImportReport(problems=[str(exc)])) from None
    return apply_book(bid, book, by)
