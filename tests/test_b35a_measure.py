"""B35a: measuring tools saved with geometry (design 8.1 step 6, 8.2, 8.3a; AT-T13).

Done when: Count, Length and Area are saved with their geometry (test_count_length_area_saved
_with_geometry) and AT-T13 passes for measuring (test_at_t13_metric_bid). SAMPLE drawings are
made by WeasyPrint (B34 helpers); nothing is real bid data.
"""

import json
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b34_takeoff import DETAIL, P0, PASSING, _check, _pdf, _stored, team  # noqa: F401
from test_b51c_pages import _refused_to_others

from app.core.models import Item, ItemOrigin
from app.estimating.models import Bid
from app.estimating.workbooklive import lists
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import measure
from app.takeoff.contracts import Point
from app.takeoff.measuring import MeasurementRefused, save_measurement
from app.takeoff.models import Measurement, MeasurementChangeRefused, Sheet
from app.takeoff.register import record_scale_check, register_file

PLAN = 'FIRST FLOOR PLAN SCALE: 1/4" = 1\'-0"'
METRIC_PLAN = "GROUND FLOOR PLAN SCALE 1:50"
# 1:50 → one paper inch (72 pt) is 50 inches = 1.27 m
METRIC_CHECK = _check(P0, Point(Decimal(172), Decimal(100)), "1:50", "1270 mm", metric=True)


def _pts(*pairs: tuple[int, int]) -> list[list[int]]:
    return [[x, y] for x, y in pairs]


def _q(row: Measurement, name: str = "quantity") -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _register(people: Team, text: str, name: str = "SAMPLE_Mech_Plans.pdf") -> Sheet:
    """One SAMPLE sheet on the people's SAMPLE bid (made once)."""
    from django.conf import settings

    bid = Bid.objects.filter(bid_no="SAMPLE-B35").first() or _bid(people, "SAMPLE-B35")
    name = f"{Sheet.objects.filter(bid=bid).count()}_{name}"
    row = _stored(bid, name, _pdf([text]), people, Path(settings.BIDSUITE_FILES_ROOT))
    return register_file(bid, row, people.manager)[0]


def _sheet(people: Team, text: str = PLAN, check: bool = True, metric: bool = False) -> Sheet:
    sheet = _register(people, text)
    if check:
        record_scale_check(sheet, METRIC_CHECK if metric else PASSING, people.manager)
    return sheet


def _save(
    sheet: Sheet, people: Team, tool: str, geometry: Mapping[str, object], **kw: object
) -> Measurement:
    values: dict[str, object] = {"package": "MECH", "description": "", **kw}
    return save_measurement(sheet, tool=tool, geometry=dict(geometry), by=people.manager, **values)  # type: ignore[arg-type]


@pytest.mark.django_db
def test_count_length_area_saved_with_geometry(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    marks = _pts((10, 10), (50, 10), (90, 10))
    c = _save(sheet, team, "Count", {"marks": marks}, tag="V1", description="SAMPLE valve")
    # 180 pt = 10 ft at 1/4" = 1'-0"; 90 pt = 5 ft
    ln = _save(sheet, team, "Length", {"points": _pts((0, 0), (180, 0), (180, 90))})
    square = _pts((0, 0), (180, 0), (180, 180), (0, 180))
    opening = _pts((0, 0), (90, 0), (90, 90), (0, 90))
    ar = _save(sheet, team, "Area", {"outline": square, "deductions": [opening]})
    vol = _save(sheet, team, "Volume", {"outline": square, "deductions": [opening]}, depth="2")

    for row, unit, qty in (
        (c, "EA", "3"),
        (ln, "LF", "15"),
        (ar, "SF", "75"),
        (vol, "CY", "5.5556"),
    ):
        saved = Measurement.objects.get(pk=row.pk)
        assert (saved.unit, _q(saved).value) == (unit, Decimal(qty))
        assert _q(saved).marker is Marker.NONE
    saved_area = Measurement.objects.get(pk=ar.pk)
    assert _q(saved_area, "gross").value == Decimal(100)  # gross outline (8.2)
    assert _q(saved_area, "deducted").value == Decimal(25)  # each opening (8.3a)
    assert saved_area.geometry == {
        "outline": [[str(x), str(y)] for x, y in square],
        "deductions": [[[str(x), str(y)] for x, y in opening]],
    }
    assert Measurement.objects.get(pk=c.pk).geometry == {
        "marks": [[str(x), str(y)] for x, y in marks]
    }
    assert Measurement.objects.get(pk=c.pk).tag == "V1"
    assert ln.geometry == {"points": [["0", "0"], ["180", "0"], ["180", "90"]]}
    # each measurement takes its own permanent Item ID on the chosen package (6.2, B16)
    assert [r.item_id for r in (c, ln, ar, vol)] == [
        "MECH-0001",
        "MECH-0002",
        "MECH-0003",
        "MECH-0004",
    ]
    item = Item.objects.get(bid_id=sheet.bid_id, item_id="MECH-0001")
    assert (item.origin, item.work_package, item.description) == (
        ItemOrigin.TAKEOFF,
        "MECH",
        "SAMPLE valve",
    )
    assert ln.scale_check is not None and c.scale_check is None
    with pytest.raises(MeasurementChangeRefused):
        c.save()


@pytest.mark.django_db
def test_at_t13_metric_bid(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team, METRIC_PLAN, metric=True)  # written dimension in mm checks the scale
    assert sheet.scale_checks.get().result == "Pass"
    ln = _save(sheet, team, "Length", {"points": _pts((0, 0), (72, 0), (72, 72))})
    square = _pts((0, 0), (72, 0), (72, 72), (0, 72))
    hole = _pts((0, 0), (36, 0), (36, 36), (0, 36))
    ar = _save(sheet, team, "Area", {"outline": square, "deductions": [hole]})
    vol = _save(sheet, team, "Volume", {"outline": square}, depth="0.5")
    assert (ln.unit, _q(ln).value) == ("M", Decimal("2.54"))
    assert (ar.unit, _q(ar).value) == ("M2", Decimal("1.2097"))  # 1.6129 − 0.403225
    assert (vol.unit, _q(vol).value) == ("M3", Decimal("0.8065"))  # 1.6129 × 0.5
    units = dict(lists())["Unit"]
    assert {"M", "M2", "M3", "KG", "TONNE"} <= set(units)
    assert {ln.unit, ar.unit, vol.unit} <= set(units)


@pytest.mark.django_db
def test_locks_and_refusals(team: Team) -> None:  # noqa: F811
    unchecked = _sheet(team, check=False)
    line = {"points": _pts((0, 0), (10, 0))}
    with pytest.raises(MeasurementRefused, match="no scale check yet"):
        _save(unchecked, team, "Length", line)
    detail = _register(team, DETAIL, "SAMPLE_Details.pdf")
    with pytest.raises(MeasurementRefused, match="not to scale"):
        _save(detail, team, "Area", {"outline": _pts((0, 0), (9, 0), (9, 9))})
    assert not Item.objects.filter(bid_id=unchecked.bid_id).exists()
    # Count is never locked (8.1 step 4)
    assert _save(detail, team, "Count", {"marks": _pts((1, 1))}).unit == "EA"
    sheet = _sheet(team)
    for tool, geometry, kw, why in (
        ("Length", line, {"package": ""}, "choose a package"),
        ("Length", {"points": _pts((0, 0))}, {}, "at least 2 points"),
        (
            "Area",
            {"outline": _pts((0, 0), (9, 0), (9, 9)), "deductions": [_pts((0, 0), (9, 0), (9, 9))]},
            {},
            "as large",
        ),
        ("Volume", {"outline": _pts((0, 0), (9, 0), (9, 9))}, {"depth": "x"}, "not a number"),
        ("Scribble", line, {}, "not a measuring tool"),
    ):
        with pytest.raises(MeasurementRefused, match=why):
            _save(sheet, team, tool, geometry, **kw)
    # an Unknown depth gives an Unknown volume, never zero (5.1)
    vol = _save(sheet, team, "Volume", {"outline": _pts((0, 0), (9, 0), (9, 9))})
    assert _q(vol).marker is Marker.UNKNOWN and _q(vol).value is None


def test_geometry_arithmetic() -> None:
    p = [Point(Decimal(x), Decimal(y)) for x, y in ((0, 0), (3, 0), (3, 4))]
    assert measure.path_points(p) == Decimal(7)
    assert measure.area_points(p) == Decimal(6)
    with pytest.raises(measure.GeometryRefused):
        measure.points([[0, "NaN"], [1, 1]], 2, "a length")


@pytest.mark.django_db
def test_measurement_endpoint(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    url = reverse("takeoff_sheet_measurements", args=[sheet.bid_id, sheet.pk])
    client = _client(team.estimator, team.estimator_secret)
    body = {
        "tool": "Length",
        "geometry": {"points": [[0, 0], [180, 0]]},
        "package": "MECH",
        "confidence": "Medium",
    }
    saved = client.post(url, json.dumps(body), content_type="application/json")
    assert saved.status_code == 201 and saved.json()["quantity"] == {
        "value": "10.0000",
        "marker": "",
    }
    bad = client.post(url, json.dumps({**body, "package": ""}), content_type="application/json")
    assert bad.status_code == 400 and bad.json()["error"] == "choose a package"
    listed = client.get(url).json()
    assert listed["scaled_tools_open"] is True
    assert [m["geometry"] for m in listed["measurements"]] == [
        {"points": [["0", "0"], ["180", "0"]]}
    ]
    _refused_to_others(team, url, {})
