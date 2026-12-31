"""T16d (design 8.9.5, 8.3c): a revised sheet lined up with the earlier one, and what is drawn
differently listed as proposals. SAMPLE drawings only."""

import json
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b34_takeoff import _stored
from test_b34_takeoff import team as team
from test_b35b_viewer import _config, _url

from app.estimating.models import Bid
from app.takeoff import comparing, linecompare
from app.takeoff.aids import mark_revision
from app.takeoff.models import DetailLine, Sheet, SheetChange, SheetComparison
from app.takeoff.register import register_file

PLAN = (
    "1 w 100 100 900 500 re S 400 100 m 400 600 l S 700 100 m 700 600 l S 400 350 m 1000 350 l S "
    "BT /F1 14 Tf 150 500 Td (OFFICE 101) Tj ET BT /F1 14 Tf 450 500 Td (LAB 102) Tj ET "
    "BT /F1 14 Tf 760 200 Td (STORAGE 104) Tj ET 1060 60 140 90 re S 180 200 60 40 re S "
    "180 200 m 240 240 l S "
)
OLD = PLAN + "500 400 50 30 re S"
NEW = PLAN + "800 420 70 40 re S 150 300 m 380 300 l S"
# What changed, in the plan's own points: a box and a run added, a box removed.
WANTED = {"Added": [(799, 419, 871, 461), (150, 299, 380, 301)], "Removed": [(499, 399, 551, 431)]}


def _drawing(body: str, width: int = 1224, height: int = 792) -> bytes:
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, at = b"%PDF-1.4\n", []
    for number, text in enumerate(objects, 1):
        at.append(len(out))
        out += f"{number} 0 obj\n{text}\nendobj\n".encode()
    rows = "".join(f"{n:010d} 00000 n \n" for n in at)
    tail = f"xref\n0 6\n0000000000 65535 f \n{rows}trailer\n<< /Size 6 /Root 1 0 R >>\n"
    return out + f"{tail}startxref\n{len(out)}\n%%EOF\n".encode()


def _compare(tmp_path: Path, old: bytes, new: bytes) -> tuple[str, linecompare.Matrix, Any]:
    (tmp_path / "a.pdf").write_bytes(old)
    (tmp_path / "b.pdf").write_bytes(new)
    before, after = linecompare.drawn((tmp_path / "a.pdf", 1), (tmp_path / "b.pdf", 1))
    matrix, how = linecompare.line_up(before, after)
    return how, matrix, linecompare.differences(before, after, matrix)


@pytest.mark.parametrize(
    ("place", "size", "how"),
    [
        ((1, 0, 0, 1, 0, 0), (1224, 792), "Same place"),
        ((1, 0, 0, 1, 30, -18), (1224, 792), "Moved to fit"),
        ((0.5, 0, 0, 0.5, 0, 0), (612, 396), "Moved to fit"),
        ((0.99985, 0.01745, -0.01745, 0.99985, 10, 5), (1224, 792), "Moved to fit"),
        ((0, 1, -1, 0, 792, 0), (792, 1224), "Moved to fit"),
    ],
)
def test_t16d_lines_up_and_finds_only_the_changes(
    tmp_path: Path, place: tuple[float, ...], size: tuple[int, int], how: str
) -> None:
    """The same place, moved, half size, turned one degree, and turned a quarter."""
    laid = f"q {' '.join(map(str, place))} cm {NEW} Q"
    said, matrix, (found, more) = _compare(tmp_path, _drawing(OLD), _drawing(laid, *size))
    assert said == how and not more
    assert matrix == pytest.approx(place, abs=0.7)
    a, b, c, d, e, f = place
    wanted = []
    for kind, boxes in WANTED.items():
        for x0, y0, x1, y1 in boxes:
            spots = [
                (a * x + c * y + e, b * x + d * y + f)
                for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
            ]
            xs, ys = [p[0] for p in spots], [p[1] for p in spots]
            wanted.append((kind, (min(xs), min(ys), max(xs), max(ys))))
    assert len(found) == len(wanted)
    for kind, box in wanted:
        assert any(x.kind == kind and x.box == pytest.approx(box, abs=3) for x in found), kind


def test_t16d_the_same_drawing_has_no_changes_and_another_one_is_refused(tmp_path: Path) -> None:
    _how, _matrix, (found, _more) = _compare(tmp_path, _drawing(OLD), _drawing(OLD))
    assert found == []
    other = " ".join(
        f"{i * 37 % 1100} {i * 91 % 700} m {i * 53 % 1100} {i * 17 % 700} l S" for i in range(60)
    )
    with pytest.raises(linecompare.NotLinedUp, match="two points"):
        _compare(tmp_path, _drawing(OLD), _drawing("1 w " + other))


def test_t16d_two_points_line_the_sheets_up() -> None:
    pairs = [[[100, 100], [130, 82]], [[1000, 600], [1030, 582]]]
    assert linecompare.two_points(pairs) == pytest.approx((1, 0, 0, 1, 30, -18))
    half = [[[100, 100], [50, 50]], [[1000, 100], [500, 50]]]
    assert linecompare.two_points(half) == pytest.approx((0.5, 0, 0, 0.5, 0, 0))


def _sheet(team: Team, body: str) -> Sheet:
    bid = Bid.objects.filter(bid_no="SAMPLE-T16D").first() or _bid(team, "SAMPLE-T16D")
    name = f"SAMPLE_{Sheet.objects.filter(bid=bid).count()}_plan.pdf"
    row = _stored(bid, name, _drawing(body), team, Path(settings.BIDSUITE_FILES_ROOT))
    return register_file(bid, row, team.manager)[0]


@pytest.mark.django_db
def test_t16d_a_revision_is_compared_and_every_change_is_a_proposal(
    team: Team, django_capture_on_commit_callbacks: Any
) -> None:
    moved = f"q 1 0 0 1 30 -18 cm {NEW} BT /F1 14 Tf 150 440 Td (SAMPLE NEW NOTE) Tj ET Q"
    old, new = _sheet(team, OLD), _sheet(team, moved)
    with django_capture_on_commit_callbacks(execute=True):  # the worker's task, run at once
        mark_revision(old, new, "SAMPLE-R2", by=team.manager)
    done = SheetComparison.objects.get(new_sheet=new)
    assert (done.status, done.how) == ("Done", "Moved to fit")
    rows = SheetChange.objects.filter(new_sheet=new)
    lines = rows.filter(source="Lines")
    assert sorted(lines.values_list("kind", flat=True)) == ["Added", "Added", "Removed"]
    assert rows.filter(source="Text").count() == 1  # the new note is not listed twice
    assert set(rows.values_list("status", flat=True)) == {"Proposed"}
    assert DetailLine.objects.count() == 0

    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("takeoff_sheet_changes", args=[new.bid_id, new.pk]))
    text = page.content.decode()
    assert text.count("Drawing comparison") == 3 and "moved to fit this one" in text
    shown = _config(client.get(_url(new)).content.decode())["earlier"]
    assert shown["compared"]["matrix"][4] == pytest.approx(30, abs=0.7)
    assert len(shown["compared"]["changes"]) == 4

    first = lines.order_by("row_no").first()
    assert first is not None
    decided = client.post(page.request["PATH_INFO"], {"action": "accept", "row": first.pk})
    assert decided.status_code == 302
    pairs = [[[100, 100], [130, 82]], [[1000, 600], [1030, 582]]]
    with django_capture_on_commit_callbacks(execute=True):
        again = client.post(
            shown["compare_url"], json.dumps({"pairs": pairs}), content_type="application/json"
        )
    assert again.status_code == 201, again.content.decode()
    newest = comparing.latest(new)
    assert newest is not None and (newest.status, newest.how) == ("Done", "Two points")
    states = list(lines.order_by("row_no").values_list("status", flat=True))
    assert states.count("Accepted") == 1 and states.count("Dismissed") == 2
    assert states.count("Proposed") == 3
    assert rows.filter(source="Text", status="Proposed").count() == 1  # text rows are kept


@pytest.mark.django_db
def test_t16d_refusals(team: Team) -> None:
    old, new = _sheet(team, OLD), _sheet(team, NEW)
    client = _client(team.estimator, team.estimator_secret)

    def post(sheet: Sheet, body: object) -> Any:
        url = reverse("takeoff_sheet_comparison", args=[sheet.bid_id, sheet.pk])
        return client.post(url, json.dumps(body), content_type="application/json")

    assert "not the revision" in post(new, {}).json()["error"]
    mark_revision(old, new, "SAMPLE-R2", by=team.manager)
    for pairs in ([], [[1, 2]], [[[1, 1], [1, 1]], [[2, 2], [2, 2]]], [[["x", 1], [1, 1]]] * 2):
        assert post(new, {"pairs": pairs}).status_code == 400
    assert SheetComparison.objects.count() == 1  # the one the revision asked for
    with pytest.raises(comparing.CompareRefused, match="Only the Estimator"):
        comparing.ask_again(new, by=team.outsider)
    outsider = _client(team.outsider, team.outsider_secret)
    url = reverse("takeoff_sheet_comparison", args=[new.bid_id, new.pk])
    assert outsider.post(url, "{}", content_type="application/json").status_code in (400, 403, 404)
    assert SheetComparison.objects.count() == 1
