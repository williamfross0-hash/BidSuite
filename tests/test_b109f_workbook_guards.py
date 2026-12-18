"""B109f: the 8.3a workbook guards in the downloaded takeoff workbook (ported from the
standalone takeoff app, 8.8).

Done when: Takeoff Detail carries the Raw Quantity and Waste % validations and the red,
yellow and orange formats over every line and blank row, and a line flagged for re-measure
has its note (test_workbook_guards); the blank Master Library workbook carries the same
guards (test_blank_workbook_guards).
SAMPLE drawings and values only; nothing is real bid data.
"""

import io
from typing import Any

import pytest
from openpyxl import load_workbook
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b38a_workbook import _bid

from app.takeoff import workbook
from app.takeoff.models import DetailLine


def _detail(data: bytes) -> Any:
    return load_workbook(io.BytesIO(data))[workbook.DETAIL]


def _guards(ws: Any, last: int) -> dict[str, Any]:
    checks = {dv.errorTitle: dv for dv in ws.data_validations.dataValidation}
    rules = {
        r.formula[0]: (str(rng.sqref), r.dxf.fill.start_color.rgb)
        for rng in ws.conditional_formatting
        for r in rng.rules
    }
    assert str(checks["Raw Quantity"].sqref) == f"O2:O{last}"
    assert checks["Raw Quantity"].formula1 == 'OR(O2="Unknown",AND(ISNUMBER(O2),O2>0))'
    waste = checks["Waste %"]
    assert (waste.type, waste.formula1, waste.formula2, str(waste.sqref)) == (
        "decimal", "0", "1", f"R2:R{last}",
    )  # fmt: skip
    red = {f for f, (_, color) in rules.items() if color.endswith("FFC7CE")}
    assert any("COUNTIF($A:$A,$A2)>1" in f for f in red)  # duplicate Item IDs
    assert 'AND($O2="Unknown",$X2="")' in red  # Unknown without an RFI
    assert any("'Sheet Register'!$H:$H" in f and '"Scaled"' in f for f in red)
    assert rules['$O2="Unknown"'] == (f"A2:Z{last}", "FFFFF2CC")  # yellow row
    assert rules['$Z2="Yes"'] == (f"A2:Z{last}", "FFFCE4D6")  # orange row
    return rules


@pytest.mark.django_db
def test_workbook_guards(team: Team) -> None:  # noqa: F811
    bid, run, _hidden = _bid(team)
    DetailLine.objects.filter(pk=run.pk).update(remeasure=True, revision="B")
    ws = _detail(workbook.export_workbook(bid, team.manager.username))
    _guards(ws, 2 + 1 + workbook.BLANK_ROWS)
    row = next(r for r in range(2, 4) if ws.cell(row=r, column=1).value == run.item_id)
    assert ws.cell(row=row, column=26).value == "Yes"
    note = ws.cell(row=row, column=26).comment.text
    assert "Re-measure" in note and "revision B" in note
    other = 5 - row
    assert ws.cell(row=other, column=26).comment is None


def test_blank_workbook_guards() -> None:
    _guards(_detail(workbook.blank_workbook()), 1 + workbook.BLANK_ROWS)
