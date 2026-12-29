"""T5 (design 8.9.2; AT-T34): count mark shapes and colours, ellipse and circle deductions,
and a cutout on a saved area. SAMPLE data only."""

from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts, _q, _save, _sheet
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import _line, _viewer

from app.takeoff import changes
from app.takeoff.detail import current_lines
from app.takeoff.measuring import MeasurementRefused
from app.takeoff.models import Measurement, SupersededLine

pytestmark = pytest.mark.django_db
BOX = _pts((0, 0), (360, 0), (360, 180), (0, 180))  # 20 ft x 10 ft at 1/4" = 1'-0"
CIRCLE = {"circle": [[180, 90], [216, 90]]}  # 4 ft across: centre and a point on the edge
ELLIPSE = {"ellipse": [[90, 45], [270, 135]]}  # 10 ft x 5 ft box: pi x 5 x 2.5
MARKS = _pts((10, 10), (20, 20), (30, 30))


def test_at_t34_a_count_keeps_its_shape_and_colour(team: Team) -> None:
    sheet = _sheet(team)
    row = _save(sheet, team, "Count", {"marks": MARKS, "mark": {"shape": "star", "colour": "red"}})
    assert _q(row).value == Decimal(3)
    assert row.geometry["mark"] == {"shape": "star", "colour": "red"}
    by_tag = _save(sheet, team, "Count", {"marks": MARKS, "mark": {"shape": "tick"}})
    assert by_tag.geometry["mark"] == {"shape": "tick", "colour": ""}  # coloured by tag
    plain = _save(sheet, team, "Count", {"marks": MARKS})
    assert "mark" not in plain.geometry  # as before T5
    for bad, says in (({"shape": "heart"}, "mark shape"), ({"colour": "teal"}, "mark colour"),
                      ("star", "a shape and a colour")):  # fmt: skip
        with pytest.raises(MeasurementRefused, match=says):
            _save(sheet, team, "Count", {"marks": MARKS, "mark": bad})


def test_at_t34_circle_and_ellipse_deductions(team: Team) -> None:
    sheet = _sheet(team)
    round_hole = _save(sheet, team, "Area", {"outline": BOX, "deductions": [CIRCLE]})
    assert _q(round_hole, "gross").value == Decimal(200)
    assert _q(round_hole, "deducted").value == Decimal("12.5664")  # pi x 2 x 2
    assert _q(round_hole).value == Decimal("187.4336")  # 187.43 SF
    assert round_hole.geometry["deductions"] == [{"circle": [["180", "90"], ["216", "90"]]}]
    oval = _save(sheet, team, "Area", {"outline": BOX, "deductions": [ELLIPSE]})
    assert _q(oval, "deducted").value == Decimal("39.2699")  # pi a b = pi x 5 x 2.5
    assert _q(oval).value == Decimal("160.7301")
    door = _pts((0, 0), (54, 0), (54, 36), (0, 36))  # 3 ft x 2 ft, a traced opening
    both = _save(sheet, team, "Area", {"outline": BOX, "deductions": [door, CIRCLE, ELLIPSE]})
    assert _q(both, "deducted").value == Decimal("57.8363")  # 6 + 12.5664 + 39.2699
    slab = _save(sheet, team, "Volume", {"outline": BOX, "deductions": [CIRCLE]}, depth="0.5")
    assert _q(slab).value == Decimal("3.4710")  # 187.4336 x 0.5 / 27
    refusals: tuple[tuple[object, str], ...] = (
        ({"circle": [[180, 90], [180, 90]]}, "no area"),
        ({"ellipse": [[90, 45], [270, 45]]}, "no area"),
        ({"circle": [[180, 90]]}, "circle deduction"),
        ({"circle": [[1, 1], [2, 2], [3, 3]]}, "two points"),
        ({"oval": [[1, 1], [2, 2]]}, "an ellipse or a circle"),
        ({"circle": [[180, 90], [216, 90]], "ellipse": [[1, 1], [9, 9]]}, "an ellipse or a circle"),
        ({"circle": [[180, 90], [900, 90]]}, "as large as the outline"),
    )
    before = Measurement.objects.filter(sheet=sheet).count()
    for bad, says in refusals:
        with pytest.raises(MeasurementRefused, match=says):
            _save(sheet, team, "Area", {"outline": BOX, "deductions": [bad]})
    assert Measurement.objects.filter(sheet=sheet).count() == before
    # a round deduction is found by its box when a revision changes the sheet (8.6)
    runs = list(changes._runs(round_hole.geometry))
    d = Decimal
    box = [(d(144), d(54)), (d(216), d(54)), (d(216), d(126)), (d(144), d(126))]
    assert runs[1] == (box, True)


def test_at_t34_a_cutout_on_a_saved_area_makes_a_new_line(team: Team) -> None:
    sheet, client, url = _viewer(team)
    body = {"tool": "Area", "geometry": {"outline": BOX}, "package": "MECH",
            "description": "SAMPLE floor", "confidence": "Medium"}  # fmt: skip
    first = _post(client, url, body).json()
    cut = {**body, "geometry": {"outline": BOX, "deductions": [CIRCLE]},
           "replaces": first["item_id"]}  # fmt: skip
    again = _post(client, url, cut)
    assert again.status_code == 201, again.content
    new = again.json()
    assert new["item_id"] != first["item_id"] and new["quantity"]["value"] == "187.4336"
    old = Measurement.objects.get(bid=sheet.bid, item_id=first["item_id"])
    assert _q(old).value == Decimal(200) and old.geometry["deductions"] == []  # never changed
    assert SupersededLine.objects.get(line=_line(sheet, first["item_id"])).reason == (
        f"Measured again as {new['item_id']}"
    )
    assert [ln.item_id for ln in current_lines(sheet.bid).filter(sheet=sheet)] == [new["item_id"]]
    assert "gross 200 - deductions 12.5664" in _line(sheet, new["item_id"]).formula


def test_at_t34_adding_to_and_removing_from_a_count_supersede(team: Team) -> None:
    sheet, client, url = _viewer(team)
    body = {"tool": "Count", "geometry": {"marks": MARKS, "mark": {"shape": "diamond"}},
            "package": "MECH", "description": "SAMPLE diffuser",
            "confidence": "Medium"}  # fmt: skip
    first = _post(client, url, body).json()
    more = {**body, "geometry": {"marks": [*MARKS, [40, 40]], "mark": {"shape": "diamond"}},
            "replaces": first["item_id"]}  # fmt: skip
    added = _post(client, url, more).json()
    fewer = {**body, "geometry": {"marks": MARKS[:2], "mark": {"shape": "diamond"}},
             "replaces": added["item_id"]}  # fmt: skip
    removed = _post(client, url, fewer).json()
    assert [first["quantity"]["value"], added["quantity"]["value"],
            removed["quantity"]["value"]] == ["3.0000", "4.0000", "2.0000"]  # fmt: skip
    assert len({first["item_id"], added["item_id"], removed["item_id"]}) == 3
    assert removed["geometry"]["mark"] == {"shape": "diamond", "colour": ""}
    assert [ln.item_id for ln in current_lines(sheet.bid).filter(sheet=sheet)] == [
        removed["item_id"]
    ]
    assert SupersededLine.objects.filter(line__bid=sheet.bid).count() == 2


def test_t5_page_offers_marks_round_deductions_and_cutouts(team: Team) -> None:
    sheet, client, url = _viewer(team)
    common = {"package": "MECH", "confidence": "Medium"}
    area = _post(client, url, {"tool": "Area", "geometry": {"outline": BOX},
                               "description": "SAMPLE floor", **common}).json()  # fmt: skip
    count = _post(client, url, {"tool": "Count", "geometry": {"marks": MARKS},
                                "description": "SAMPLE diffuser", **common}).json()  # fmt: skip
    from test_b35b_viewer import _url

    html = client.get(_url(sheet)).content.decode()
    for part in ('id="mark-shape"', '<option value="hexagon">Hexagon</option>', 'id="mark-colour"',
                 '<option value="">By tag</option>', 'id="remove-mark"', 'id="deduction-shape"',
                 f'class="cutout" data-item="{area["item_id"]}"',
                 "Add or remove marks"):  # fmt: skip
        assert part in html, part
    assert f'class="cutout" data-item="{count["item_id"]}"' not in html
