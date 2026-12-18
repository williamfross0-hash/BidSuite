"""Workbook guards on the downloaded takeoff workbook (design 8.3a "Workbook guards"; B109f,
ported from the standalone takeoff app, 8.8).

8.3a: "Raw Quantity accepts only a number above 0 or Unknown, and Waste % only 0 to 100%. Red
cells flag duplicate Item IDs, Unknown without an RFI, and Scaled lines on sheets without a
passing scale check; Unknown rows are yellow; lines flagged for re-measure are orange with a
note. The upload re-checks everything (8.7)".

guard(data, lines) opens the workbook made by app.takeoff.workbook, adds the two data
validations and the conditional formats to Takeoff Detail (on every line and blank row, so
they follow what the user types), puts a note on the Re-measure cell of each flagged line,
and saves it. Nothing else in the file changes. The colours are live formulas, so a fixed row
loses its colour in Excel; 11.6 "never colour alone": each colour has a matching word (Unknown,
Yes in Re-measure, the Sheet Register's Scale Check) and the upload's own messages.
Waste % is a fraction in the cell (5% = 0.05), as the S formula reads it, so 0 to 100% is
0 to 1. A cell already holding a word (an Unknown waste, Not applicable) is kept: Excel
checks only what is typed. Red cells take priority over the row colours (added first).
"""

import io
from collections.abc import Iterable

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule, Rule
from openpyxl.styles import PatternFill
from openpyxl.utils import column_index_from_string
from openpyxl.worksheet.datavalidation import DataValidation

from app.takeoff.models import DetailLine

RED = PatternFill(fill_type="solid", start_color="FFFFC7CE", end_color="FFFFC7CE")
YELLOW = PatternFill(fill_type="solid", start_color="FFFFF2CC", end_color="FFFFF2CC")
ORANGE = PatternFill(fill_type="solid", start_color="FFFCE4D6", end_color="FFFCE4D6")
AUTHOR = "BidSuite"
REGISTER = "Sheet Register"
# Takeoff Detail columns (8.2 T4 order, app.takeoff.workbook.DETAIL_HEADERS).
ITEM, SHEET, METHOD, RAW, WASTE, RFI, REMEASURE, LAST = "A", "K", "N", "O", "R", "X", "Z", "Z"


def _validations(last: int) -> tuple[tuple[str, DataValidation], ...]:
    raw = DataValidation(
        type="custom", formula1=f'OR({RAW}2="Unknown",AND(ISNUMBER({RAW}2),{RAW}2>0))',
        allow_blank=True, showErrorMessage=True, errorTitle="Raw Quantity",
        error="Enter a number above 0, or Unknown with a Linked RFI ID.",
    )  # fmt: skip
    waste = DataValidation(
        type="decimal", operator="between", formula1="0", formula2="1", allow_blank=True,
        showErrorMessage=True, errorTitle="Waste %",
        error="Enter a percentage from 0% to 100% (5% is 0.05).",
    )  # fmt: skip
    return ((f"{RAW}2:{RAW}{last}", raw), (f"{WASTE}2:{WASTE}{last}", waste))


def _rule(formula: list[str], fill: PatternFill) -> Rule:
    made: Rule = FormulaRule(formula=formula, fill=fill)  # type: ignore[no-untyped-call]
    return made


def _formats(last: int) -> tuple[tuple[str, Rule], ...]:
    scaled = (
        f'AND(${METHOD}2="Scaled",${SHEET}2<>"",'
        f"COUNTIFS('{REGISTER}'!$A:$A,${SHEET}2,'{REGISTER}'!$H:$H,\"Pass\")=0)"
    )
    return (
        (f"{ITEM}2:{ITEM}{last}",
         _rule([f'AND(${ITEM}2<>"",COUNTIF(${ITEM}:${ITEM},${ITEM}2)>1)'], RED)),
        (f"{RAW}2:{RAW}{last}",
         _rule([f'AND(${RAW}2="Unknown",${RFI}2="")'], RED)),
        (f"{RFI}2:{RFI}{last}",
         _rule([f'AND(${RAW}2="Unknown",${RFI}2="")'], RED)),
        (f"{SHEET}2:{SHEET}{last}", _rule([scaled], RED)),
        (f"A2:{LAST}{last}", _rule([f'${RAW}2="Unknown"'], YELLOW)),
        (f"A2:{LAST}{last}", _rule([f'${REMEASURE}2="Yes"'], ORANGE)),
    )  # fmt: skip


def remeasure_note(line: DetailLine) -> str:
    return (
        f"Re-measure: sheet {line.sheet_ref} was revised (revision {line.revision or 'not given'})."
        " Measure this line again on the new sheet."
    )


def guard(data: bytes, lines: Iterable[DetailLine], detail: str, rows: int) -> bytes:
    """data: the workbook; lines: the Takeoff Detail lines in row order from row 2; detail:
    the sheet name; rows: the data rows plus the blank rows below them."""
    book = load_workbook(io.BytesIO(data))
    sheet = book[detail]
    last = rows + 1
    for cells, rule in _validations(last):
        sheet.add_data_validation(rule)
        rule.add(cells)
    for cells, fmt in _formats(last):
        sheet.conditional_formatting.add(cells, fmt)
    column = column_index_from_string(REMEASURE)
    for r, line in enumerate(lines, start=2):
        if line.remeasure:
            sheet.cell(row=r, column=column).comment = Comment(remeasure_note(line), AUTHOR)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
