"""T16a (design 8.9.5): Snap to the drawing's own lines, and the 45° lock. SAMPLE data only."""

import json
import shutil
import subprocess
from typing import Any

import pytest
from django.urls import reverse
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35b_viewer import _config, _url
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import _viewer

from app.takeoff.pages import STATIC

# A square 100 to 200 drawn as four strokes, a line through it, a white patch, a curve, a line
# inside a moved and scaled form, a clip path and an annotation (the last two are not lines).
SHEET = """
const O = { save: 10, restore: 11, transform: 12, stroke: 20, closeStroke: 21, fill: 22, eoFill: 23,
  fillStroke: 24, eoFillStroke: 25, closeFillStroke: 26, closeEOFillStroke: 27, endPath: 28,
  setStrokeRGBColor: 58, setFillRGBColor: 59, paintFormXObjectBegin: 74, paintFormXObjectEnd: 75,
  beginAnnotation: 80, endAnnotation: 81, constructPath: 91 };
const fn = [], args = [];
const op = (f, a) => { fn.push(f); args.push(a); };
const path = (paint, ...d) => op(O.constructPath, [paint, [new Float32Array(d)], null]);
path(O.stroke, 0,100,100, 1,200,100, 1,200,200, 1,100,200, 4);
path(O.stroke, 0,50,150, 1,250,150);
op(O.save); op(O.setFillRGBColor, ["#ffffff"]); path(O.fill, 0,300,300, 1,400,300, 1,400,400, 4);
op(O.restore);
op(O.save); op(O.setStrokeRGBColor, ["#ffffff"]); path(O.stroke, 0,100,120, 1,100,130);
op(O.restore);
path(O.stroke, 0,500,500, 2,500,550,550,600,600,600);
op(O.paintFormXObjectBegin, [[2,0,0,2,10,20], null]); path(O.stroke, 0,0,300, 1,20,300);
op(O.paintFormXObjectEnd);
path(O.endPath, 0,0,0, 1,999,999);
op(O.beginAnnotation, []); path(O.stroke, 0,0,0, 1,999,0); op(O.endAnnotation);
const { pieces, full } = V.lines({ fnArray: fn, argsArray: args }, O);
const ix = V.index(pieces);
"""


def _run(script: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    module = (STATIC / "vectors.mjs").as_uri()
    code = f"import * as V from {json.dumps(module)};{SHEET}console.log(JSON.stringify({script}));"
    done = subprocess.run(  # noqa: S603 (a fixed program and this file's own script)
        [node, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_t16a_reads_the_lines_of_the_drawing_only() -> None:
    got = _run("{ n: pieces.length, full, form: pieces.at(-1), most: V.MOST }")
    assert got["n"] == 4 + 1 + 8 + 1  # no white patch or line, clip path or annotation
    assert got["form"] == [10, 620, 50, 620, True, True]  # the form is moved and scaled
    assert got["full"] is False


def test_t16a_a_click_goes_to_the_nearest_corner_crossing_or_line() -> None:
    got = _run(
        "[V.nearest(ix, 103, 97, 6), V.nearest(ix, 197, 147, 6), V.nearest(ix, 130, 104, 6),"
        " V.nearest(ix, 160, 175, 6), V.nearest(ix, 350, 300, 6)]"
    )
    assert got[0] == {"p": [100, 100], "kind": "end"}
    assert got[1] == {"p": [200, 150], "kind": "crossing"}
    assert got[2] == {"p": [130, 100], "kind": "line"}
    assert got[3] is None and got[4] is None  # nothing near, and the white patch is no line


def test_t16a_the_lock_runs_at_45_degrees_and_stops_on_a_line() -> None:
    got = _run(
        "[V.lock([0, 0], 50, 4).p, V.lock([0, 0], 30, 34).p, V.lock([0, 0], -3, -40).p,"
        " V.along(ix, [120, 120], V.lock([120, 120], 147, 148), 6),"
        " V.along(ix, [120, 60], V.lock([120, 60], 198, 61), 6),"
        " V.along(ix, [180, 98], V.lock([180, 98], 203, 98.5), 6)]"
    )
    assert got[0] == [50, 0]
    assert got[1] == pytest.approx([32, 32]) and got[2] == [0, -40]
    assert got[3]["kind"] == "crossing" and got[3]["p"] == pytest.approx([150, 150])
    assert got[4] is None  # no line within reach on that direction
    assert got[5]["kind"] == "level" and got[5]["p"] == pytest.approx([200, 98])


@pytest.mark.django_db
def test_t16a_the_viewer_offers_both_and_remembers_them(team: Team) -> None:
    sheet, client, _measurements = _viewer(team)
    html = client.get(_url(sheet)).content.decode()
    assert 'id="snap"' in html and 'id="lock-45"' in html
    answer = client.get(_config(html)["vectors"])
    assert answer.status_code == 200 and answer["Content-Type"] == "text/javascript"
    keep = reverse("takeoff_viewer_choices", args=[sheet.bid.bid_id])
    assert _post(client, keep, {"lock45": True}).status_code == 200
    assert _config(client.get(_url(sheet)).content.decode())["choices"]["lock45"] is True
