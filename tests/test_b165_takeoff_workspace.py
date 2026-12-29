"""B165 (BS-099): the measuring page keeps the tools beside the drawing. SAMPLE data only."""

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _sheet
from test_b35b_viewer import _page, _url

pytestmark = pytest.mark.django_db


def test_b165_tools_sit_with_the_drawing_and_every_key_has_a_button(team: Team) -> None:
    sheet = _sheet(team)
    html = _page(team, sheet).get(_url(sheet)).content.decode()
    order = [
        html.index(f'id="{name}"') for name in ("main-action", "stage", "panel", "sheet-lines")
    ]
    assert order == sorted(order)  # tool bar, drawing, side panel, then the tables
    bar = html.split('id="main-action"')[1].split('id="stage"')[0]
    for control in ("tools", "deduct", "undo", "clear", "finish", "zoom-out", "zoom-in",
                    "zoom-fit", "show-taken", "readout", "message"):  # fmt: skip
        assert f'id="{control}"' in bar, control
    for key in ("Backspace", "Esc", "Enter"):  # the 8.3a keys are shown on their buttons
        assert f"<kbd>{key}</kbd>" in bar
    panel = html.split('id="panel"')[1].split('id="sheet-lines"')[0]
    for part in ("scale-check", "this-line", "package", "confidence", "line-fields",
                 "count-help", "sheet-progress", "progress"):  # fmt: skip
        assert f'id="{part}"' in panel, part
    assert 'value="TKO-02"' in panel and 'value="TKO-03"' in panel
    needs_check = "No scale check recorded yet." in html or 'id="hold-reasons"' in html
    assert ('<details id="scale-check" open>' in html) == needs_check
