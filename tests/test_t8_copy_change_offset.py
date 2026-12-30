"""T8 (design 8.9.2 Copy as, Change to, Offset; AT-T37). SAMPLE data only."""

from decimal import Decimal
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts, _q
from test_b35b_viewer import _package, _url
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import _line, _viewer

from app.takeoff import offset
from app.takeoff.contracts import Point
from app.takeoff.detail import current_lines
from app.takeoff.measure import GeometryRefused
from app.takeoff.models import Measurement, SupersededLine

pytestmark = pytest.mark.django_db
D = Decimal
ROOM = _pts((180, 180), (900, 180), (900, 612), (180, 612))  # 40 x 24 ft at 1/4 in. (18 pt)
BODY: dict[str, Any] = {"package": "MECH", "description": "SAMPLE room", "confidence": "Medium"}
AREA = {**BODY, "tool": "Area", "geometry": {"outline": ROOM}}


def _ring(*pairs: tuple[object, object]) -> list[Point]:
    return [Point(D(str(x)), D(str(y))) for x, y in pairs]


def _size(ring: list[Point]) -> Decimal:
    pairs = zip(ring, [*ring[1:], ring[0]], strict=True)
    return abs(sum((a.x * b.y - b.x * a.y for a, b in pairs), D(0))) / 2


def test_at_t37_copy_as_leaves_the_source_and_change_to_supersedes_it(team: Team) -> None:
    sheet, client, url = _viewer(team)
    room = _post(client, url, AREA).json()
    assert D(room["quantity"]["value"]) == 960
    copy = _post(client, url, {"copy_as": room["item_id"], "kind": "perimeter"})
    assert copy.status_code == 201, copy.content
    ring = copy.json()
    assert (D(ring["quantity"]["value"]), ring["unit"]) == (D(128), "LF")
    assert ring["description"] == "SAMPLE room – perimeter" and ring["item_id"] != room["item_id"]
    ids = {ln.item_id for ln in current_lines(sheet.bid)}
    assert ids == {room["item_id"], ring["item_id"]}  # the source stays
    changed = _post(client, url, {"change_to": room["item_id"], "kind": "wall", "height": "9"})
    wall = changed.json()
    assert (D(wall["quantity"]["value"]), wall["unit"]) == (D(1152), "SF")
    assert wall["description"] == "SAMPLE room"
    ids = {ln.item_id for ln in current_lines(sheet.bid)}
    assert ids == {ring["item_id"], wall["item_id"]}
    gone = SupersededLine.objects.get(line=_line(sheet, room["item_id"]))
    assert gone.reason == f"Changed to {wall['item_id']}"
    old = Measurement.objects.get(bid=sheet.bid, item_id=room["item_id"])
    assert _q(old).value == 960  # never changed
    again = _post(client, url, {"copy_as": room["item_id"], "kind": "perimeter"})
    assert again.status_code == 404  # a superseded line is no longer a line on the sheet


def test_t8_blank_height_or_depth_is_unknown_and_a_volume_keeps_openings(team: Team) -> None:
    _sheet, client, url = _viewer(team)
    hole = _pts((200, 200), (380, 200), (380, 380), (200, 380))  # 10 x 10 ft
    geometry = {"outline": ROOM, "deductions": [hole], "slope": {"percent": "10"}}
    room = _post(client, url, {**AREA, "geometry": geometry}).json()["item_id"]
    for kind in ("wall", "volume"):
        made = _post(client, url, {"copy_as": room, "kind": kind}).json()
        assert made["quantity"] == {"value": None, "marker": "Unknown"}
    slab = _post(client, url, {"copy_as": room, "kind": "volume", "depth": "0.5"}).json()
    assert D(slab["quantity"]["value"]) == D("15.9259")  # (960 - 100) x 0.5 / 27
    ring = _post(client, url, {"copy_as": room, "kind": "perimeter"}).json()
    assert D(ring["quantity"]["value"]) == 128 and "slope" not in ring["geometry"]


def test_t8_a_closed_length_becomes_an_area_and_wrong_kinds_are_refused(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _package(team, sheet, "PIPE", "SAMPLE piping")
    loop = _post(client, url, {**BODY, "tool": "Length", "geometry": {"points": [*ROOM, ROOM[0]]}})
    item = loop.json()["item_id"]
    area = _post(client, url, {"copy_as": item, "kind": "area"}).json()
    assert (D(area["quantity"]["value"]), area["unit"]) == (D(960), "SF")
    run = _post(client, url, {**BODY, "tool": "Length", "geometry": {"points": ROOM}}).json()
    count = _post(client, url, {**BODY, "tool": "Count", "geometry": {"marks": ROOM}}).json()
    before = Measurement.objects.count()
    for body, says in (
        ({"copy_as": run["item_id"], "kind": "area"}, "can be copied as: its own kind"),
        ({"copy_as": count["item_id"], "kind": "perimeter"}, "its own kind"),
        ({"copy_as": item, "kind": "volume"}, "its own kind, area"),
        ({"copy_as": count["item_id"], "kind": "same"}, "count the same thing twice"),
        ({"offset": count["item_id"], "distance": "1", "side": "left"}, "only a Length"),
        ({"copy_as": area["item_id"], "kind": "wall", "height": "tall"}, "wall height"),
    ):  # fmt: skip
        refused = _post(client, url, body)
        assert refused.status_code == 400 and says in refused.json()["error"], refused.content
    assert Measurement.objects.count() == before
    other = {"copy_as": count["item_id"], "kind": "same", "package": "PIPE"}
    made = _post(client, url, other).json()
    assert made["package"] == "PIPE" and made["quantity"]["value"] == "4.0000"
    assert made["layer"] == "PIPE"  # the new package's own layer


def test_at_t37_offset_outward_and_a_collapsing_inward_offset(team: Team) -> None:
    sheet, client, url = _viewer(team)
    room = _post(client, url, AREA).json()["item_id"]
    out = _post(client, url, {"offset": room, "distance": "1", "side": "outward"}).json()
    assert D(out["quantity"]["value"]) == 1092  # 42 x 26
    assert out["description"] == "SAMPLE room – offset 1 outward"
    inner = _post(client, url, {"offset": room, "distance": "2", "side": "inward"}).json()
    assert D(inner["quantity"]["value"]) == 720  # 36 x 20
    before = Measurement.objects.count()
    for distance, side, says in (
        ("12", "inward", "a side of it would disappear"), ("15", "inward", "would disappear"),
        ("0", "outward", "above 0"), ("-1", "outward", "above 0"), ("", "outward", "a number"),
        ("NaN", "outward", "above 0"), ("1", "left", "outward or inward"),
    ):  # fmt: skip
        bad = _post(client, url, {"offset": room, "distance": distance, "side": side})
        assert bad.status_code == 400 and says in bad.json()["error"], bad.content
    assert Measurement.objects.count() == before
    assert room in {ln.item_id for ln in current_lines(sheet.bid)}  # the source stays
    hole = _pts((200, 200), (380, 200), (380, 380), (200, 380))
    cut = _post(client, url, {**AREA, "geometry": {"outline": ROOM, "deductions": [hole]}}).json()
    kept = _post(client, url, {"offset": cut["item_id"], "distance": "1", "side": "outward"}).json()
    assert D(kept["quantity"]["value"]) == 992  # 1,092 less the 100 SF opening
    lost = _post(client, url, {"offset": cut["item_id"], "distance": "2", "side": "inward"})
    assert "an opening would lie outside" in lost.json()["error"]


def test_t8_an_open_run_moves_left_or_right_of_the_way_it_was_drawn(team: Team) -> None:
    _sheet, client, url = _viewer(team)
    corner = _pts((180, 180), (540, 180), (540, 360))  # 20 ft, then a left turn, 10 ft
    geometry = {"points": corner, "vertical": {"count": "2", "each": "3"}}
    run = _post(client, url, {**BODY, "tool": "Length", "geometry": geometry}).json()["item_id"]
    for side, want in (("left", 28), ("right", 32)):
        made = _post(client, url, {"offset": run, "distance": "1", "side": side}).json()
        assert D(made["quantity"]["value"]) == want, side
        assert "vertical" not in made["geometry"]


def test_t8_offset_corners() -> None:
    square = _ring((0, 0), (100, 0), (100, 100), (0, 100))
    for ring in (square, square[::-1]):  # whichever way it was drawn
        assert _size(offset.parallel(ring, D(10), closed=True, side="outward")) == 14400
        assert _size(offset.parallel(ring, D(10), closed=True, side="inward")) == 6400
    # an L: 100 x 100 less a 60 x 60 corner; its inner corner is mitred too
    ell = _ring((0, 0), (100, 0), (100, 40), (40, 40), (40, 100), (0, 100))
    assert _size(offset.parallel(ell, D(5), closed=True, side="outward")) == 110 * 110 - 60 * 60
    assert _size(offset.parallel(ell, D(5), closed=True, side="inward")) == 90 * 90 - 60 * 60
    # a needle's point is bevelled beyond the limit: no spike far from the shape
    needle = _ring((0, 0), (400, 10), (0, 20))
    grown = offset.parallel(needle, D(10), closed=True, side="outward")
    assert len(grown) == 4 and max(p.x for p in grown) < 401
    # a U whose arms would meet, and an hourglass neck pinched shut, are refused
    u = _ring((0, 0), (100, 0), (100, 100), (60, 100), (60, 20), (40, 20), (40, 100), (0, 100))
    with pytest.raises(GeometryRefused, match="would"):
        offset.parallel(u, D(12), closed=True, side="outward")
    neck = _ring((0, 0), (100, 0), (100, 80), (55, 100), (100, 120), (100, 200), (0, 200),
                 (0, 120), (45, 100), (0, 80))  # fmt: skip
    with pytest.raises(GeometryRefused, match="cross itself"):
        offset.parallel(neck, D(8), closed=True, side="inward")
    with pytest.raises(GeometryRefused, match="no area"):
        offset.parallel(_ring((0, 0), (5, 5), (9, 9)), D(1), closed=True, side="outward")


def test_t8_the_page_offers_it_on_each_line(team: Team) -> None:
    sheet, client, url = _viewer(team)
    item = _post(client, url, AREA).json()["item_id"]
    html = client.get(_url(sheet)).content.decode()
    for part in (f'class="reuse" data-item="{item}"', '<dialog id="reuse"', 'id="reuse-side"'):
        assert part in html, part
