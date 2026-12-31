"""T16b (design 8.9.5): Fill outlines the closed-in area around a click. SAMPLE data only."""

import json
import shutil
import subprocess
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35b_viewer import _config, _url
from test_t4_segments_slope_split import _viewer

from app.takeoff.pages import STATIC

# Two rooms, 200 x 150 points each, with a 27 point door between them; a shaft in the left
# room, a wall that pokes into it and a dashed column line through it.
SHEET = """
const P = (...a) => a.map((s) => [...s, true, true]), box = [0, 0, 1224, 792];
const R = (a, b, c, d) => P([a, b, c, b], [c, b, c, d], [c, d, a, d], [a, d, a, b]);
const shut = R(100, 100, 300, 250), shaft = R(150, 150, 180, 190), poke = P([300, 120, 260, 120]);
const door = [...P([100, 100, 300, 100], [300, 100, 300, 160], [300, 187, 300, 250],
  [300, 250, 100, 250], [100, 250, 100, 100]), ...P([300, 100, 500, 100], [500, 100, 500, 250],
  [500, 250, 300, 250])];
const dash = (_, k) => [220, 100 + k * 11, 220, 107 + k * 11, true, true];
const dashes = Array.from({ length: 14 }, dash);
const go = (o) => { const r = V.fill({ box, seed: [120, 200], ...o });
  return r.why ? r.why
    : { area: V.size(r.outline), outline: r.outline, islands: r.islands.map(V.size) }; };
"""


def _run(script: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    module = (STATIC / "fill.mjs").as_uri()
    code = f"import * as V from {json.dumps(module)};{SHEET}console.log(JSON.stringify({script}));"
    done = subprocess.run(  # noqa: S603 (a fixed program and this file's own script)
        [node, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_t16b_a_closed_room_is_outlined_on_its_own_corners() -> None:
    got = _run("go({ pieces: [...shut, ...poke] })")
    assert got["area"] == pytest.approx(30000)
    assert sorted(got["outline"]) == [[100, 100], [100, 250], [300, 100], [300, 250]]
    assert got["islands"] == []  # a line that only pokes in is not an island


def test_t16b_what_stands_inside_is_an_island() -> None:
    got = _run("go({ pieces: [...shut, ...shaft, ...dashes] })")
    assert got["area"] == pytest.approx(30000)
    assert got["islands"] == [pytest.approx(1200)]  # the shaft; the dashes enclose nothing


def test_t16b_something_tied_to_the_wall_by_one_line_is_an_island() -> None:
    tied = "[...shut, ...R(231, 160, 249, 178), ...P([240, 100, 240, 160])]"  # on its duct line
    got = _run(f"go({{ pieces: {tied} }})")
    assert got["area"] == pytest.approx(30000) and len(got["outline"]) == 4
    assert got["islands"] == [pytest.approx(324)]


def test_t16b_an_opening_is_closed_only_up_to_the_width_entered() -> None:
    runs = "[go({ pieces: door }), go({ pieces: door, gap: 20 }), go({ pieces: door, gap: 28 }),"
    got = _run(runs + " go({ pieces: [...door, ...dashes], gap: 28 })]")
    assert [g["area"] for g in got[:2]] == [pytest.approx(60000)] * 2  # both rooms
    assert [g["area"] for g in got[2:]] == [pytest.approx(30000)] * 2  # a straight line at the door
    edge = "[...door, [300, 160, 300, 187, true, true]]"  # a boundary line drawn by the person
    assert _run(f"go({{ pieces: {edge} }})")["area"] == pytest.approx(30000)


def test_t16b_a_place_that_cannot_be_filled_says_why() -> None:
    got = _run(
        "[go({ pieces: P([100, 100, 300, 100], [300, 100, 300, 250]) }),"
        " go({ pieces: shut, seed: [100, 200] }), go({ pieces: shut, seed: [-5, 9] }),"
        " go({ pieces: shut, gap: 160 })]"
    )
    assert got == ["open", "line", "outside", "narrow"]


def test_t16b_a_scan_is_filled_from_its_dark_spots() -> None:
    got = _run(
        "(() => { const g = V.grid(box), dark = new Uint8Array(g.nx * g.ny);"
        " const at = (v, o) => Math.floor((v - o) / g.cell);"
        " for (let x = 98; x < 303; x += .25) for (const y of [98, 99, 100, 250, 251, 252])"
        "  dark[at(y, g.y0) * g.nx + at(x, g.x0)] = 1;"
        " for (let y = 98; y < 253; y += .25) for (const x of [98, 99, 100, 300, 301, 302])"
        "  dark[at(y, g.y0) * g.nx + at(x, g.x0)] = 1;"
        " for (let k = 0; k < dark.length - g.nx; k++)"
        "  if (dark[k + 1] || dark[k + g.nx]) dark[k] = 1;"
        " return go({ pieces: [], dark }); })()"
    )
    assert got["area"] == pytest.approx(30000, rel=0.02)  # as fine as the picture allows


@pytest.mark.django_db
def test_t16b_the_viewer_offers_fill_for_a_scaled_sheet(team: Team) -> None:
    sheet, client, _measurements = _viewer(team)
    html = client.get(_url(sheet)).content.decode()
    for part in ('id="fill"', 'id="fill-gap"', 'id="fill-edge"', 'id="fill-islands"'):
        assert part in html
    assert 'id="fill-gap" size="4" inputmode="decimal" autocomplete="off"' in html  # left empty
    answer = client.get(_config(html)["fill"])
    assert answer.status_code == 200 and answer["Content-Type"] == "text/javascript"
