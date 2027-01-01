"""T16g (design 8.9.5, BS-116): the tag beside a symbol and the legend sort the places a
symbol search finds. SAMPLE drawings only."""

from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b34_takeoff import _stored
from test_b34_takeoff import team as team
from test_b35b_viewer import _config, _url
from test_t16c_symbol_search import _api, _post

from app.takeoff import symbolmatch, symboltags
from app.takeoff.models import Sheet
from app.takeoff.register import register_file
from app.takeoff.symboltags import Text

ROUND = "0 0 16 16 re S 0 0 m 16 16 l S 0 16 m 16 0 l S"  # a 16-point box with a cross
TAGGED = {
    "VAV-1": [(100, 500), (300, 500), (100, 380), (420, 120)],
    "VAV-2": [(300, 380), (500, 380)],
    "VAV-1 \\(E\\)": [(500, 500)],
}
BARE = (300, 240)  # the same symbol, no tag
LEGEND = [(640, 540, "VAV-1", "SAMPLE BOX"), (640, 516, "VAV-2", "SAMPLE BOX")]


def _drawing() -> bytes:
    def at(x: float, y: float) -> str:
        return f"q 1 0 0 1 {x} {y} cm {ROUND} Q"

    def say(x: float, y: float, text: str) -> str:
        return f"BT /F1 8 Tf {x} {y} Td ({text}) Tj ET"

    parts = [at(*BARE), say(640, 566, "LEGEND"), say(30, 540, "SAMPLE NOTES TO THE LEFT")]
    for tag, spots in TAGGED.items():
        parts += [at(x, y) + " " + say(x + 20, y + 5, tag) for x, y in spots]
    for x, y, tag, words in LEGEND:
        parts += [at(x, y), say(x + 22, y + 5, f"{tag}  {words}")]
    body = "1 w\n" + "\n".join(parts)
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 792 612] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, at_ = b"%PDF-1.4\n", []
    for number, text in enumerate(objects, 1):
        at_.append(len(out))
        out += f"{number} 0 obj\n{text}\nendobj\n".encode()
    rows = "".join(f"{n:010d} 00000 n \n" for n in at_)
    tail = f"xref\n0 6\n0000000000 65535 f \n{rows}trailer\n<< /Size 6 /Root 1 0 R >>\n"
    return out + f"{tail}startxref\n{len(out)}\n%%EOF\n".encode()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("box", "tag"),
    [
        ([[98, 498], [118, 518]], "VAV-1"),  # the symbol alone
        ([[98, 498], [146, 518]], "VAV-1"),  # with its tag in the box
        ([[638, 514], [658, 534]], "VAV-2"),  # boxed in the legend
    ],
)
def test_bs116_places_are_sorted_by_tag_and_the_legend_is_set_apart(
    team: Team, django_capture_on_commit_callbacks: Any, box: Any, tag: str
) -> None:
    bid = _bid(team, "SAMPLE-T16G")
    row = _stored(bid, "SAMPLE.pdf", _drawing(), team, Path(settings.BIDSUITE_FILES_ROOT))
    sheet: Sheet = register_file(bid, row, team.manager)[0]
    client = _client(team.estimator, team.estimator_secret)
    html = client.get(_url(sheet)).content.decode()
    assert 'id="symbol-tags"' in html and _config(html)["symbol_searches"] == []
    with django_capture_on_commit_callbacks(execute=True):
        asked = _post(client, _api(sheet), {"box": box}).json()["searches"][0]["id"]
    got = client.get(_api(sheet), {"search": asked}).json()
    assert (got["status"], got["tag"]) == ("Done", tag), got["note"]
    good = [m for m in got["matches"] if float(m["alike"]) >= 0.8]
    groups = Counter("legend" if m["in_legend"] else m["tag"] for m in good)
    assert groups == {"VAV-1": 4, "VAV-2": 2, "VAV-1 (E)": 1, "": 1, "legend": 2}


def test_bs116_lettering_inside_a_symbol_stays_part_of_it() -> None:
    import numpy as np  # noqa: PLC0415

    grey = np.full((100, 200), 255, np.uint8)
    grey[20:61, 20:61] = 255
    grey[20, 20:61] = grey[60, 20:61] = grey[20:61, 20] = grey[20:61, 60] = 0  # a box
    grey[35:45, 30:50] = 0  # lettering in it
    grey[35:45, 70:110] = 0  # its tag, beside it
    page = symbolmatch.Page(grey, 0.0, 100.0, 1.0)
    words: list[tuple[float, ...]] = [(30, 55, 50, 65), (70, 55, 110, 65)]
    box = symbolmatch.without_tag(page, (15, 35, 115, 85), words)
    assert box == pytest.approx((20, 39, 61, 80), abs=1)
    only = symbolmatch.without_tag(page, (68, 50, 112, 70), words)
    assert only == (68, 50, 112, 70)  # a symbol that is lettering itself


def test_bs116_what_is_a_tag() -> None:
    def tags(*texts: str) -> list[str]:
        spaced = [Text(t, (n * 30.0, 0, n * 30.0 + 26, 8)) for n, t in enumerate(texts)]
        return [t.text for t in symboltags.tags(spaced)]

    assert tags("VAV-1", "EF2A", "CD-1", "AHU-10.") == ["VAV-1", "EF2A", "CD-1", "AHU-10"]
    assert tags("12X12", "400", "CFM", "SEE", "1/8", "Vav-1", "(E)") == []
    assert tags("VAV-1", "(E)", "VAV-2") == ["VAV-1 (E)", "VAV-2"]


def test_bs116_one_tag_goes_to_one_place() -> None:
    near, far = (0.0, 0.0, 10.0, 10.0), (0.0, 14.0, 10.0, 24.0)
    tag = Text("CD-1", (12, 2, 30, 9))
    assert symboltags.beside([far, near], [tag], None) == ["", "CD-1"]
    assert symboltags.beside([(200.0, 0.0, 210.0, 10.0)], [tag], None) == [""]
