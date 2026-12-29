"""T2 (design 8.9.1 Scale regions; AT-T31): a detail's rectangle gives what is measured inside
it the detail's scale. SAMPLE data only."""

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team
from test_b34_takeoff import PASSING
from test_b34_takeoff import team as team
from test_b35a_measure import _pts, _q
from test_b35b_viewer import _config, _url
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import _line, _viewer

from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import intake, markups, regions
from app.takeoff.contracts import Point
from app.takeoff.models import Measurement, ScaleCheck, Sheet
from app.takeoff.register import detail_checks, record_scale_check

pytestmark = pytest.mark.django_db
D = Decimal
EIGHTH, QUARTER = '1/8" = 1\'-0"', '1/4" = 1\'-0"'
BOX = (D(100), D(100), D(400), D(300))
LINE = _pts((150, 200), (330, 200))  # 180 pt: 10 ft at 1/4 in., 20 ft at 1/8 in.
CROSSING = _pts((150, 200), (510, 200))
BODY = {"tool": "Length", "package": "MECH", "description": "SAMPLE", "confidence": "Medium"}


def _check(
    sheet: Sheet, team: Team, scale: str, view: str = "", box: Any = None, feet: int = 10
) -> ScaleCheck:
    """A check over `feet` real feet, passing unless the ends are drawn at another scale."""
    per_foot = 9 if scale == EIGHTH else 18
    entry = replace(PASSING, first=Point(D(0), D(0)), second=Point(D(per_foot * feet), D(0)),
                    stated_scale=scale, written_value="10'-0\"")  # fmt: skip
    return record_scale_check(sheet, entry, team.manager, view=view, region=box)


def _eighth(team: Team) -> tuple[Sheet, Any, str]:
    sheet, client, url = _viewer(team)
    assert _check(sheet, team, EIGHTH).result == "Pass"
    return sheet, client, url


def _save(client: Any, url: str, points: Any, **more: Any) -> Any:
    return _post(client, url, {**BODY, "geometry": {"points": points, **more}})


def test_at_t31_the_region_decides_the_scale(team: Team) -> None:
    sheet, client, url = _eighth(team)
    plain = _save(client, url, LINE).json()
    assert D(plain["quantity"]["value"]) == 20  # no region yet: the sheet's 1/8 in.
    region = _check(sheet, team, QUARTER, "SAMPLE Detail A", BOX)
    assert region.result == "Pass" and region.region == BOX
    inside = _save(client, url, LINE).json()
    assert D(inside["quantity"]["value"]) == 10
    assert inside["geometry"]["scale_view"] == "SAMPLE Detail A"  # shown with the line
    m = Measurement.objects.get(bid=sheet.bid, item_id=inside["item_id"])
    assert m.scale_check == region
    assert D(_save(client, url, _pts((450, 200), (630, 200))).json()["quantity"]["value"]) == 20
    before = Measurement.objects.filter(sheet=sheet).count()
    refused = _save(client, url, CROSSING)
    assert refused.status_code == 400
    assert "This shape crosses two scales. Measure each part on its own." in refused.json()["error"]
    assert Measurement.objects.filter(sheet=sheet).count() == before
    first = Measurement.objects.get(bid=sheet.bid, item_id=plain["item_id"])
    assert _q(first).value == 20  # a line saved before the region never changes
    assert _line(sheet, plain["item_id"]).unit == "LF"


def test_t2_areas_deductions_and_volumes_follow_the_region(team: Team) -> None:
    sheet, client, url = _eighth(team)
    _check(sheet, team, QUARTER, "A", BOX)
    square = _pts((150, 110), (330, 110), (330, 290), (150, 290))
    area = {**BODY, "tool": "Area", "geometry": {"outline": square}}
    assert D(_post(client, url, area).json()["quantity"]["value"]) == 100
    out = {**area, "geometry": {"outline": _pts((420, 110), (780, 110), (780, 290), (420, 290))}}
    assert D(_post(client, url, out).json()["quantity"]["value"]) == 800  # 40 x 20 at 1/8 in.
    # an outline outside with an opening inside, and an edge of a circle over the line
    wide = _pts((50, 50), (700, 50), (700, 500), (50, 500))
    for hole in (square, {"circle": [["450", "200"], ["520", "200"]]}):
        both = {**area, "geometry": {"outline": wide, "deductions": [hole]}}
        assert "crosses two scales" in _post(client, url, both).json()["error"]
    hole = {"circle": [["240", "200"], ["276", "200"]]}
    round_in = {**area, "geometry": {"outline": square, "deductions": [hole]}}
    assert _post(client, url, round_in).json()["quantity"]["value"] == "87.4336"  # less 4 ft


def test_t2_the_smallest_region_wins_and_a_failed_one_refuses(team: Team) -> None:
    sheet, client, url = _eighth(team)
    _check(sheet, team, EIGHTH, "Big", (D(0), D(0), D(600), D(600)))
    _check(sheet, team, QUARTER, "Small", BOX)
    assert _save(client, url, LINE).json()["geometry"]["scale_view"] == "Small"
    assert "crosses two scales" in _save(client, url, CROSSING).json()["error"]
    # a new check of the detail that sends no rectangle keeps the one it has
    assert _check(sheet, team, QUARTER, "Small", feet=13).result == "Fail"
    assert {c.view: c.region for c in detail_checks(sheet)}["Small"] == BOX
    refused = _save(client, url, LINE)  # never read at the sheet's scale instead
    assert refused.status_code == 400 and "'Small' failed" in refused.json()["error"]
    config = _config(client.get(_url(sheet)).content.decode())
    assert [(v["name"], bool(v["per_point"])) for v in config["views"]] == [
        ("Big", True), ("Small", False),
    ]  # fmt: skip


def test_t2_a_named_detail_without_a_rectangle_works_as_before(team: Team) -> None:
    sheet, client, url = _eighth(team)
    _check(sheet, team, QUARTER, "By name")
    named = _save(client, url, LINE, scale_view="By name").json()
    assert D(named["quantity"]["value"]) == 10
    _check(sheet, team, QUARTER, "Boxed", BOX)
    wrong = _save(client, url, LINE, scale_view="By name").json()["error"]
    assert "lies in the detail 'Boxed', not 'By name'" in wrong
    away = _save(client, url, _pts((450, 200), (630, 200)), scale_view="Boxed").json()["error"]
    assert "outside the rectangle of the detail 'Boxed'" in away
    html = client.get(_url(sheet)).content.decode()
    assert '<option value="By name">' in html and '<option value="Boxed">' not in html
    assert 'id="show-regions"' in html and "used inside its rectangle" in html
    radius = {"check": "Radius", "points": [[150, 200], [186, 200]]}
    kept = markups.add(sheet, kind="Check", text="", by=team.manager, geometry=radius)
    assert kept.text == "Radius 2.00 LF" and kept.geometry["scale_view"] == "Boxed"


def test_t2_the_page_records_a_rectangle(team: Team) -> None:
    sheet, client, _measure = _eighth(team)
    entered = Tracked(D("0.02"), Marker.NONE, source_ref="SAMPLE tolerance")
    intake.change_intake(sheet.bid, by=team.manager, tolerance=entered)
    page = client.get(_url(sheet)).content.decode()
    assert 'id="region-pick"' in page and 'id="show-regions"' not in page
    url = _config(page)["scale_check_url"]
    body = {"first": ["150", "200"], "second": ["330", "200"], "stated_scale": QUARTER,
            "written_value": "10'-0\"", "view": "SAMPLE Detail A",
            "region": [["400", "100"], ["100", "300"]]}  # fmt: skip
    for change, says in (({"view": ""}, "enter the detail's name"),
                         ({"region": [["5", "5"], ["5", "90"]]}, "has no size"),
                         ({"region": [["5", "5"]]}, "two opposite corners")):  # fmt: skip
        bad = _post(client, url, {**body, **change})
        assert bad.status_code == 400 and says in bad.json()["error"], bad.content
    assert detail_checks(sheet) == []
    assert _post(client, url, body).json()["result"] == "Pass"
    assert detail_checks(sheet)[0].region == BOX  # corners in either order
    row = detail_checks(sheet)[0]
    row.pk, row.region_y1 = None, None
    with pytest.raises(IntegrityError), transaction.atomic():
        row.save()  # all four sides or none
    assert regions.region_at(detail_checks(sheet), Point(D(100), D(300))) is not None  # the edge
