"""T4 (design 8.9.2; AT-T32, AT-T33): slope in degrees and percent, split a run, and also
save on Area. SAMPLE data only."""

from decimal import Decimal
from typing import Any

import pytest
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts, _q, _save, _sheet
from test_b35b_viewer import _config, _package, _url
from test_b167_takeoff_tools import _post

from app.takeoff import linetools
from app.takeoff.detail import current_lines
from app.takeoff.measuring import MeasurementRefused
from app.takeoff.models import DetailLine, Measurement, SupersededLine

pytestmark = pytest.mark.django_db
RUN = _pts((0, 0), (180, 0))  # 10 ft at 1/4" = 1'-0" (18 pt to the foot)
THREE = _pts((0, 0), (360, 0), (360, 180), (720, 180))  # 20 + 10 + 20 ft
ROOM = _pts((0, 0), (720, 0), (720, 486), (0, 486))  # 40 ft x 27 ft


def _two(row: Measurement) -> Decimal:
    value = _q(row).value
    assert value is not None
    return value.quantize(Decimal("0.01"))


def _viewer(team: Team) -> tuple[Any, Any, str]:
    sheet = _sheet(team)
    _package(team, sheet, "MECH", "SAMPLE mechanical")
    client = _client(team.estimator, team.estimator_secret)
    return sheet, client, _config(client.get(_url(sheet)).content.decode())["measurements_url"]


def _line(sheet: Any, item_id: str) -> DetailLine:
    return DetailLine.objects.get(bid=sheet.bid, item_id=item_id)


def test_at_t32_slope_entered_three_ways_gives_one_length(team: Team) -> None:
    sheet = _sheet(team)
    ways = ({"rise": "6", "run": "12"}, {"degrees": "26.565"}, {"percent": "50"})
    rows = [_save(sheet, team, "Length", {"points": RUN, "slope": w}) for w in ways]
    assert {_two(r) for r in rows} == {Decimal("11.18")}
    assert [r.geometry["slope"] for r in rows] == list(ways)  # kept as entered
    assert all(_q(r, "gross").value == Decimal(10) for r in rows)
    for bad, says in (({"degrees": "90"}, "below 90"), ({"degrees": "-5"}, "degrees"),
                      ({"percent": "0"}, "percent"),
                      ({"percent": "steep"}, "percent")):  # fmt: skip
        with pytest.raises(MeasurementRefused, match=says):
            _save(sheet, team, "Length", {"points": RUN, "slope": bad})


def test_at_t32_split_makes_two_new_lines_and_never_changes_the_old(team: Team) -> None:
    sheet, client, url = _viewer(team)
    body = {"tool": "Length", "geometry": {"points": THREE, "slope": {"percent": "0.001"}},
            "package": "MECH", "description": "SAMPLE pipe", "confidence": "Medium",
            "fields": {"size": '1-1/2"'}}  # fmt: skip
    first = _post(client, url, body).json()
    old = Measurement.objects.get(bid=sheet.bid, item_id=first["item_id"])
    assert linetools.segments(old) == [Decimal("20.00"), Decimal("10.00"), Decimal("20.00")]
    html = client.get(_url(sheet)).content.decode()
    assert "after segment 1 (20.00 LF)" in html and "after segment 2 (30.00 LF)" in html
    for at in ("0", "3", "x", None):
        refused = _post(client, url, {"split": first["item_id"], "at": at})
        assert refused.status_code == 400 and "between the ends" in refused.json()["error"]
    assert _post(client, url, {"split": "MECH-9999", "at": "1"}).status_code == 404
    done = _post(client, url, {"split": first["item_id"], "at": "1"})
    assert done.status_code == 201, done.content
    a, b = (m["item_id"] for m in done.json()["split"])
    assert len({a, b, first["item_id"]}) == 3  # new Item IDs; none reused
    got = [Measurement.objects.get(bid=sheet.bid, item_id=i) for i in (a, b)]
    assert [_two(m) for m in got] == [Decimal("20.00"), Decimal("30.00")]
    assert [len(m.geometry["points"]) for m in got] == [2, 3]
    assert all(m.geometry["slope"] == {"percent": "0.001"} for m in got)  # slope carries over
    assert [_line(sheet, i).size for i in (a, b)] == ['1-1/2"', '1-1/2"']
    old.refresh_from_db()
    assert len(old.geometry["points"]) == 4 and _q(old).value is not None  # never changed
    assert SupersededLine.objects.get(line=_line(sheet, first["item_id"])).reason == (
        f"Split into {a} and {b}"
    )
    assert {ln.item_id for ln in current_lines(sheet.bid).filter(sheet=sheet)} == {a, b}
    again = _post(client, url, {"split": first["item_id"], "at": "1"})
    assert again.status_code == 404  # a superseded line is no longer a line on the sheet


def test_t4_only_a_measured_length_splits_and_vertical_runs_do_not_carry(team: Team) -> None:
    sheet, client, url = _viewer(team)
    common = {"package": "MECH", "description": "SAMPLE", "confidence": "Medium"}
    count = _post(client, url, {"tool": "Count", "geometry": {"marks": RUN}, **common}).json()
    refused = _post(client, url, {"split": count["item_id"], "at": "1"})
    assert refused.status_code == 400 and "only a measured Length" in refused.json()["error"]
    run = _post(client, url, {"tool": "Length", **common, "geometry": {
        "points": THREE, "vertical": {"count": "2", "each": "3"}}}).json()  # fmt: skip
    parts = _post(client, url, {"split": run["item_id"], "at": "2"}).json()["split"]
    assert [p["quantity"]["value"] for p in parts] == ["30.0000", "20.0000"]  # no drops added
    assert all("vertical" not in p["geometry"] for p in parts)


def test_at_t33_also_save_makes_parented_lines_and_blank_is_unknown(team: Team) -> None:
    sheet, client, url = _viewer(team)
    body = {"tool": "Area", "geometry": {"outline": ROOM}, "package": "MECH",
            "description": "SAMPLE room", "confidence": "Medium",
            "also": {"perimeter": True, "wall": {"height": "9"},
                     "volume": {"depth": ""}}}  # fmt: skip
    saved = _post(client, url, body)
    assert saved.status_code == 201, saved.content
    data = saved.json()
    area_id, also = data["item_id"], data["also"]
    assert (data["quantity"]["value"], data["unit"]) == ("1080.0000", "SF")
    assert [(m["tool"], m["unit"], m["quantity"]["value"]) for m in also] == [
        ("Length", "LF", "134.0000"), ("Area", "SF", "1206.0000"), ("Volume", "CY", None),
    ]  # fmt: skip
    assert also[2]["quantity"]["marker"] == "Unknown"  # a blank depth is never zero
    ids = [m["item_id"] for m in also]
    assert len({area_id, *ids}) == 4
    assert {_line(sheet, i).parent_item_id for i in ids} == {area_id}
    assert [_line(sheet, i).description for i in ids] == [
        "SAMPLE room – perimeter", "SAMPLE room – wall area", "SAMPLE room – volume",
    ]  # fmt: skip
    blank = _post(client, url, {**body, "also": {"wall": {"height": ""}}}).json()
    wall = Measurement.objects.get(bid=sheet.bid, item_id=blank["also"][0]["item_id"])
    assert _q(wall).value is None and _q(wall).marker.value == "Unknown"
    assert "run x height Unknown" in _line(sheet, wall.item_id).formula


def test_t4_also_save_keeps_nothing_when_a_part_is_refused(team: Team) -> None:
    sheet, client, url = _viewer(team)
    body = {"tool": "Area", "geometry": {"outline": ROOM}, "package": "MECH",
            "description": "SAMPLE room", "confidence": "Medium"}  # fmt: skip
    for also, says in (({"wall": {"height": "tall"}}, "wall height"),
                       ({"volume": {"depth": "-1"}}, "depth"),
                       ({"paint": True}, "only")):  # fmt: skip
        refused = _post(client, url, {**body, "also": also})
        assert refused.status_code == 400 and says in refused.json()["error"], refused.content
    assert not Measurement.objects.filter(sheet=sheet).exists()  # the area is not kept either
    run = _post(client, url, {**body, "tool": "Length", "geometry": {"points": RUN},
                              "also": {"perimeter": True}})  # fmt: skip
    assert run.status_code == 400 and "only an Area" in run.json()["error"]
    # the stand-alone Wall area tool still needs its height
    with pytest.raises(MeasurementRefused, match="wall height"):
        _save(sheet, team, "Area", {"points": RUN, "wall": {"height": ""}})


def test_t4_page_offers_the_new_choices(team: Team) -> None:
    sheet, client, _url_ = _viewer(team)
    html = client.get(_url(sheet)).content.decode()
    for part in ('id="slope-kind"', 'id="also-perimeter"', 'id="also-height"', 'id="also-depth"',
                 'id="show-segments"', 'data-for="Area"'):  # fmt: skip
        assert part in html, part
