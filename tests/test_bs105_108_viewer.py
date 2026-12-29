"""BS-105 and BS-108: what the takeoff page says after a save and on a sheet that is not to
scale. SAMPLE data only. BS-106 and BS-107 are checked in a real browser."""

import pytest
from django.urls import reverse
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts
from test_b35b_viewer import _url
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import _line, _viewer

from app.takeoff.models import Sheet

pytestmark = pytest.mark.django_db


def test_bs105_the_answer_gives_the_confidence_that_was_saved(team: Team) -> None:
    sheet, client, url = _viewer(team)
    body = {"tool": "Count", "geometry": {"marks": _pts((1, 1), (9, 9))}, "package": "MECH",
            "description": "SAMPLE valve", "confidence": "High"}  # fmt: skip
    assert _post(client, url, body).json()["confidence"] == "High"
    Sheet.objects.filter(pk=sheet.pk).update(kind="Raster")
    capped = _post(client, url, body).json()
    assert capped["confidence"] == "Medium" == _line(sheet, capped["item_id"]).confidence


def test_bs108_a_not_to_scale_sheet_does_not_offer_a_scale_check(team: Team) -> None:
    sheet, client, _measure = _viewer(team)
    Sheet.objects.filter(pk=sheet.pk).update(not_to_scale=True, not_to_scale_line="NOT TO SCALE")
    html = client.get(_url(sheet)).content.decode()
    assert "not to scale: NOT TO SCALE" in html
    assert 'href="#scale-check"' not in html and 'id="scale-check"' not in html
    assert (
        f'href="{reverse("takeoff_line_new", args=[sheet.bid.bid_id])}">enter a line by hand'
        in html
    )
