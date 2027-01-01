"""BS-118 (design 8.2, 8.9.0 rule 3): a line made from another keeps its Units per Purchase Unit
and its Parent Item ID. SAMPLE data only."""

from decimal import Decimal
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import _line, _viewer
from test_t10_spaces import _floor

from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
ROOM = _pts((180, 180), (900, 180), (900, 612), (180, 612))  # 40 x 24 ft
RUN = _pts((180, 180), (540, 180), (540, 360))
FIELDS = {"purchase_unit": "SAMPLE stick", "units_per_purchase": "21"}
BODY: dict[str, Any] = {"package": "MECH", "description": "SAMPLE line", "confidence": "Medium",
                        "fields": FIELDS}  # fmt: skip


def _per(sheet: Any, item: str) -> tuple[Decimal | None, Marker, str]:
    line = _line(sheet, item)
    per = getattr(line, "units_per_purchase")  # noqa: B009
    return per.value, per.marker, line.purchase_unit


KEPT = (Decimal(21), Marker.NONE, "SAMPLE stick")


def _ok(answer: Any) -> Any:
    assert answer.status_code == 201, answer.content
    return answer.json()


def test_a_copy_an_offset_and_both_halves_of_a_split_keep_the_units(team: Team) -> None:
    sheet, client, url = _viewer(team)
    run = {**BODY, "tool": "Length", "geometry": {"points": RUN}}
    first = _ok(_post(client, url, run))["item_id"]
    assert _per(sheet, first) == KEPT
    copy = _ok(_post(client, url, {"copy_as": first, "kind": "same", "description": "SAMPLE two"}))
    moved = _ok(_post(client, url, {"offset": first, "distance": "2", "side": "left"}))
    halves = _ok(_post(client, url, {"split": first, "at": "1"}))["split"]
    for made in (copy, moved, *halves):
        assert _per(sheet, made["item_id"]) == KEPT


def test_another_kind_of_line_asks_for_the_units_again(team: Team) -> None:
    """21 LF in a stick says nothing about square feet: Unknown, never a wrong number."""
    sheet, client, url = _viewer(team)
    room = _ok(_post(client, url, {**BODY, "tool": "Area", "geometry": {"outline": ROOM}}))
    ring = _ok(_post(client, url, {"copy_as": room["item_id"], "kind": "perimeter"}))
    value, marker, _ = _per(sheet, ring["item_id"])
    assert (value, marker) == (None, Marker.UNKNOWN)


def test_split_by_space_keeps_the_units(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _floor(client, sheet)
    marks = {"marks": _pts((50, 50), (250, 50))}
    count = _ok(_post(client, url, {**BODY, "tool": "Count", "geometry": marks}))["item_id"]
    made = _post(client, url, {"split_spaces": count})
    assert made.status_code == 201, made.content
    for part in made.json()["split"]:
        assert _per(sheet, part["item_id"]) == KEPT


def test_a_line_that_replaces_a_derived_one_keeps_its_parent(team: Team) -> None:
    sheet, client, url = _viewer(team)
    body = {**BODY, "tool": "Area", "geometry": {"outline": ROOM}, "also": {"perimeter": True}}
    room = _ok(_post(client, url, body))["item_id"]
    ring = next(ln for ln in sheet.detail_lines.all() if ln.parent_item_id == room).item_id
    run = {**BODY, "tool": "Length", "geometry": {"points": RUN}, "replaces": ring}
    again = _ok(_post(client, url, run))["item_id"]
    assert _line(sheet, again).parent_item_id == room
    loose = _ok(_post(client, url, {"copy_as": again, "kind": "same",
                                    "description": "SAMPLE apart"}))["item_id"]  # fmt: skip
    assert _line(sheet, loose).parent_item_id == ""  # a copy beside it is a line of its own
    changed = _ok(_post(client, url, {"change_to": again, "kind": "same",
                                      "description": "SAMPLE new name"}))["item_id"]  # fmt: skip
    assert _line(sheet, changed).parent_item_id == room
    for half in _ok(_post(client, url, {"split": changed, "at": "1"}))["split"]:
        assert _line(sheet, half["item_id"]).parent_item_id == room
