"""A copy of an uploaded workbook with the bad cells marked (design 8.7 step 4; B39a).

highlighted_copy(data, marks, banner) opens the uploaded .xlsx, fills each marked cell red
and adds a note with the reason, so the user can fix the file and upload it again. Nothing
else in the file is changed. A non-empty banner (the bid's marking, 4C; CUI marking guide
sent by Bill on 2026-12-09) is set, bold and centred, as the print header and footer of every
sheet, since the copy holds the bid's data whatever bid the file named.
"""

import io
from collections.abc import Iterable
from dataclasses import dataclass

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import PatternFill

RED = PatternFill(fill_type="solid", start_color="FFFFC7CE", end_color="FFFFC7CE")
AUTHOR = "BidSuite"


@dataclass(frozen=True)
class Mark:
    """One cell to mark; row and column count from 1."""

    sheet: str
    row: int
    column: int
    note: str


def highlighted_copy(data: bytes, marks: Iterable[Mark], banner: str = "") -> bytes:
    book = load_workbook(io.BytesIO(data))
    notes: dict[tuple[str, int, int], list[str]] = {}
    for m in marks:
        if m.sheet in book.sheetnames and m.row > 0 and m.column > 0:
            notes.setdefault((m.sheet, m.row, m.column), []).append(m.note)
    for (sheet, row, column), texts in notes.items():
        cell = book[sheet].cell(row=row, column=column)
        cell.fill = RED
        cell.comment = Comment("\n".join(texts), AUTHOR)
    if banner:
        for ws in book.worksheets:
            for edge in (ws.oddHeader, ws.oddFooter):
                if edge is None:
                    continue
                edge.center.text = banner.upper()
                edge.center.font = "-,Bold"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
