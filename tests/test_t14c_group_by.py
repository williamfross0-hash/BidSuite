"""T14c (design 8.9.4 Group by): the takeoff list grouped by one column. SAMPLE data only."""

import re
from decimal import Decimal
from typing import Any

import pytest
from django.urls import reverse
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import ROOM, _viewer

from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import takeoffpage
from app.takeoff.detail import save_line

pytestmark = pytest.mark.django_db


def _line(bid: Any, team: Team, name: str, raw: Tracked, **more: Any) -> str:
    given = {"package": "PIPE", "method": "Counted", "unit": "EA", "confidence": "High", **more}
    line = save_line(bid, description=name, raw_quantity=raw, by=team.manager, **given)
    return line.item_id


def _heads(html: str) -> list[str]:
    found = re.findall(r'<tr class="group"><th[^>]*>(.*?)</th></tr>', html, re.S)
    return [" ".join(re.sub(r"<[^>]+>", "", h).split()) for h in found]


def test_t14c_groups_with_subtotals(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    sheet, client, url = _viewer(team)
    marks = {"marks": _pts((1, 1), (9, 9), (20, 20))}
    body = {"package": "MECH", "confidence": "High", "description": "SAMPLE diffuser"}
    count = _post(client, url, {**body, "tool": "Count", "geometry": marks}).json()["item_id"]
    area = {**body, "tool": "Area", "geometry": {"outline": ROOM}}
    assert _post(client, url, area).status_code == 201
    three = Tracked(Decimal(3), Marker.NONE)
    _line(sheet.bid, team, "SAMPLE valve", three, texts={"location": "Roof"})
    _line(sheet.bid, team, "SAMPLE valve", Tracked.unknown("SAMPLE"), texts={"location": "Roof"})
    page = reverse("takeoff_page", args=[sheet.bid_id])
    plain = client.get(page).content.decode()
    assert _heads(plain) == [] and '<option value="">Not grouped' in plain
    # units are never added together; an Unknown is counted, never 0
    by_package = _heads(client.get(page, {"group": "Package"}).content.decode())
    _rows, heads = takeoffpage.grouped(takeoffpage.listed(sheet.bid_id), "Unit")
    area_text = next(h.subtotals[0].quantity for h in heads.values() if h.name == "SF")
    assert by_package == [f"MECH 2 lines · 3 EA · {area_text} SF",
                          "PIPE 2 lines · 3 known + 1 Unknown EA"]  # fmt: skip
    places = _heads(client.get(page, {"group": "Location"}).content.decode())
    assert [p.split(" 2 lines")[0] for p in places] == ["Roof", "No location given"]
    # a search still applies; an unknown column is not grouped
    some = client.get(page, {"group": "Description", "q": "valve"}).content.decode()
    assert _heads(some) == ["SAMPLE valve 2 lines · 3 known + 1 Unknown EA"]
    assert _heads(client.get(page, {"group": "Cost"}).content.decode()) == []
    # a measured line's source opens its sheet at the line
    viewer = reverse("takeoff_sheet_viewer", args=[sheet.bid_id, sheet.pk])
    assert f'href="{viewer}?line={count}"' in plain
    # the subtotal is of the whole group, though its lines are on two pages
    monkeypatch.setattr(takeoffpage, "PAGE_LINES", 3)
    first = client.get(page, {"group": "Package"}).content.decode()
    assert _heads(first)[1] == "PIPE 2 lines · 3 known + 1 Unknown EA"
    assert "&amp;group=Package&amp;page=2" in first
    assert client.get(page, {"group": "Package", "page": "2"}).status_code == 200
