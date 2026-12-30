"""T11 (design 8.9.3 Layers, hatch and captions; AT-T40): a measurement's layer, an area's
hatch, and each person's own viewer choices. SAMPLE data only."""

from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _sheet
from test_b35b_viewer import _config, _url
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import ROOM, THREE, _viewer

from app.takeoff import viewerchoices
from app.takeoff.models import Measurement, ViewerChoice

pytestmark = pytest.mark.django_db
BODY: dict[str, Any] = {"package": "MECH", "description": "SAMPLE", "confidence": "Medium"}
RUN = {**BODY, "tool": "Length", "geometry": {"points": THREE}}
AREA = {**BODY, "tool": "Area", "geometry": {"outline": ROOM}}


def test_at_t40_a_layer_is_the_package_unless_named(team: Team) -> None:
    sheet, client, url = _viewer(team)
    plain = _post(client, url, RUN).json()
    assert plain["layer"] == "MECH"
    named = _post(client, url, {**RUN, "layer": "  SAMPLE   Level 2 "}).json()
    assert named["layer"] == "SAMPLE Level 2" and named["package"] == "MECH"
    assert named["quantity"] == plain["quantity"]  # a layer changes no quantity
    same = _post(client, url, {**RUN, "layer": "MECH"}).json()
    assert Measurement.objects.get(bid=sheet.bid, item_id=same["item_id"]).layer == ""
    refused = _post(client, url, {**RUN, "layer": "x" * 61})
    assert refused.status_code == 400 and "60 characters" in refused.json()["error"]
    parts = _post(client, url, {"split": named["item_id"], "at": "1"}).json()["split"]
    assert {p["layer"] for p in parts} == {"SAMPLE Level 2"}  # carried over
    both = _post(client, url, {**AREA, "layer": "SAMPLE Roof", "also": {"perimeter": True}}).json()
    assert [both["layer"], both["also"][0]["layer"]] == ["SAMPLE Roof"] * 2
    html = client.get(_url(sheet)).content.decode()
    assert '<option value="SAMPLE Level 2">' in html and '<option value="SAMPLE Roof">' in html


def test_t11_an_area_keeps_its_hatch(team: Team) -> None:
    _sheet_, client, url = _viewer(team)
    plain = _post(client, url, AREA).json()
    assert "hatch" not in plain["geometry"]
    for name in ("solid", "diagonal", "cross", "dots", "horizontal", "vertical"):
        saved = _post(client, url, {**AREA, "geometry": {"outline": ROOM, "hatch": name}}).json()
        assert saved["geometry"]["hatch"] == name
        assert saved["quantity"] == plain["quantity"]
    bad = _post(client, url, {**AREA, "geometry": {"outline": ROOM, "hatch": "bricks"}})
    assert bad.status_code == 400 and "hatch: one of solid" in bad.json()["error"]


def test_at_t40_choices_come_back_on_another_browser(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _post(client, url, RUN)
    keep = reverse("takeoff_viewer_choices", args=[sheet.bid.bid_id])
    assert _config(client.get(_url(sheet)).content.decode())["choices"] == {"hidden_layers": []}
    for change in (
        {"captions": True},
        {"snap": True, "details": False},
        {"captions": False},
        {"segments": True, "full_view": False},
        {"hidden_layers": ["MECH"]},
    ):
        assert _post(client, keep, change).status_code == 200
    other = _client(team.estimator, team.estimator_secret)  # the same person, a new browser
    config = _config(other.get(_url(sheet)).content.decode())
    assert config["choices"] == {
        "captions": False, "segments": True, "snap": True, "full_view": False,
        "details": False, "hidden_layers": ["MECH"],
    }  # fmt: skip
    # hiding a layer hides its shapes only: the measurement and its line are still there
    assert len(config["measurements"]) == 1 and len(config["lines"]) == 1
    # another person's view, and this person's other bids, are not touched
    assert viewerchoices.choices_of(team.manager, sheet.bid.bid_id) == {"hidden_layers": []}
    assert viewerchoices.choices_of(team.estimator, "another bid")["hidden_layers"] == []
    _post(client, keep, {"hidden_layers": []})
    assert ViewerChoice.objects.get().choices["hidden_layers"] == {}


def test_t11_wrong_choices_are_refused(team: Team) -> None:
    sheet = _sheet(team)
    keep = reverse("takeoff_viewer_choices", args=[sheet.bid.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    for change, says in (({"colour": True}, "not a viewer choice: colour"), ({}, "JSON object"),
                         ({"snap": "yes"}, "on or off"), ({"hidden_layers": "MECH"}, "list"),
                         ({"hidden_layers": ["x"] * 201}, "at most 200")):  # fmt: skip
        bad = _post(client, keep, change)
        assert bad.status_code == 400 and says in bad.json()["error"], bad.content
    assert not ViewerChoice.objects.filter(choices__has_key="colour").exists()
    assert client.get(keep).status_code == 405


def test_t11_page_offers_layers_hatch_and_captions(team: Team) -> None:
    sheet, client, _measure = _viewer(team)
    html = client.get(_url(sheet)).content.decode()
    for part in ('id="layers"', 'id="layer"', 'id="hatch"', 'id="show-captions"',
                 'id="layers-hidden"', '<option value="diagonal">Diagonal</option>'):  # fmt: skip
        assert part in html, part
