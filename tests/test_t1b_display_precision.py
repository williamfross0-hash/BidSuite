"""T1b (design 8.9.1 Display precision): lengths on Imperial sheets shown in feet and inches
to the nearest 1/16 inch; what is stored never changes. SAMPLE data only."""

from decimal import Decimal

import pytest
from django.urls import reverse
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts, _q
from test_b35b_viewer import _config, _url
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import THREE, _line, _viewer

from app.takeoff import intake, measure
from app.takeoff.models import Measurement

pytestmark = pytest.mark.django_db


def test_t1b_feet_and_inches_to_the_nearest_sixteenth() -> None:
    for feet, want in (
        ("20", "20'-0\""), ("20.0676", "20'-0 13/16\""), ("0.5", "0'-6\""), ("0", "0'-0\""),
        ("11.1803", "11'-2 3/16\""), ("9.9999", "10'-0\""), ("3.96", "3'-11 1/2\""),
        ("0.0026", "0'-0\""), ("0.0027", "0'-0 1/16\""), ("0.0416667", "0'-0 1/2\""),
    ):  # fmt: skip
        assert measure.feet_inches(Decimal(feet)) == want, feet


def test_t1b_the_intake_setting_changes_what_is_shown_only(team: Team) -> None:
    sheet, client, url = _viewer(team)
    body = {"tool": "Length", "geometry": {"points": THREE}, "package": "MECH",
            "description": "SAMPLE pipe", "confidence": "Medium"}  # fmt: skip
    item = _post(client, url, body).json()["item_id"]
    area = {**body, "tool": "Area", "geometry": {"outline": _pts((0, 0), (180, 0), (180, 90))}}
    _post(client, url, area)
    html = client.get(_url(sheet)).content.decode()
    assert _config(html)["feet_inches"] is False  # two decimals is the default
    assert "after segment 1 (20.00 LF)" in html and "50&#x27;-0&quot;" not in html
    page = reverse("takeoff_intake", args=[sheet.bid.bid_id])
    assert 'value="Decimals" checked' in client.get(page).content.decode()
    client.post(page, {"action": "settings", "length_display": "Feet and inches"})
    assert intake.in_feet_and_inches(sheet.bid)
    html = client.get(_url(sheet)).content.decode()
    assert _config(html)["feet_inches"] is True
    assert "after segment 1 (20&#x27;-0&quot;)" in html
    assert html.count("50&#x27;-0&quot;") == 1  # the length line; the area has no such text
    m = Measurement.objects.get(bid=sheet.bid, item_id=item)
    assert _q(m).value == Decimal(50) and _line(sheet, item).unit == "LF"  # stored as before
    with pytest.raises(intake.IntakeRefused, match="show lengths as"):
        intake.change_intake(sheet.bid, by=team.manager, length_display="Furlongs")


def test_t1b_a_metric_bid_is_never_shown_in_feet(team: Team) -> None:
    sheet, _client, _measure = _viewer(team)
    row = intake.change_intake(sheet.bid, by=team.manager, length_display="Feet and inches")
    row.units = "Metric"
    row.save()
    assert not intake.in_feet_and_inches(sheet.bid)
