"""B166 and B167: markups, drops and risers, wall area, slope, detail scales and measuring a
line again. Every quantity is worked out by the server in Decimal. SAMPLE data only."""

import json
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import P0, _check
from test_b34_takeoff import team as team
from test_b35a_measure import _pts, _q, _save, _sheet
from test_b35b_viewer import _config, _package, _url

from app.takeoff import markups, measure
from app.takeoff.contracts import Point
from app.takeoff.detail import current_lines
from app.takeoff.measuredline import save_measured_line
from app.takeoff.measuring import MeasurementRefused
from app.takeoff.models import DetailLine, Measurement, SheetMarkup, SupersededLine
from app.takeoff.register import detail_checks, latest_check, lock_reason, record_scale_check

pytestmark = pytest.mark.django_db
RUN = _pts((0, 0), (180, 0))  # 180 pt = 10 ft at 1/4" = 1'-0"
BOX = _pts((0, 0), (180, 0), (180, 90), (0, 90))  # 10 ft x 5 ft


def _post(client: Any, url: str, body: Mapping[str, object]) -> Any:
    return client.post(url, json.dumps(body), content_type="application/json")


def test_b166_drops_and_risers_are_added_to_the_plan_length(team: Team) -> None:
    sheet = _sheet(team)
    row = _save(sheet, team, "Length", {"points": RUN, "vertical": {"count": "4", "each": "9.5"}})
    assert (_q(row).value, _q(row, "gross").value, row.unit) == (Decimal(48), Decimal(10), "LF")
    assert row.geometry["vertical"] == {"count": "4", "each": "9.5"}
    for bad, says in (({"count": "2.5", "each": "9"}, "whole number"),
                      ({"count": "2", "each": "-1"}, "height"), ("4 x 9", "drops")):  # fmt: skip
        with pytest.raises(MeasurementRefused, match=says):
            _save(sheet, team, "Length", {"points": RUN, "vertical": bad})
    assert Measurement.objects.filter(sheet=sheet).count() == 1


def test_b167_slope_multiplies_the_plan_quantity(team: Team) -> None:
    sheet = _sheet(team)
    six_in_twelve = {"rise": "6", "run": "12"}
    pipe = _save(sheet, team, "Length", {"points": RUN, "slope": six_in_twelve})
    roof = _save(sheet, team, "Area", {"outline": BOX, "slope": six_in_twelve})
    assert _q(pipe).value == Decimal("11.1803") and _q(pipe, "gross").value == Decimal(10)
    assert _q(roof).value == Decimal("55.9017") and _q(roof, "gross").value == Decimal(50)
    flat = _save(sheet, team, "Length", {"points": RUN, "slope": {"rise": "0", "run": "12"}})
    assert _q(flat).value == Decimal(10)
    # the slope comes first; drops and risers are vertical and are not sloped
    both = _save(sheet, team, "Length", {"points": RUN, "slope": six_in_twelve,
                                         "vertical": {"count": "2", "each": "3"}})  # fmt: skip
    assert _q(both).value == Decimal("17.1803")
    refusals: tuple[tuple[object, str], ...] = (
        ({"rise": "6", "run": "0"}, "run"), ({"rise": "-1", "run": "12"}, "rise"),
        ({"rise": "steep", "run": "12"}, "rise"), ("6/12", "rise and a run"),
    )  # fmt: skip
    for bad, says in refusals:
        with pytest.raises(MeasurementRefused, match=says):
            _save(sheet, team, "Length", {"points": RUN, "slope": bad})


def test_b167_wall_area_is_the_run_times_a_height(team: Team) -> None:
    sheet = _sheet(team)
    wall = _save(sheet, team, "Area", {"points": RUN, "wall": {"height": "8"}})
    assert (wall.tool, wall.unit, _q(wall).value) == ("Area", "SF", Decimal(80))
    assert wall.geometry["wall"] == {"height": "8"} and "outline" not in wall.geometry
    assert _q(wall, "deducted").value == Decimal(0)
    for bad, says in (({"height": ""}, "height"), ({"height": "0"}, "height"), ("8", "height")):
        with pytest.raises(MeasurementRefused, match=says):
            _save(sheet, team, "Area", {"points": RUN, "wall": bad})
    unchecked = _sheet(team, check=False)
    with pytest.raises(MeasurementRefused, match="no scale check yet"):
        _save(unchecked, team, "Area", {"points": RUN, "wall": {"height": "8"}})
    m, line = save_measured_line(
        sheet, tool="Area", geometry={"points": RUN, "wall": {"height": "9.5"}}, package="MECH",
        description="SAMPLE duct wrap", by=team.manager, confidence="Medium",
    )  # fmt: skip
    assert "run x height 9.5" in line.formula and _q(m).value == Decimal(95)


def test_b167_a_detail_scale_never_changes_the_sheet_lock(team: Team) -> None:
    sheet = _sheet(team)  # 1/4" = 1'-0" passes for the whole sheet
    whole = latest_check(sheet)
    assert whole is not None
    half = _check(P0, Point(P0.x + 180, P0.y), '1/2" = 1\'-0"', "5'-0\"")  # 36 pt a foot
    wrong = _check(P0, Point(P0.x + 180, P0.y), '1/2" = 1\'-0"', "9'-0\"")
    record_scale_check(sheet, wrong, team.manager, view="SAMPLE Detail 3")
    assert (
        lock_reason(sheet) == "" and latest_check(sheet) == whole
    )  # a failed detail locks nothing
    with pytest.raises(MeasurementRefused, match="SAMPLE Detail 3.*failed"):
        _save(sheet, team, "Length", {"points": RUN, "scale_view": "SAMPLE Detail 3"})
    passed = record_scale_check(sheet, half, team.manager, view="SAMPLE Detail 3")
    assert passed.result == "Pass" and detail_checks(sheet) == [passed]  # the newest of a view
    assert latest_check(sheet) == whole
    on_sheet = _save(sheet, team, "Length", {"points": RUN})
    in_detail = _save(sheet, team, "Length", {"points": RUN, "scale_view": "SAMPLE Detail 3"})
    assert (_q(on_sheet).value, on_sheet.scale_check) == (Decimal(10), whole)
    assert (_q(in_detail).value, in_detail.scale_check) == (Decimal(5), passed)
    assert in_detail.geometry["scale_view"] == "SAMPLE Detail 3"
    with pytest.raises(MeasurementRefused, match="no scale check for the detail"):
        _save(sheet, team, "Area", {"outline": BOX, "scale_view": "SAMPLE Detail 9"})
    count = _save(sheet, team, "Count", {"marks": _pts((5, 5)), "scale_view": "SAMPLE Detail 9"})
    assert count.scale_check is None  # a count has no scale
    # a detail check alone never opens a sheet whose own scale was not checked
    bare = _sheet(team, check=False)
    record_scale_check(bare, half, team.manager, view="SAMPLE Detail 3")
    assert lock_reason(bare) == "no scale check yet"
    with pytest.raises(MeasurementRefused, match="no scale check yet"):
        _save(bare, team, "Length", {"points": RUN, "scale_view": "SAMPLE Detail 3"})


def test_b167_measure_again_supersedes_and_never_changes(team: Team) -> None:
    sheet = _sheet(team)
    _package(team, sheet, "MECH", "SAMPLE mechanical")
    client = _client(team.estimator, team.estimator_secret)
    config = _config(client.get(_url(sheet)).content.decode())
    body = {"tool": "Length", "geometry": {"points": RUN}, "package": "MECH",
            "description": "SAMPLE pipe", "confidence": "Medium"}  # fmt: skip
    first = _post(client, config["measurements_url"], body).json()
    old = Measurement.objects.get(bid=sheet.bid, item_id=first["item_id"])
    longer = {**body, "geometry": {"points": _pts((0, 0), (270, 0))}}
    wrong_id = {**longer, "replaces": "MECH-9999"}
    wrong_word = {**longer, "confidence": "Sure", "replaces": first["item_id"]}
    for bad, says in ((wrong_id, "not a current line"), (wrong_word, "confidence")):
        answer = _post(client, config["measurements_url"], bad)
        assert answer.status_code == 400 and says in answer.json()["error"], answer.content
    assert Measurement.objects.filter(sheet=sheet).count() == 1  # nothing kept when refused
    assert not SupersededLine.objects.filter(line__bid=sheet.bid).exists()
    again = _post(client, config["measurements_url"], {**longer, "replaces": first["item_id"]})
    assert again.status_code == 201, again.content
    new_id = again.json()["item_id"]
    assert new_id != first["item_id"]  # Item IDs are permanent: a new line, a new ID
    old.refresh_from_db()
    assert _q(old).value == Decimal(10) and old.geometry["points"] == [["0", "0"], ["180", "0"]]
    old_line = DetailLine.objects.get(bid=sheet.bid, item_id=first["item_id"])
    assert SupersededLine.objects.get(line=old_line).reason == f"Measured again as {new_id}"
    assert [ln.item_id for ln in current_lines(sheet.bid).filter(sheet=sheet)] == [new_id]
    html = client.get(_url(sheet)).content.decode()
    shown = [m["item_id"] for m in _config(html)["measurements"]]
    assert shown == [new_id]  # the superseded shape is no longer drawn
    assert f'class="redo" data-item="{new_id}"' in html
    twice = _post(client, config["measurements_url"], {**longer, "replaces": first["item_id"]})
    assert twice.status_code == 400 and "not a current line" in twice.json()["error"]


def test_b166_markups_are_kept_apart_from_quantities(team: Team) -> None:
    sheet = _sheet(team)
    two = {"points": _pts((10, 10), (190, 10))}
    note = markups.add(sheet, kind="Note", geometry={"points": _pts((5, 5))},
                       text=" SAMPLE verify valve size ", by=team.manager)  # fmt: skip
    assert note.text == "SAMPLE verify valve size"
    for kind in ("Arrow", "Cloud", "Highlight", "Dimension"):
        markups.add(sheet, kind=kind, geometry=two, text="", by=team.manager)
    dim = markups.add(sheet, kind="Dimension", geometry={**two, "scale_view": "SAMPLE Detail 3"},
                      text="", by=team.manager)  # fmt: skip
    assert dim.geometry["scale_view"] == "SAMPLE Detail 3"
    assert len(markups.shown(sheet)) == 6
    assert not Measurement.objects.filter(sheet=sheet).exists()
    assert not DetailLine.objects.filter(bid=sheet.bid).exists()
    for kind, geometry, text, says in (
        ("Stamp", two, "", "not a markup"),
        ("Note", {"points": _pts((5, 5))}, "  ", "type the note"),
        ("Arrow", {"points": _pts((5, 5))}, "", "arrow"),
        ("Cloud", {"points": _pts((5, 5), (5, 5))}, "", "the same"),
        ("Highlight", "box", "", "geometry"),
        ("Note", {"points": _pts((5, 5))}, "x" * 501, "500"),
    ):
        with pytest.raises(markups.MarkupRefused, match=says):
            markups.add(sheet, kind=kind, geometry=geometry, text=text, by=team.manager)
    gone = markups.remove(sheet, note.pk, team.manager)
    assert gone.removed_by == team.manager and SheetMarkup.objects.filter(pk=note.pk).exists()
    assert len(markups.shown(sheet)) == 5  # taken off the sheet, kept in the record
    with pytest.raises(markups.MarkupRefused):
        markups.remove(sheet, note.pk, team.manager)


def test_b166_markup_endpoint_is_for_the_bid_team(team: Team) -> None:
    sheet = _sheet(team)
    url = reverse("takeoff_sheet_markups", args=[sheet.bid.bid_id, sheet.pk])
    client = _client(team.estimator, team.estimator_secret)
    made = _post(client, url, {"kind": "Cloud", "geometry": {"points": _pts((1, 1), (50, 40))},
                               "text": "SAMPLE changed in addendum 1"})  # fmt: skip
    assert made.status_code == 201 and made.json()["kind"] == "Cloud"
    assert _post(client, url, {"kind": "Note", "geometry": {"points": [[1, 1]]}}).status_code == 400
    assert client.get(url).status_code == 405
    outsider = _client(team.outsider, team.outsider_secret)
    refused = _post(outsider, url, {"kind": "Cloud", "geometry": {"points": [[1, 1], [9, 9]]}})
    assert refused.status_code in (403, 404)
    assert _post(outsider, url, {"remove": made.json()["id"]}).status_code in (403, 404)
    assert len(markups.shown(sheet)) == 1
    html = client.get(_url(sheet)).content.decode()
    assert _config(html)["markups"][0]["text"] == "SAMPLE changed in addendum 1"
    assert _post(client, url, {"remove": made.json()["id"]}).status_code == 200
    assert markups.shown(sheet) == []


def test_b167_page_offers_every_tool_and_only_its_own_options(team: Team) -> None:
    sheet = _sheet(team)
    half = _check(P0, Point(P0.x + 180, P0.y), '1/2" = 1\'-0"', "5'-0\"")
    record_scale_check(sheet, half, team.manager, view="SAMPLE Detail 3")
    html = _page_html(team, sheet)
    for tool in ("Count", "Length", "Area", "Volume", "Wall", "Note", "Arrow", "Cloud",
                 "Highlight", "Dimension", "Ruler", "Move"):  # fmt: skip
        assert f'data-tool="{tool}"' in html, tool
    for control in ("undo", "clear", "finish", "close-loop", "curve", "rect", "deduct", "bends",
                    "zoom-in", "zoom-out", "zoom-fit", "rotate", "snap", "show-taken",
                    "show-markups", "print", "full-view", "details-toggle", "lists-link",
                    "wall-height", "slope-rise", "slope-run",
                    "vertical-count", "scale-view", "scale-used", "markup-text"):  # fmt: skip
        assert f'id="{control}"' in html, control
    assert '<option value="SAMPLE Detail 3">' in html
    assert 'id="overlay-earlier"' not in html  # this sheet replaced no earlier revision
    config = _config(html)
    assert config["earlier"] is None
    assert [(v["name"], v["unit"]) for v in config["views"]] == [("SAMPLE Detail 3", "LF")]
    assert Decimal(config["views"][0]["per_point"]) * 36 == 1  # 36 pt a foot at 1/2 in


def _page_html(team: Team, sheet: Any) -> str:
    client = _client(team.estimator, team.estimator_secret)
    return str(client.get(_url(sheet)).content.decode())


def test_b167_geometry_helpers_refuse_what_they_cannot_read() -> None:
    p = [Point(Decimal(0), Decimal(0)), Point(Decimal(180), Decimal(0))]
    with pytest.raises(measure.GeometryRefused):
        measure.wall(p, "tall", '1/4" = 1\'-0"', False)
    found, height = measure.wall(p, " 2.5 ", "1:50", True)  # metric: 180 pt = 3.175 m
    assert (found.unit, height, found.quantity.value) == ("M2", "2.5", Decimal("7.9375"))
