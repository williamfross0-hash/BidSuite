"""B34: sheet register, PDF analyzer and scale check (design 8.1 steps 3 and 4).

Done when: AT-T2 (scaled measuring disabled on a failed sheet) and AT-T14 (not-to-scale
detection). SAMPLE drawings are made by WeasyPrint in the test; nothing is real bid data.
"""

import base64
import hashlib
import io
from decimal import Decimal
from pathlib import Path

import pytest
import weasyprint  # type: ignore[import-untyped]
from PIL import Image
from test_b18a_steps import Team, _bid

from app.core.models import BidFile
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate
from app.takeoff import analyzer
from app.takeoff.contracts import Point, ScaleCheckInput, ScaledTool, ScaleResult, SheetKind
from app.takeoff.models import ScaleCheckChangeRefused, Sheet
from app.takeoff.register import (
    Lock,
    RegisterRefused,
    ScaledToolLocked,
    lock_reason,
    record_scale_check,
    register_file,
    require_scaled_tool,
)
from app.takeoff.scale import Checker, real_inches_per_paper_inch, written_length

TOLERANCE = Tracked(Decimal("0.02"), Marker.NONE, source_ref="SAMPLE intake")
SCALED = (ScaledTool.LENGTH, ScaledTool.AREA, ScaledTool.VOLUME)


def _pdf(pages: list[str]) -> bytes:
    """A SAMPLE vector drawing: each page is a bordered box (vector paths) holding lines of
    text (a text layer). A page given as "" is an image only (raster)."""
    png = io.BytesIO()
    Image.new("RGB", (40, 40), "gray").save(png, format="PNG")
    image = base64.b64encode(png.getvalue()).decode()
    body = []
    for page in pages:
        if page:
            lines = "".join(f"<p>{line}</p>" for line in page.split("\n"))
            body.append(f'<div style="border:2px solid black;break-after:page">{lines}</div>')
        else:
            src = f"data:image/png;base64,{image}"
            body.append(f'<div style="break-after:page"><img src="{src}"></div>')
    html = "<html><body>" + "".join(body) + "</body></html>"
    pdf: bytes = weasyprint.HTML(string=html).write_pdf()
    return pdf


def _stored(bid: Bid, name: str, data: bytes, team: Team, root: Path) -> BidFile:
    """A SAMPLE register row with its file stored as B13a stores it (<root>/<bid>/<sha>)."""
    sha = hashlib.sha256(data).hexdigest()
    folder = root / str(bid.bid_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / sha).write_bytes(data)
    return BidFile.objects.create(
        bid_ref=str(bid.bid_id), name=name, revision=1, sha256=sha, size=len(data),
        uploaded_by=str(team.manager.pk), path=f"{bid.bid_id}/{sha}",
    )  # fmt: skip


@pytest.fixture
def team(settings: object, tmp_path: Path) -> Team:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)  # type: ignore[attr-defined]
    return Team()


def _register(team: Team, pages: list[str], name: str = "SAMPLE_Mech_Plans.pdf") -> list[Sheet]:
    from django.conf import settings

    bid = _bid(team, "SAMPLE-B34")
    row = _stored(bid, name, _pdf(pages), team, Path(settings.BIDSUITE_FILES_ROOT))
    return register_file(bid, row, team.manager)


def _check(first: Point, second: Point, scale: str, written: str, **kw: object) -> ScaleCheckInput:
    values: dict[str, object] = {"metric": False, "tolerance": TOLERANCE, **kw}
    return ScaleCheckInput(first, second, scale, written, **values)  # type: ignore[arg-type]


P0 = Point(Decimal(100), Decimal(100))
PASSING = _check(P0, Point(Decimal(280), Decimal(100)), '1/4" = 1\'-0"', "10'-0\"")  # 180 pt
FAILING = _check(P0, Point(Decimal(300), Decimal(100)), '1/4" = 1\'-0"', "10'-0\"")  # 200 pt


COVER = "\n".join(
    [
        "ABBREVIATIONS",
        "NTS = NOT TO SCALE",
        "TYP = TYPICAL",
        "NOTE: PROTECT EXISTING PLANTS DURING WORK",
        'FIRST FLOOR PLAN SCALE: 1/4" = 1\'-0"',
    ]
)
DETAIL = "DETAIL 3 PIPE SUPPORT\nNTS"


@pytest.mark.django_db
def test_at_t14_not_to_scale_detection(team: Team) -> None:
    cover, detail = _register(team, [COVER, DETAIL])
    # "NTS = NOT TO SCALE" in an abbreviation list and "PLANTS" do not mark the sheet.
    assert not cover.not_to_scale and cover.not_to_scale_line == ""
    assert cover.scales_found == ['1/4" = 1\'-0"']
    # A note "NTS" does, and it locks the scaled tools even after a passing scale check.
    assert detail.not_to_scale and detail.not_to_scale_line == "NTS"
    record_scale_check(detail, PASSING, team.manager)
    record_scale_check(cover, PASSING, team.manager)
    for tool in SCALED:
        with pytest.raises(ScaledToolLocked, match="not to scale"):
            require_scaled_tool(detail, tool)
        require_scaled_tool(cover, tool)
    assert not Lock().scaled_tools_allowed(detail.pk)
    assert Lock().scaled_tools_allowed(cover.pk)


@pytest.mark.django_db
def test_at_t2_scale_failure(team: Team) -> None:
    (sheet,) = _register(team, [COVER])
    assert lock_reason(sheet) == "no scale check yet"
    passed = record_scale_check(sheet, PASSING, team.manager)
    assert passed.result == ScaleResult.PASS
    assert Lock().scaled_tools_allowed(sheet.pk)
    failed = record_scale_check(sheet, FAILING, team.manager)
    assert failed.result == ScaleResult.FAIL
    m: Tracked = getattr(failed, "measured_length")  # noqa: B009
    assert m.value == Decimal("11.1111")
    # Scaled measuring is disabled on the failed sheet.
    for tool in SCALED:
        with pytest.raises(ScaledToolLocked, match="scale check failed"):
            require_scaled_tool(sheet, tool)
    assert not Lock().scaled_tools_allowed(sheet.pk)
    with pytest.raises(ScaleCheckChangeRefused):
        failed.save()


def test_whole_words_and_abbreviation_lines() -> None:
    assert analyzer.find_not_to_scale("PLANTS\nCONSTANTS\nNTS = NOT TO SCALE") == ""
    assert analyzer.find_not_to_scale("SECTION A\nnot to  scale") == "not to  scale"
    assert analyzer.find_not_to_scale("SCALE: NTS") == "SCALE: NTS"
    assert analyzer.is_abbreviation_line("N.T.S. = NOT TO SCALE")


def test_scales_found_and_label() -> None:
    text = 'PLAN 1/8″ = 1′-0″\nSITE 1" = 20\'\nDETAIL 1:50\nPLAN 1/8" = 1\'-0"'
    assert analyzer.find_scales(text) == ('1/8" = 1\'-0"', "1\" = 20'", "1:50")
    assert analyzer.sheet_label("SAMPLE_Mech_Plans.pdf", 3) == "SAMPLE Mech Plans page 3"
    long = analyzer.sheet_label("SAMPLE_Building_Addition_Mechanical_and_Plumbing_Set.pdf", 1)
    assert long == "SAMPLE Building Addition Mechanical and… page 1"


def test_scale_arithmetic() -> None:
    assert real_inches_per_paper_inch('1 1/2" = 1\'-0"') == Decimal(8)
    assert real_inches_per_paper_inch("1:50") == Decimal(50)
    assert written_length("12'-6 1/2\"", metric=False) == Decimal(12) + Decimal("6.5") / 12
    assert written_length("3500 mm", metric=True) == Decimal("3.5")
    for value, metric in (("12'-6\"", True), ("3.5 m", False), ("", False), ("abc", False)):
        with pytest.raises(ValueError, match="unreadable written value"):
            written_length(value, metric)
    with pytest.raises(ValueError, match="unreadable scale"):
        real_inches_per_paper_inch("AS NOTED")
    # 3-4-5 triangle: 72 pt = 1 inch at 1" = 20' is 20 feet; Decimal throughout.
    diagonal = Point(P0.x + Decimal("43.2"), P0.y + Decimal("57.6"))
    out = Checker().check(_check(P0, diagonal, "1\" = 20'", "20'"))
    assert (out.measured.value, out.result) == (Decimal(20), ScaleResult.PASS)
    # Metric: 1:50, 3500 mm is 70 mm on paper = 198.4252 pt.
    end = Point(P0.x + Decimal("198.4252"), P0.y)
    in_mm = _check(P0, end, "1:50", "3500 mm", metric=True)
    assert Checker().check(in_mm).result == ScaleResult.PASS


def test_unknown_tolerance_refuses_the_check() -> None:
    entry = _check(P0, P0, "1:50", "10'", tolerance=Tracked.unknown("intake not answered"))
    with pytest.raises(ValueError, match="tolerance is Unknown"):
        Checker().check(entry)


@pytest.mark.django_db
def test_register_rows_and_refusals(team: Team) -> None:
    sheets = _register(team, [COVER, ""])
    assert [(s.page, s.kind, s.label) for s in sheets] == [
        (1, SheetKind.VECTOR, "SAMPLE Mech Plans page 1"),
        (2, SheetKind.RASTER, "SAMPLE Mech Plans page 2"),
    ]
    sheet_date: TrackedDate = getattr(sheets[0], "sheet_date")  # noqa: B009
    assert sheet_date.marker is Marker.UNKNOWN
    bid, row = sheets[0].bid, sheets[0].bid_file
    with pytest.raises(RegisterRefused, match="is registered"):
        register_file(bid, row, team.manager)
    other = _bid(team, "SAMPLE-B34-OTHER")
    with pytest.raises(RegisterRefused, match="is not a file of bid"):
        register_file(other, row, team.manager)
    from django.conf import settings

    root = Path(settings.BIDSUITE_FILES_ROOT)
    changed = _stored(bid, "SAMPLE_Changed.pdf", _pdf([DETAIL]), team, root)
    (root / changed.path).write_bytes(b"%PDF-1.7 SAMPLE changed")
    with pytest.raises(RegisterRefused, match="differs from the register"):
        register_file(bid, changed, team.manager)
    text = _stored(bid, "SAMPLE_Notes.txt", b"SAMPLE", team, root)
    with pytest.raises(RegisterRefused, match="not a PDF"):
        register_file(bid, text, team.manager)
    png = analyzer.render_png(root / sheets[0].bid_file.path, 1, 1)
    assert png.startswith(b"\x89PNG")
