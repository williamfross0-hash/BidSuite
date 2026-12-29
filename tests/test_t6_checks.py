"""T6 (design 8.9.2; AT-T35): Angle, Diameter, Radius and 3-point radius are look-only;
Keep as a note saves a Check markup and never a takeoff line. SAMPLE data only."""

from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _sheet
from test_b35b_viewer import _url
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import _viewer

from app.takeoff import checks, markups
from app.takeoff.contracts import Point
from app.takeoff.measure import GeometryRefused
from app.takeoff.models import DetailLine, Measurement, SheetMarkup

pytestmark = pytest.mark.django_db
SCALE = '1/4" = 1\'-0"'  # 18 pt to the foot


def _p(x: object, y: object) -> Point:
    return Point(Decimal(str(x)), Decimal(str(y)))


def test_at_t35_the_four_checks_give_the_right_values() -> None:
    assert checks.angle(_p(10, 0), _p(0, 0), _p(0, 10)) == Decimal("90.00")
    assert checks.angle(_p(10, 0), _p(0, 0), _p(10, 10)) == Decimal("45.00")
    assert checks.angle(_p(10, 0), _p(0, 0), _p(-10, 10)) == Decimal("135.00")
    assert checks.angle(_p(10, 0), _p(0, 0), _p(-10, 0)) == Decimal("180.00")
    assert checks.angle(_p(10, 0), _p(0, 0), _p(20, 0)) == Decimal("0.00")
    assert checks.angle(_p(12, 0), _p(0, 0), _p(12, 6)) == Decimal("26.57")  # 6 in 12
    assert checks.angle(_p(1, 0), _p(0, 0), _p("0.5", "0.8660254037844386")) == Decimal("60.00")
    said = checks.value_text
    assert said("Angle", [_p(10, 0), _p(0, 0), _p(0, 10)], None, False) == "Angle 90.00°"
    assert said("Diameter", [_p(0, 0), _p(72, 0)], SCALE, False) == "Diameter 4.00 LF"
    assert said("Radius", [_p(100, 100), _p(100, 136)], SCALE, False) == "Radius 2.00 LF"
    # three points on a circle of radius 5 ft (90 pt) about (200, 200)
    edge = [_p(290, 200), _p(200, 290), _p(110, 200)]
    assert said("3-point radius", edge, SCALE, False) == "Radius 5.00 LF (3 points)"
    assert said("Radius", [_p(0, 0), _p(100, 0)], "1:100", True) == "Radius 3.53 M"
    refusals: tuple[tuple[str, list[Point], str | None, str], ...] = (
        ("3-point radius", [_p(0, 0), _p(50, 50), _p(100, 100)], SCALE, "lie on a line"),
        ("3-point radius", [_p(0, 0), _p(0, 0), _p(100, 100)], SCALE, "lie on a line"),
        ("Angle", [_p(0, 0), _p(0, 0), _p(5, 5)], None, "three different points"),
        ("Angle", [_p(0, 0), _p(5, 5)], None, "takes 3 points"),
        ("Diameter", [_p(0, 0), _p(0, 0)], SCALE, "are the same"),
        ("Diameter", [_p(0, 0), _p(72, 0)], None, "passing scale check"),
        ("Chord", [_p(0, 0), _p(72, 0)], SCALE, "is not a check"),
    )
    for kind, pts, scale, says in refusals:
        with pytest.raises(GeometryRefused, match=says):
            said(kind, pts, scale, False)


def test_at_t35_keep_as_a_note_saves_a_check_markup_and_no_line(team: Team) -> None:
    sheet, client, _measure_url = _viewer(team)
    from test_b35b_viewer import _config

    url = _config(client.get(_url(sheet)).content.decode())["markups_url"]
    asks = (
        ({"check": "Angle", "points": [[10, 0], [0, 0], [0, 10]]}, "", "Angle 90.00°"),
        ({"check": "Diameter", "points": [[0, 0], [72, 0]]}, "SAMPLE duct", "Diameter 4.00 LF"),
        ({"check": "Radius", "points": [[100, 100], [100, 136]]}, "", "Radius 2.00 LF"),
        ({"check": "3-point radius", "points": [[290, 200], [200, 290], [110, 200]]}, "",
         "Radius 5.00 LF (3 points)"),
    )  # fmt: skip
    for geometry, note, want in asks:
        kept = _post(client, url, {"kind": "Check", "geometry": geometry, "text": note})
        assert kept.status_code == 201, kept.content
        data = kept.json()
        assert data["kind"] == "Check" and data["geometry"]["check"] == geometry["check"]
        assert data["text"] == (f"{want} – {note}" if note else want)
    # the value in the text is the server's, whatever the browser sent
    assert SheetMarkup.objects.filter(sheet=sheet, kind="Check").count() == 4
    assert not Measurement.objects.filter(sheet=sheet).exists()  # never a quantity
    assert not DetailLine.objects.filter(bid=sheet.bid).exists()  # never a takeoff line
    line = {"check": "3-point radius", "points": [[0, 0], [50, 50], [100, 100]]}
    for bad, says in ((line, "lie on a line"),
                      ({"check": "Angle", "points": [[0, 0], [5, 5]]}, "takes 3 points"),
                      ({"check": "Slope", "points": [[0, 0], [5, 5]]}, "is not a check"),
                      ({"points": [[0, 0], [5, 5]]}, "is not a check")):  # fmt: skip
        refused = _post(client, url, {"kind": "Check", "geometry": bad, "text": ""})
        assert refused.status_code == 400 and says in refused.json()["error"], refused.content
    assert SheetMarkup.objects.filter(sheet=sheet).count() == 4
    html = client.get(_url(sheet)).content.decode()
    for part in ('data-tool="Angle"', 'data-tool="Diameter"', 'data-tool="Radius"',
                 'data-tool="Radius3"', ">3-point radius</button>", 'id="keep-check"',
                 "Radius 5.00 LF (3 points)"):  # fmt: skip
        assert part in html, part
    removed = _post(client, url, {"remove": SheetMarkup.objects.filter(sheet=sheet).first().pk})  # type: ignore[union-attr]
    assert removed.status_code == 200 and len(markups.shown(sheet)) == 3  # removed, not deleted
    assert SheetMarkup.objects.filter(sheet=sheet).count() == 4


def test_t6_a_length_check_needs_a_passing_scale_check_an_angle_does_not(team: Team) -> None:
    sheet = _sheet(team, check=False)
    with pytest.raises(markups.MarkupRefused, match="no scale check yet"):
        markups.add(sheet, kind="Check", text="", by=team.manager,
                    geometry={"check": "Radius", "points": [[0, 0], [36, 0]]})  # fmt: skip
    corner = {"check": "Angle", "points": [[10, 0], [0, 0], [10, 10]]}
    kept = markups.add(sheet, kind="Check", text="", by=team.manager, geometry=corner)
    assert kept.text == "Angle 45.00°"
