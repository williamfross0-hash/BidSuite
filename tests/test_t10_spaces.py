"""T10 (design 8.9.3 Spaces; AT-T39). SAMPLE data only."""

from decimal import Decimal
from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts
from test_b35b_viewer import _config, _url
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import _line, _viewer

from app.core.models import ChangeLog
from app.rules.tracked import Tracked
from app.takeoff.detail import current_lines
from app.takeoff.models import DetailLine, Measurement, Space, SupersededLine

pytestmark = pytest.mark.django_db
BODY: dict[str, Any] = {"package": "MECH", "description": "SAMPLE item", "confidence": "High"}


def _box(x: int, y: int, w: int, h: int) -> list[list[int]]:
    return _pts((x, y), (x + w, y), (x + w, y + h), (x, y + h))


def _spaces(sheet: Any) -> str:
    return reverse("takeoff_sheet_spaces", args=[sheet.bid_id, sheet.pk])


def _add(client: Any, sheet: Any, name: str, box: Any, parent: object = "") -> int:
    made = _post(client, _spaces(sheet), {"name": name, "outline": box, "parent": parent})
    assert made.status_code == 201, made.content
    return int(made.json()["space"])


def _floor(client: Any, sheet: Any) -> list[int]:
    """Level 2 with four rooms, 200 x 200 points each."""
    top = _add(client, sheet, "SAMPLE Level 2", _box(0, 0, 400, 400))
    rooms = [(0, 0), (200, 0), (0, 200), (200, 200)]
    return [top] + [
        _add(client, sheet, f"SAMPLE Room {n}", _box(x, y, 200, 200), top)
        for n, (x, y) in enumerate(rooms, start=1)
    ]


def _value(line: DetailLine, name: str) -> Decimal | None:
    found: Tracked = getattr(line, name)
    return found.value


def _count(client: Any, url: str, *marks: tuple[int, int], **more: Any) -> Any:
    geometry = {"marks": _pts(*marks), "mark": {"shape": "square", "colour": "green"}}
    made = _post(client, url, {**BODY, "tool": "Count", "geometry": geometry, **more})
    assert made.status_code == 201, made.content
    return made.json()


def test_at_t39_a_blank_location_takes_the_spaces_full_name(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _floor(client, sheet)
    room = _count(client, url, (50, 50))
    assert room["location"] == "SAMPLE Level 2 > SAMPLE Room 1"
    assert _line(sheet, room["item_id"]).location == room["location"]
    typed = _count(client, url, (50, 50), fields={"location": "SAMPLE typed"})
    assert typed["location"] == "SAMPLE typed"
    # most of the points: two of three in Room 1 but all three on the level
    run = {"points": _pts((50, 50), (100, 50), (300, 50))}
    made = _post(client, url, {**BODY, "tool": "Length", "geometry": run}).json()
    assert made["location"] == "SAMPLE Level 2"
    most = _count(client, url, (300, 300), (310, 300), (900, 900))
    assert most["location"] == "SAMPLE Level 2 > SAMPLE Room 4"
    assert _count(client, url, (900, 900))["location"] == ""
    # a perimeter also saved lies in the same room
    area = {"outline": _box(20, 20, 100, 100)}
    both = _post(client, url, {**BODY, "tool": "Area", "geometry": area,
                               "also": {"perimeter": True}}).json()  # fmt: skip
    extra = _line(sheet, both["also"][0]["item_id"])
    assert both["location"] == extra.location == "SAMPLE Level 2 > SAMPLE Room 1"


def test_a_tie_between_two_rooms_names_neither(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _add(client, sheet, "SAMPLE East", _box(0, 0, 200, 200))
    _add(client, sheet, "SAMPLE West", _box(200, 0, 200, 200))
    assert _count(client, url, (50, 50), (300, 50))["location"] == ""
    assert _count(client, url, (200, 50))["location"] == ""  # on the wall between them


def test_at_t39_split_by_space(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _floor(client, sheet)
    marks = [(50, 50), (60, 50), (250, 50), (260, 50), (50, 250), (60, 250), (250, 250), (260, 250)]
    count = _count(client, url, *marks, tag="D-1", layer="Air", fields={"waste": "5"})
    assert count["location"] == "SAMPLE Level 2"
    parts = _post(client, url, {"split_spaces": count["item_id"]})
    assert parts.status_code == 201, parts.content
    lines = [_line(sheet, m["item_id"]) for m in parts.json()["split"]]
    assert [(ln.location, _value(ln, "raw_quantity"), ln.unit) for ln in lines] == [
        (f"SAMPLE Level 2 > SAMPLE Room {n}", Decimal(2), "EA") for n in (1, 2, 3, 4)
    ]
    # rule 2: new Item IDs, and the old line is kept as superseded
    assert count["item_id"] not in {ln.item_id for ln in lines}
    old = _line(sheet, count["item_id"])
    assert SupersededLine.objects.get(line=old).reason.startswith("Split by space into")
    assert Measurement.objects.get(item_id=count["item_id"]).geometry["marks"] == [
        [str(x), str(y)] for x, y in marks
    ]
    first = lines[0]
    assert first.measurement is not None
    assert (first.measurement.tag, first.measurement.layer) == ("D-1", "Air")
    assert first.measurement.geometry["mark"] == {"shape": "square", "colour": "green"}
    assert _value(first, "waste") == Decimal("0.05")
    # once more: every mark is in one space
    again = _post(client, url, {"split_spaces": first.item_id})
    assert again.status_code == 400 and "are in SAMPLE Level 2" in again.json()["error"]


def test_marks_in_no_space_form_their_own_line(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _add(client, sheet, "SAMPLE Room", _box(0, 0, 200, 200))
    kept = {"location": "SAMPLE typed"}
    for fields, rest in (({}, ""), (kept, "SAMPLE typed")):
        count = _count(client, url, (50, 50), (900, 900), (910, 900), fields=fields)
        parts = _post(client, url, {"split_spaces": count["item_id"]}).json()["split"]
        lines = [_line(sheet, m["item_id"]) for m in parts]
        found = [(ln.location, _value(ln, "raw_quantity")) for ln in lines]
        assert found == [("SAMPLE Room", Decimal(1)), (rest, Decimal(2))]
    run = {"points": _pts((0, 0), (90, 0))}
    length = _post(client, url, {**BODY, "tool": "Length", "geometry": run}).json()
    refused = _post(client, url, {"split_spaces": length["item_id"]})
    assert refused.status_code == 400 and "only a Count" in refused.json()["error"]


def test_at_t39_fill_empty_locations_never_overwrites(team: Team) -> None:
    sheet, client, url = _viewer(team)
    blank = _count(client, url, (50, 50))
    typed = _count(client, url, (60, 50), fields={"location": "SAMPLE typed"})
    outside = _count(client, url, (900, 900))
    gone = _count(client, url, (70, 50))
    changed = _post(client, url, {"change_to": gone["item_id"], "kind": "same",
                                  "description": "SAMPLE other"}).json()  # fmt: skip
    _add(client, sheet, "SAMPLE Room", _box(0, 0, 200, 200))
    done = _post(client, _spaces(sheet), {"fill": True})
    assert done.status_code == 200
    assert set(done.json()["filled"]) == {blank["item_id"], changed["item_id"]}
    want = {blank["item_id"]: "SAMPLE Room", changed["item_id"]: "SAMPLE Room",
            typed["item_id"]: "SAMPLE typed", outside["item_id"]: ""}  # fmt: skip
    assert {ln.item_id: ln.location for ln in current_lines(sheet.bid)} == want
    assert _line(sheet, gone["item_id"]).location == ""  # superseded: left as it was
    assert ChangeLog.objects.filter(reason="Fill empty locations (8.9.3)").exists()
    assert _post(client, _spaces(sheet), {"fill": True}).json()["filled"] == []


def test_a_line_made_from_another_takes_its_own_space(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _add(client, sheet, "SAMPLE A", _box(0, 0, 200, 200))
    _add(client, sheet, "SAMPLE B", _box(210, 0, 400, 200))
    run = {"points": _pts((50, 50), (150, 50), (300, 50), (500, 50))}
    length = {**BODY, "tool": "Length", "geometry": run}
    ends = _pts((50, 50), (150, 50), (300, 50), (310, 50), (500, 50))
    auto = _post(client, url, {**length, "geometry": {"points": ends}}).json()
    assert auto["location"] == "SAMPLE B"
    parts = _post(client, url, {"split": auto["item_id"], "at": "1"}).json()["split"]
    assert [_line(sheet, m["item_id"]).location for m in parts] == ["SAMPLE A", "SAMPLE B"]
    typed = _post(client, url, {**length, "fields": {"location": "SAMPLE typed"}}).json()
    parts = _post(client, url, {"split": typed["item_id"], "at": "1"}).json()["split"]
    assert {_line(sheet, m["item_id"]).location for m in parts} == {"SAMPLE typed"}


def test_a_space_is_retired_never_deleted(team: Team) -> None:
    sheet, client, url = _viewer(team)
    ids = _floor(client, sheet)
    shown = _config(client.get(_url(sheet)).content.decode())["spaces"]
    assert [s["full_name"] for s in shown][:2] == [
        "SAMPLE Level 2", "SAMPLE Level 2 > SAMPLE Room 1"]  # fmt: skip
    line = _count(client, url, (50, 50))
    refused = _post(client, _spaces(sheet), {"retire": ids[0]})
    assert refused.status_code == 400 and "spaces inside it" in refused.json()["error"]
    assert _post(client, _spaces(sheet), {"retire": ids[1]}).status_code == 200
    assert _post(client, _spaces(sheet), {"retire": ids[1]}).status_code == 400
    row = Space.objects.get(pk=ids[1])
    assert row.retired_at is not None and row.retired_by == team.estimator
    assert _line(sheet, line["item_id"]).location == "SAMPLE Level 2 > SAMPLE Room 1"
    assert _count(client, url, (50, 50))["location"] == "SAMPLE Level 2"
    _add(client, sheet, "SAMPLE Room 1", _box(0, 0, 200, 200), ids[0])  # the name is free again


def test_what_is_refused(team: Team) -> None:
    sheet, client, _measure = _viewer(team)
    _add(client, sheet, "SAMPLE Room", _box(0, 0, 200, 200))
    good = _box(0, 0, 50, 50)
    bow = _pts((0, 0), (100, 100), (100, 0), (0, 100))
    for name, outline, parent, says in (
        (" ", good, "", "enter the space's name"),
        ("sample  room", good, "", "there is a space named"),
        ("SAMPLE A > B", good, "", 'has no ">"'),
        ("x" * 61, good, "", "60 characters"),
        ("SAMPLE x", good[:2], "", "at least 3 points"),
        ("SAMPLE x", bow, "", "crosses itself"),
        ("SAMPLE x", _pts((0, 0), (10, 0), (20, 0)), "", "crosses itself or has no size"),
        ("SAMPLE x", good, "999999", "no such space"),
        ("SAMPLE x", "nothing", "", "at least 3 points"),
    ):
        body = {"name": name, "outline": outline, "parent": parent}
        bad = _post(client, _spaces(sheet), body)
        assert bad.status_code == 400 and says in bad.json()["error"], bad.content
    assert Space.objects.count() == 1
    outsider = _client(team.admin, team.admin_secret)
    assert _post(outsider, _spaces(sheet), {"fill": True}).status_code == 403
