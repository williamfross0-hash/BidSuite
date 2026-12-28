"""The standard cost-element workbook (B150, BS-073; 7.5b "Output"). Text cells are never
formulas; an Unknown amount is written as the word, never as zero.

TODO(design): 7.5b names no columns; the buyer's format (form mapper) is not covered here.
"""

import io
from collections.abc import Sequence
from decimal import Decimal

from openpyxl import Workbook

from app.exports.xlsx import _text_cell

HEADINGS = ("Element", "Description", "Amount", "Allowability", "Basis", "Rate", "Base")
type Cell = str | Decimal


def write(title: str, banner: str, rows: Sequence[Sequence[Cell]]) -> bytes:
    book = Workbook()
    ws = book.worksheets[0]
    ws.title = "Cost elements"
    top: list[Sequence[Cell]] = [[banner]] if banner else []
    top += [[title], list(HEADINGS), *rows]
    if banner:
        top.append([banner])
    for r, row in enumerate(top, start=1):
        for c, value in enumerate(row, start=1):
            if isinstance(value, Decimal):
                ws.cell(row=r, column=c, value=value).number_format = "#,##0.00"
            else:
                _text_cell(ws, r, c, value)
    for column, width in zip("ABCDEFG", (30, 40, 16, 16, 40, 10, 16), strict=True):
        ws.column_dimensions[column].width = width
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
