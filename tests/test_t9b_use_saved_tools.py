"""T9b (design 8.9.3 Saved tools in the viewer, real-size marks; AT-T38). SAMPLE data only.
The panel itself is filled in the browser: validation/manual/s30.py checks that."""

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
from test_t4_segments_slope_split import ROOM, THREE, _line, _viewer

from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import bidtools, toolsets, waste
from app.takeoff.models import BidToolSet, DetailLine, ToolSetVersion

pytestmark = pytest.mark.django_db
BODY: dict[str, Any] = {"package": "MECH", "description": "SAMPLE duct", "confidence": "High"}
RUN = {**BODY, "tool": "Length", "geometry": {"points": THREE}}
SLAB = {**BODY, "tool": "Volume", "geometry": {"outline": ROOM}}


def _waste(line: DetailLine) -> Tracked:
    value: Tracked = getattr(line, "waste")  # noqa: B009
    return value


def _keep(client: Any, bid: Any, item: str, name: str) -> Any:
    url = reverse("takeoff_bid_tools", args=[bid.bid_id])
    return client.post(url, {"item": item, "name": name})


def test_at_t38_the_viewer_gets_the_bids_tools_and_a_blank_depth_is_unknown(team: Team) -> None:
    sheet, client, url = _viewer(team)
    assert _config(client.get(_url(sheet)).content.decode())["tool_sets"] == []
    pad = {"name": "SAMPLE pad", "tool": "Volume", "description": "SAMPLE pad"}
    saved = toolsets.save_set(team.admin, "SAMPLE Concrete", [pad], reason="SAMPLE")
    toolsets.copy_to_bid(sheet.bid, by=team.manager)
    toolsets.save_set(team.admin, "SAMPLE Concrete", [], reason="SAMPLE", base=saved.version)
    html = client.get(_url(sheet)).content.decode()
    assert _config(html)["tool_sets"] == [{"name": "SAMPLE Concrete", "tools": [pad]}]
    assert 'id="saved-tool"' in html
    # the tool gives no depth, so the browser sends none
    made = _post(client, url, SLAB).json()
    assert made["quantity"] == {"value": None, "marker": "Unknown"}


def test_a_waste_typed_with_the_measurement(team: Team) -> None:
    sheet, client, url = _viewer(team)
    table = Tracked(Decimal("0.10"), Marker.NONE, source_ref="SAMPLE")
    waste.set_factor(sheet.bid, package="", unit="", waste=table, by=team.manager)
    typed = _post(client, url, {**RUN, "fields": {"waste": "5", "size": "10 in"}}).json()
    assert typed["waste"] == "5"
    assert _waste(_line(sheet, typed["item_id"])).value == Decimal("0.05")
    blank = _post(client, url, RUN).json()
    assert blank["waste"] == ""  # not typed: the bid's table
    assert _waste(_line(sheet, blank["item_id"])).value == Decimal("0.10")
    zero = _post(client, url, {**RUN, "fields": {"waste": "0 %"}}).json()
    assert _waste(_line(sheet, zero["item_id"])).marker is Marker.KNOWN_ZERO
    for bad in ("x", "-1", "NaN"):
        refused = _post(client, url, {**RUN, "fields": {"waste": bad}})
        assert refused.status_code == 400 and "Waste %" in refused.json()["error"]
    # a split or an offset is the same thing and keeps it; another kind takes the table
    side = {"offset": typed["item_id"], "distance": "2", "side": "left"}
    assert _waste(_line(sheet, _post(client, url, side).json()["item_id"])).value == Decimal("0.05")
    for part in _post(client, url, {"split": typed["item_id"], "at": "1"}).json()["split"]:
        assert _waste(_line(sheet, part["item_id"])).value == Decimal("0.05")
    area = {**BODY, "tool": "Area", "geometry": {"outline": ROOM}, "fields": {"waste": "5"}}
    both = _post(client, url, {**area, "also": {"perimeter": True}}).json()
    assert _waste(_line(sheet, both["item_id"])).value == Decimal("0.05")
    assert _waste(_line(sheet, both["also"][0]["item_id"])).value == Decimal("0.10")
    ring = _post(client, url, {"copy_as": both["item_id"], "kind": "perimeter"}).json()
    assert _waste(_line(sheet, ring["item_id"])).value == Decimal("0.10")


def test_save_as_a_tool(team: Team) -> None:
    sheet, client, url = _viewer(team)
    fields = {"waste": "5", "size": "10 in", "location": "SAMPLE Room 1", "detail": "SAMPLE 3",
              "units_per_purchase": "10"}  # fmt: skip
    geometry = {"points": THREE, "slope": {"rise": "6", "run": "12"}}
    body = {**RUN, "geometry": geometry, "tag": "RD-10", "layer": "Supply", "fields": fields}
    line = _post(client, url, body).json()
    company = ToolSetVersion.objects.count()
    answer = _keep(client, sheet.bid, line["item_id"], "SAMPLE round duct")
    assert answer.status_code == 201, answer.content
    want = {
        "name": "SAMPLE round duct", "tool": "Length", "package": "MECH",
        "description": "SAMPLE duct", "tag": "RD-10", "layer": "Supply",
        "slope": {"rise": "6", "run": "12"}, "waste": "5",
        "confidence": _line(sheet, line["item_id"]).confidence,
        "columns": {"size": "10 in", "units_per_purchase": "10"},  # not the place's own values
    }  # fmt: skip
    assert answer.json()["tool"] == want
    assert _config(client.get(_url(sheet)).content.decode())["tool_sets"] == [
        {"name": bidtools.OWN, "tools": [want]}
    ]
    assert ToolSetVersion.objects.count() == company  # the company's sets are not touched
    # a depth not entered stays blank in the tool; a wall and a count keep their own values
    slab = _post(client, url, SLAB).json()
    made = _keep(client, sheet.bid, slab["item_id"], "SAMPLE slab").json()
    assert "depth" not in made["tool"] and made["tool"]["tool"] == "Volume"
    wall = {**BODY, "tool": "Area", "geometry": {"points": THREE, "wall": {"height": "9"}}}
    item = _post(client, url, wall).json()["item_id"]
    tool = _keep(client, sheet.bid, item, "SAMPLE wall").json()["tool"]
    assert (tool["tool"], tool["height"]) == ("Wall", "9")
    assert len(BidToolSet.objects.get(bid=sheet.bid).tools) == 3

    for item, name, status, says in (
        (line["item_id"], " ", 400, "enter the tool's name"),
        (line["item_id"], "sample ROUND duct", 400, "two tools are named"),
        ("MECH-9999", "SAMPLE x", 404, "no such line"),
    ):
        bad = _keep(client, sheet.bid, item, name)
        assert bad.status_code == status and says in bad.json()["error"]
    outsider = _client(team.admin, team.admin_secret)
    assert _keep(outsider, sheet.bid, line["item_id"], "SAMPLE x").status_code == 403


def test_a_marks_real_size_is_kept_and_changes_no_quantity(team: Team) -> None:
    sheet, client, url = _viewer(team)
    marks = _pts((200, 200), (300, 200))
    style = {"shape": "square", "colour": "green"}
    count = {**BODY, "tool": "Count"}
    plain = _post(client, url, {**count, "geometry": {"marks": marks, "mark": style}}).json()
    assert plain["geometry"]["mark"] == style
    sized = {"marks": marks, "mark": {**style, "size": "2"}}
    real = _post(client, url, {**count, "geometry": sized}).json()
    assert real["geometry"]["mark"] == {**style, "size": "2"}
    assert real["quantity"] == plain["quantity"]
    tool = _keep(client, sheet.bid, real["item_id"], "SAMPLE diffuser").json()["tool"]
    assert (tool["shape"], tool["colour"], tool["mark_size"]) == ("square", "green", "2")
    for bad in ("0", "-2", "big"):
        geometry = {"marks": marks, "mark": {**style, "size": bad}}
        refused = _post(client, url, {**count, "geometry": geometry})
        assert refused.status_code == 400 and "real size" in refused.json()["error"]
