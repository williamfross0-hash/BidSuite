"""The application for payment as a workbook (B158): figures as numbers, ready to copy into the
owner's or a licensed form. Text cells are never formulas; an Unknown is the word, never zero."""

import io
from collections.abc import Sequence
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from app.exports.xlsx import _text_cell

type Cell = str | Decimal


def write(
    banner: str, sheets: Sequence[tuple[str, Sequence[Sequence[Cell]], Sequence[int]]]
) -> bytes:
    """sheets: (tab name, rows, column widths)."""
    book = Workbook()
    for n, (name, rows, widths) in enumerate(sheets):
        ws = book.worksheets[0] if n == 0 else book.create_sheet()
        ws.title = name
        top = [[banner], *rows, [banner]] if banner else rows
        for r, row in enumerate(top, start=1):
            for c, value in enumerate(row, start=1):
                if isinstance(value, Decimal):
                    ws.cell(row=r, column=c, value=value).number_format = "#,##0.00"
                else:
                    _text_cell(ws, r, c, value)
        for c, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(c)].width = width
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
