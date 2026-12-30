"""T7 (design 8.9.2 Type the size; AT-T36): a shape given by numbers from a start point.
SAMPLE data only."""

from decimal import Decimal
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import _line, _viewer

from app.takeoff import typedshape
from app.takeoff.models import Measurement

pytestmark = pytest.mark.django_db
D = Decimal
START = ["300", "300"]
SCALE = '1/4" = 1\'-0"'  # 18 pt to the foot
BODY: dict[str, Any] = {"package": "MECH", "description": "SAMPLE", "confidence": "Medium"}


def _typed(shape: str, **values: Any) -> dict[str, Any]:
    return {"typed": {"shape": shape, "start": START, "turn": 0, **values}}


def _save(client: Any, url: str, tool: str, geometry: dict[str, Any], **more: Any) -> Any:
    return _post(client, url, {**BODY, "tool": tool, "geometry": geometry, **more})


def _box(points: list[Any]) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    xs, ys = [D(p[0]) for p in points], [D(p[1]) for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def test_at_t36_a_typed_rectangle(team: Team) -> None:
    sheet, client, url = _viewer(team)
    saved = _save(client, url, "Area", _typed("rectangle", width="20", height="10"))
    assert saved.status_code == 201, saved.content
    data = saved.json()
    assert (data["quantity"]["value"], data["unit"]) == ("200.0000", "SF")
    line = _line(sheet, data["item_id"])
    assert line.method == "Written Dimension"
    assert line.formula.startswith(f"Typed rectangle 20 x 10 at {SCALE}, gross 200"), line.formula
    # the start is the lower left corner: up and to the right of it on the page
    assert _box(data["geometry"]["outline"]) == (D(300), D(300), D(660), D(480))
    # feet and inches, with an opening, and as a volume
    hole = _pts((320, 320), (338, 320), (338, 356), (320, 356))  # 1 x 2 ft
    geometry = {**_typed("rectangle", width="20'-6\"", height="10"), "deductions": [hole]}
    cut = _save(client, url, "Area", geometry).json()
    assert cut["quantity"]["value"] == "203.0000"
    slab = _save(client, url, "Volume", geometry, depth="").json()
    assert slab["quantity"] == {"value": None, "marker": "Unknown"}  # a blank depth
    ring = _save(client, url, "Length", _typed("rectangle", width="20", height="10")).json()
    assert (ring["quantity"]["value"], ring["unit"]) == ("60.0000", "LF")


def test_at_t36_typed_sides_match_the_clicked_shape(team: Team) -> None:
    sheet, client, url = _viewer(team)
    clicked = _save(client, url, "Area", {"outline": _pts((300, 300), (660, 300), (660, 480))})
    want = D(clicked.json()["quantity"]["value"])
    assert want == 100
    assert _line(sheet, clicked.json()["item_id"]).method == "Scaled"
    sides = [{"length": "20", "angle": "0"}, {"length": "10", "angle": "90"}]
    for given in (sides, [*sides, {"length": "22.3607", "angle": "206.565"}]):  # closed or not
        made = _save(client, url, "Area", _typed("sides", sides=given)).json()
        assert abs(D(made["quantity"]["value"]) - want) < D("0.01")
        assert len(made["geometry"]["outline"]) == 3
    formula = _line(sheet, made["item_id"]).formula
    assert "Typed sides 20 at 0°, 10 at 90°, 22.3607 at 206.565°" in formula
    run = _save(client, url, "Length", _typed("sides", sides=sides)).json()
    assert run["quantity"]["value"] == "30.0000" and len(run["geometry"]["points"]) == 3


def test_t7_a_typed_circle_has_the_circles_own_size(team: Team) -> None:
    _sheet, client, url = _viewer(team)
    pad = _save(client, url, "Area", _typed("circle", radius="10")).json()
    assert pad["quantity"]["value"] == "314.1593"  # pi x 10 x 10
    round_ = _save(client, url, "Length", _typed("circle", radius="10")).json()
    assert round_["quantity"]["value"] == "62.8319"  # 2 x pi x 10
    x0, y0, x1, y1 = _box(pad["geometry"]["outline"])
    assert abs((x0 + x1) / 2 - 300) < D("0.001") and abs((y0 + y1) / 2 - 300) < D("0.001")


def test_t7_the_saved_size_is_the_typed_one_whatever_the_browser_sends(team: Team) -> None:
    sheet, client, url = _viewer(team)
    other = _pts((0, 0), (9, 0), (9, 9))
    wrong = {**_typed("rectangle", width="20", height="10"), "outline": other}
    data = _save(client, url, "Area", wrong).json()
    assert data["quantity"]["value"] == "200.0000"
    # a turned sheet: right as viewed at 90 degrees is up the page
    turned = {"typed": {**wrong["typed"], "turn": 90}}
    seen = _save(client, url, "Area", turned).json()
    assert seen["quantity"]["value"] == "200.0000"
    assert _box(seen["geometry"]["outline"]) == (D(120), D(300), D(300), D(660))
    # drawing it first saves nothing
    before = Measurement.objects.filter(sheet=sheet).count()
    ask = {"draw_typed": True, "tool": "Area", "geometry": _typed("circle", radius="5")}
    drawn = _post(client, url, ask)
    assert drawn.status_code == 200 and len(drawn.json()["points"]) == typedshape.CIRCLE_SIDES
    assert Measurement.objects.filter(sheet=sheet).count() == before
    # a copy as another kind is drawn from points, so it is not a written dimension
    ring = _post(client, url, {"copy_as": data["item_id"], "kind": "perimeter"}).json()
    assert ring["quantity"]["value"] == "60.0000"
    assert _line(sheet, ring["item_id"]).method == "Scaled"


def test_t7_wrong_values_are_refused(team: Team) -> None:
    sheet, client, url = _viewer(team)
    one = [{"length": "20", "angle": "0"}]
    no_angle = [{"length": "5", "angle": "x"}]
    for tool, geometry, says in (
        ("Area", _typed("rectangle", width="20", height=""), "enter the height in feet"),
        ("Area", _typed("rectangle", width="-20", height="10"), "the width is above 0"),
        ("Area", _typed("rectangle", width="NaN", height="10"), "enter the width"),
        ("Area", _typed("circle", radius="0"), "the radius is above 0"),
        ("Area", _typed("sides", sides=one), "at least two sides"),
        ("Length", _typed("sides", sides=[]), "add at least one side"),
        ("Length", _typed("sides", sides=no_angle), "side 1: enter its angle"),
        ("Area", _typed("star", points="5"), "a rectangle, a circle or sides"),
        ("Area", {"typed": {"shape": "circle", "radius": "5"}}, "the start"),
        ("Area", {"typed": {**_typed("circle", radius="5")["typed"], "turn": 45}}, "0, 90, 180"),
        ("Count", _typed("circle", radius="5"), "a count"),
    ):  # fmt: skip
        bad = _save(client, url, tool, geometry)
        assert bad.status_code == 400 and says in bad.json()["error"], bad.content
        ask = {"draw_typed": True, "tool": tool, "geometry": geometry}
        drawn = _post(client, url, ask)
        # one side of an area can be drawn, so that the next can be added; it cannot be saved
        assert drawn.status_code == (200 if "two sides" in says else 400), drawn.content
    assert not Measurement.objects.filter(sheet=sheet).exists()


def test_t7_sine_and_cosine() -> None:
    for angle, s, c in (("30", "0.5", "0.866025"), ("-90", "-1", "0"), ("360", "0", "1"),
                        ("206.565", "-0.447213", "-0.894427")):  # fmt: skip
        found = typedshape.sine_cosine(D(angle))
        assert abs(found[0] - D(s)) < D("0.00001") and abs(found[1] - D(c)) < D("0.00001")
