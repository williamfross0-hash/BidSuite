"""T16c (design 8.9.5): box one symbol and find the others like it. SAMPLE drawings only."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b34_takeoff import _stored
from test_b34_takeoff import team as team
from test_b35b_viewer import _config, _package, _url

from app.estimating.models import Bid
from app.takeoff import symbolmatch
from app.takeoff.models import DetailLine, Measurement, Sheet, SymbolMatch, SymbolSearch
from app.takeoff.register import register_file

# A SAMPLE valve: a bow tie in a 20 x 12 point box, with a stem on one side of its middle.
VALVE = "0 0 m 0 12 l 20 0 l 20 12 l h S 10 6 m 10 16 l S"
UPRIGHT = [(100, 100), (300, 100), (500, 420)]
TURNED = [(200, 300), (420, 220)]  # a quarter turn


def _drawing(extra: str = "", rotate: int = 0, crop: str = "") -> bytes:
    """One page 792 x 612: valves, a box with a cross (not a valve), and pipe lines."""
    parts = [f"q 1 0 0 1 {x} {y} cm {VALVE} Q" for x, y in UPRIGHT]
    parts += [f"q 0 1 -1 0 {x} {y} cm {VALVE} Q" for x, y in TURNED]
    parts.append("600 100 30 30 re S 600 100 m 630 130 l S 600 130 m 630 100 l S")
    parts.append("50 50 m 700 50 l S 50 50 m 50 550 l S")
    body = "1 w\n" + "\n".join(parts) + "\n" + extra
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 792 612] {crop} /Rotate {rotate} "
        "/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, at = b"%PDF-1.4\n", []
    for number, text in enumerate(objects, 1):
        at.append(len(out))
        out += f"{number} 0 obj\n{text}\nendobj\n".encode()
    start = len(out)
    rows = "".join(f"{n:010d} 00000 n \n" for n in at)
    out += f"xref\n0 6\n0000000000 65535 f \n{rows}trailer\n<< /Size 6 /Root 1 0 R >>\n".encode()
    return out + f"startxref\n{start}\n%%EOF\n".encode()


BOX = (98.0, 98.0, 122.0, 118.0)  # around the first valve


def _search(path: Path, *, turned: bool) -> list[symbolmatch.Place]:
    page = symbolmatch.draw(path, 1, symbolmatch.scale_for(path, 1))
    return symbolmatch.find(page, symbolmatch.cut(page, BOX), turned=turned)[0]


def _near(places: list[symbolmatch.Place], spots: list[tuple[float, float]]) -> bool:
    return len(places) == len(spots) and all(
        any(abs(p.x - x) < 0.7 and abs(p.y - y) < 0.7 for p in places) for x, y in spots
    )


@pytest.mark.parametrize("rotate", [0, 90, 270])
@pytest.mark.parametrize("crop", ["", "/CropBox [20 30 760 600]"])
def test_t16c_finds_every_copy_and_nothing_else(tmp_path: Path, rotate: int, crop: str) -> None:
    """The centres are PDF points, on a page that is turned or cut to a crop box as well."""
    path = tmp_path / "SAMPLE.pdf"
    path.write_bytes(_drawing(rotate=rotate, crop=crop))
    upright = [(x + 10.0, y + 8.0) for x, y in UPRIGHT]
    turned = [(x - 8.0, y + 10.0) for x, y in TURNED]
    good = [p for p in _search(path, turned=False) if p.alike >= 0.8]
    assert _near(good, upright) and min(p.alike for p in good) > 0.9
    every = [p for p in _search(path, turned=True) if p.alike >= 0.8]
    assert _near(every, upright + turned)
    assert {p.turn for p in every} == {0, 90}


def test_t16c_a_box_with_no_symbol_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "SAMPLE.pdf"
    path.write_bytes(_drawing())
    page = symbolmatch.draw(path, 1, 2)
    with pytest.raises(symbolmatch.SymbolRefused, match="empty"):
        symbolmatch.cut(page, (400, 500, 440, 540))
    with pytest.raises(symbolmatch.SymbolRefused, match="line or a dot"):
        symbolmatch.cut(page, (400, 45, 440, 55))


def _sheet(team: Team, extra: str = "") -> Sheet:
    bid = Bid.objects.filter(bid_no="SAMPLE-T16C").first() or _bid(team, "SAMPLE-T16C")
    name = f"SAMPLE_{Sheet.objects.filter(bid=bid).count()}_valves.pdf"
    row = _stored(bid, name, _drawing(extra), team, Path(settings.BIDSUITE_FILES_ROOT))
    return register_file(bid, row, team.manager)[0]


def _api(sheet: Sheet) -> str:
    return reverse("takeoff_sheet_symbols", args=[sheet.bid_id, sheet.pk])


def _post(client: Client, url: str, body: object) -> Any:
    return client.post(url, json.dumps(body), content_type="application/json")


CORNERS = [[BOX[0], BOX[1]], [BOX[2], BOX[3]]]


@pytest.mark.django_db
def test_t16c_matches_are_a_proposal_until_the_count_is_saved(
    team: Team, django_capture_on_commit_callbacks: Any
) -> None:
    here, other = _sheet(team), _sheet(team, "1 w 650 300 m 700 300 l S")
    _package(team, here, "MECH", "SAMPLE mechanical")
    client = _client(team.estimator, team.estimator_secret)
    html = client.get(_url(here)).content.decode()
    assert 'id="symbol-pick"' in html and _config(html)["symbols_url"] == _api(here)
    with django_capture_on_commit_callbacks(execute=True):  # the worker's task, run at once
        asked = _post(client, _api(here), {"box": CORNERS, "sheets": [here.pk, other.pk]})
    assert asked.status_code == 201, asked.content.decode()
    assert [s["sheet"] for s in asked.json()["searches"]] == [here.pk, other.pk]
    assert Measurement.objects.count() == 0 and DetailLine.objects.count() == 0
    mine = client.get(_api(here), {"search": asked.json()["searches"][0]["id"]}).json()
    assert mine["status"] == "Done"
    good = [m for m in mine["matches"] if Decimal(m["alike"]) >= Decimal("0.8")]
    assert len(good) == 5
    assert len(client.get(_api(other)).json()["searches"]) == 1  # waiting on the other sheet

    marks = [[m["x"], m["y"]] for m in good[:4]] + [["640", "400"]]  # one off, one added
    body = {"tool": "Count", "geometry": {"marks": marks}, "package": "MECH", "tag": "V-1",
            "description": "SAMPLE valve", "confidence": "High",
            "symbol_search": mine["id"]}  # fmt: skip
    measure = reverse("takeoff_sheet_measurements", args=[here.bid_id, here.pk])
    saved = _post(client, measure, body)
    assert saved.status_code == 201, saved.content.decode()
    search = SymbolSearch.objects.get(pk=mine["id"])
    assert search.measurement is not None and len(search.measurement.geometry["marks"]) == 5
    answers = list(search.matches.values_list("decision", flat=True))
    assert answers.count("Accepted") == 4 and "Pending" not in answers
    assert {m.decided_by_id for m in search.matches.all()} == {team.estimator.pk}
    assert client.get(_api(here)).json()["searches"] == []  # nothing left to check here
    again = _post(client, measure, body)
    assert again.status_code == 400 and "already saved" in again.json()["error"]
    assert Measurement.objects.count() == 1  # and the second count was not kept


@pytest.mark.django_db
def test_t16c_refusals(team: Team, django_capture_on_commit_callbacks: Any) -> None:
    sheet = _sheet(team)
    client = _client(team.estimator, team.estimator_secret)
    for box in (None, [[1, 1]], [[1, 1], ["x", 2]], [[1, 1], [2, 2]], [["NaN", 1], [90, 90]]):
        assert _post(client, _api(sheet), {"box": box}).status_code == 400
    wrong = _post(client, _api(sheet), {"box": CORNERS, "sheets": [sheet.pk, 999999]})
    assert wrong.status_code == 400 and "sheets of this bid" in wrong.json()["error"]
    assert SymbolSearch.objects.count() == 0
    with django_capture_on_commit_callbacks(execute=True):
        empty = _post(client, _api(sheet), {"box": [[400, 500], [440, 540]]})
    failed = client.get(_api(sheet), {"search": empty.json()["searches"][0]["id"]}).json()
    assert failed["status"] == "Failed" and "box is empty" in failed["note"]
    assert SymbolMatch.objects.count() == 0
    assert client.get(_api(sheet), {"search": "x"}).status_code == 400
    outsider = _client(team.admin, team.admin_secret)
    assert outsider.get(_api(sheet)).status_code == 403
