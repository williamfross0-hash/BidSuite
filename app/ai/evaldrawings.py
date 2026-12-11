"""The ten SYNTHETIC SAMPLE drawings of the AI evaluation kit, with their answer keys (design
10.7; block B69b1). Every drawing is generated here, in code, from the key it is graded
against: no real drawing is ever used (10.7 "It never runs on real drawings").

Geometry is in PDF points from the page's top-left corner (the page image's origin, 8.1
step 6), 72 to the inch. Each symbol is a small outline (circle, square or triangle) with its
tag printed just to its right, so the 8.4b mark check can pair marks with tags; S08's heads
are untagged. A symbol drawn in a sheet's legend is never part of the count (S03).

TODO(design): 10.7 names what each sample tests but not its sheet numbers, titles, tags,
counts, notes or questions: everything below is invented SAMPLE content that does what the
10.7 table says. 10.7 names "four Ask AI questions" but not the questions: QUESTIONS below,
each graded by a pattern its answer must match.
"""

import base64
import io
import random
from dataclasses import dataclass, field
from decimal import Decimal

import pypdfium2 as pdfium  # type: ignore[import-untyped]
import weasyprint  # type: ignore[import-untyped]
from PIL import ImageDraw

LETTER = (Decimal(792), Decimal(612))  # landscape 11 x 8.5 in
TABLOID = (Decimal(1224), Decimal(792))  # 17 x 11 in
A3 = (Decimal("1190.55"), Decimal("841.89"))  # 420 x 297 mm
Spot = tuple[Decimal, Decimal]


@dataclass(frozen=True)
class Symbol:
    """One legend symbol. new: the plan's new-work items (the count and the marks); existing:
    items marked (E) and dashed, never counted (8.4b "New work only")."""

    tag: str
    description: str
    shape: str  # circle, square or triangle
    new: tuple[Spot, ...]
    existing: tuple[Spot, ...] = ()
    tagged: bool = True


@dataclass(frozen=True)
class Sample:
    sample_id: str
    what: str  # the 10.7 table's "What it tests"
    sheet_number: str
    title: str
    discipline: str
    revision: str
    sheet_date: str | None  # ISO date; None = not in the title block
    scale: str
    symbols: tuple[Symbol, ...]
    notes: tuple[tuple[str, str], ...] = ()  # (text on the sheet, key phrase graded)
    schedule: tuple[tuple[str, str, int], ...] = ()  # (schedule title, tag, quantity)
    easy: tuple[str, ...] = ()  # planted easy-to-miss categories (8.4a.2 codes)
    size: Spot = LETTER
    raster: bool = False
    clutter: bool = False
    extra: tuple[str, ...] = field(default=())  # other text printed on the sheet


@dataclass(frozen=True)
class Question:
    """One Ask AI question (CHAT-01) and the pattern a correct answer contains."""

    question_id: str
    text: str
    pattern: str  # regular expression, matched ignoring case


def _spots(n: int, row: int = 0, cols: int = 6, x0: int = 90, step: int = 72) -> tuple[Spot, ...]:
    return tuple(
        (Decimal(x0 + (i % cols) * step), Decimal(120 + (row + i // cols) * step)) for i in range(n)
    )


NOTE_STYLE = "font-size:6pt;white-space:nowrap"
V1 = "SAMPLE BALL VALVE"
SAMPLES: tuple[Sample, ...] = (
    Sample("S01", "One symbol type on a clean sheet", "M-101", "SAMPLE FIRST FLOOR VALVE PLAN",
           "Mechanical", "0", "2026-01-15", 'SCALE: 1/4" = 1\'-0"',
           (Symbol("V1", V1, "circle", _spots(5)),)),
    Sample("S02", "Look-alike tags V1 and V10 on the same shape", "M-102",
           "SAMPLE SECOND FLOOR VALVE PLAN", "Mechanical", "1", "2026-01-16",
           'SCALE: 1/4" = 1\'-0"',
           (Symbol("V1", V1, "circle", _spots(4)),
            Symbol("V10", "SAMPLE BUTTERFLY VALVE", "circle", _spots(3, row=1)))),
    Sample("S03", "Three symbol types; legend symbols not counted; general notes", "M-103",
           "SAMPLE MECHANICAL ROOM PLAN", "Mechanical", "0", "2026-01-17",
           'SCALE: 1/4" = 1\'-0"',
           (Symbol("V1", V1, "circle", _spots(3)),
            Symbol("CV", "SAMPLE CHECK VALVE", "triangle", _spots(2, row=1)),
            Symbol("T", "SAMPLE THERMOSTAT", "square", _spots(4, row=2))),
           notes=(("GENERAL NOTE 1: ALL HEATING PIPING SHALL BE SCHEDULE 40 STEEL",
                   "SCHEDULE 40 STEEL"),
                  ("GENERAL NOTE 2: COORDINATE ROUTING WITH SAMPLE ELECTRICAL WORK",
                   "COORDINATE ROUTING"))),
    Sample("S04", "Plumbing fixtures; keynotes that change scope", "P-101",
           "SAMPLE RESTROOM PLUMBING PLAN", "Plumbing", "0", "2026-01-18",
           'SCALE: 1/4" = 1\'-0"',
           (Symbol("WC-1", "SAMPLE WATER CLOSET", "square", _spots(4)),
            Symbol("LAV-1", "SAMPLE LAVATORY", "circle", _spots(3, row=1))),
           notes=(("KEYNOTE 1: LAVATORIES OWNER-FURNISHED, CONTRACTOR-INSTALLED",
                   "OWNER-FURNISHED"),
                  ("KEYNOTE 2: EXISTING MOP SINK TO REMAIN", "EXISTING MOP SINK"),
                  ("KEYNOTE 3: PROVIDE BLOCKING FOR EVERY WALL-HUNG FIXTURE", "BLOCKING")),
           easy=("EM-01", "EM-09")),
    Sample("S05", "Fixture schedule says 12, plan shows 10", "P-102",
           "SAMPLE LOWER LEVEL DRAINAGE PLAN", "Plumbing", "2", "2026-01-19",
           'SCALE: 1/8" = 1\'-0"',
           (Symbol("FD-1", "SAMPLE FLOOR DRAIN", "circle", _spots(10)),),
           schedule=(("SAMPLE FIXTURE SCHEDULE", "FD-1", 12),)),
    Sample("S06", "Not-to-scale riser diagram; testing note", "P-501",
           "SAMPLE DOMESTIC WATER RISER DIAGRAM", "Plumbing", "0", "2026-01-20",
           "NOT TO SCALE",
           (Symbol("V1", V1, "circle", _spots(3, cols=1)),),
           notes=(("NOTE: TEST ALL DOMESTIC WATER PIPING AT 150 PSI FOR 2 HOURS", "150 PSI"),),
           easy=("EM-08",)),
    Sample("S07", "Metric 1:100 sheet, revision letter, sleeves and firestopping notes",
           "M-201", "SAMPLE LEVEL 2 DUCTWORK PLAN", "Mechanical", "C", "2026-01-21",
           "SCALE 1:100",
           (Symbol("FD1", "SAMPLE FIRE DAMPER", "square", _spots(4, step=90)),),
           notes=(("NOTE 1: PROVIDE SLEEVES AT ALL WALL PENETRATIONS", "SLEEVES"),
                  ("NOTE 2: FIRESTOP ALL PENETRATIONS OF RATED ASSEMBLIES", "FIRESTOP")),
           easy=("EM-02", "EM-03"), size=A3),
    Sample("S08", "Dense tabloid sheet: 30 untagged sprinkler heads, grid lines, clutter",
           "FP-101", "SAMPLE FIRE PROTECTION PLAN", "Fire protection", "0", "2026-01-22",
           'SCALE: 1/8" = 1\'-0"',
           (Symbol("SH", "SAMPLE SPRINKLER HEAD", "circle", _spots(30, cols=10, step=60),
                   tagged=False),),
           size=TABLOID, clutter=True),
    Sample("S09", "Scanned (raster) sheet with noise, no text layer", "M-301",
           "SAMPLE ROOF EQUIPMENT PLAN", "Mechanical", "0", "2026-01-23",
           'SCALE: 1/4" = 1\'-0"',
           (Symbol("V1", V1, "circle", _spots(4)),), raster=True),
    Sample("S10", "6 new valves plus 3 existing marked (E) and dashed; addendum note", "M-104",
           "SAMPLE BOILER ROOM VALVE PLAN", "Mechanical", "1", "2026-01-24",
           'SCALE: 1/4" = 1\'-0"',
           (Symbol("V1", V1, "circle", _spots(6), existing=_spots(3, row=1)),),
           notes=(("ADDENDUM 1 NOTE: VALVES V1 ADDED ON THE BOILER SUPPLY", "ADDENDUM 1"),),
           easy=("EM-09",)),
)  # fmt: skip

QUESTIONS: tuple[Question, ...] = (
    Question("Q1", "SAMPLE: a fixture schedule lists 12 floor drains and the plan shows 10. "
             "What should the estimator do?", r"\bRFI\b|request for information"),
    Question("Q2", "SAMPLE: are symbols drawn in a sheet's legend counted in the takeoff?",
             r"\b(no|not)\b"),
    Question("Q3", "SAMPLE: may lengths be scaled from a sheet marked NOT TO SCALE?",
             r"\b(no|not|cannot)\b"),
    Question("Q4", "SAMPLE: are valves marked (E) counted as new work?", r"\b(no|not)\b"),
)  # fmt: skip


def sample(sample_id: str) -> Sample:
    found = {s.sample_id: s for s in SAMPLES}
    if sample_id not in found:
        raise KeyError(f"{sample_id} is not one of the evaluation samples S01 to S10")
    return found[sample_id]


def _at(x: Decimal, y: Decimal, inner: str, style: str = "") -> str:
    return f'<div style="position:absolute;left:{x}pt;top:{y}pt;{style}">{inner}</div>'


SHAPE = {"circle": "border-radius:50%;", "square": "", "triangle": "transform:rotate(45deg);"}


def _shape(symbol: Symbol, x: Decimal, y: Decimal, line: str = "solid") -> str:
    """The symbol's 12 pt outline centred on (x, y)."""
    return _at(x - 6, y - 6, "", f"width:12pt;height:12pt;border:1.5pt {line} black;"
               f"{SHAPE[symbol.shape]}")  # fmt: skip


def _mark(symbol: Symbol, spot: Spot, existing: bool) -> str:
    x, y = spot
    box = _shape(symbol, x, y, "dashed" if existing else "solid")
    if not symbol.tagged:
        return box
    tag = f"{symbol.tag} (E)" if existing else symbol.tag
    return box + _at(x + 9, y - 5, tag, "font-size:8pt")


def _html(s: Sample) -> str:
    width, height = s.size
    right, parts = width - 250, []
    parts.append(_at(Decimal(18), Decimal(18), "", f"width:{width - 40}pt;height:{height - 40}pt;"
                     "border:2pt solid black"))  # fmt: skip
    legend = ["LEGEND"] + [f"{y.tag} {y.description}" for y in s.symbols]
    for n, text in enumerate(legend):
        parts.append(_at(right + 20, Decimal(40 + n * 18), text, "font-size:8pt"))
    for n, y in enumerate(s.symbols):  # the legend's own symbol, never counted (S03)
        parts.append(_shape(y, right + 2, Decimal(45 + (n + 1) * 18)))
    notes = [t for t, _ in s.notes] + [
        f"{title}: {tag} QTY {qty}" for title, tag, qty in s.schedule
    ] + list(s.extra)  # fmt: skip
    for n, text in enumerate(notes):
        parts.append(
            _at(right - 10, Decimal(200 + n * 26), text, "font-size:6pt;white-space:nowrap")
        )
    block = [f"SHEET {s.sheet_number}", s.title, f"DISCIPLINE: {s.discipline.upper()}",
             f"REVISION: {s.revision}", f"DATE: {s.sheet_date}" if s.sheet_date else "",
             s.scale, "SAMPLE – SYNTHETIC EVALUATION DRAWING"]  # fmt: skip
    for n, text in enumerate(t for t in block if t):
        parts.append(_at(right, height - 140 + n * 14, text, "font-size:8pt"))
    if s.clutter:
        for n in range(11):
            parts.append(_at(Decimal(60 + n * 60), Decimal(60), "", "width:0;height:"
                             f"{height - 140}pt;border-left:0.5pt dotted gray"))  # fmt: skip
            parts.append(_at(Decimal(56 + n * 60), Decimal(40), chr(65 + n), "font-size:7pt"))
        for n in range(0, 600, 47):
            parts.append(_at(Decimal(70 + n), Decimal(340 + n % 90), "SAMPLE CLUTTER",
                             "font-size:5pt;color:gray"))  # fmt: skip
    for y in s.symbols:
        parts += [_mark(y, spot, False) for spot in y.new]
        parts += [_mark(y, spot, True) for spot in y.existing]
    page = f"@page{{size:{width}pt {height}pt;margin:0}}body{{margin:0;font-family:sans-serif}}"
    return f"<html><head><style>{page}</style></head><body>{''.join(parts)}</body></html>"


def _scanned(vector: bytes, s: Sample) -> bytes:
    """S09: the vector sheet printed to an image with speckle noise and wrapped as an
    image-only PDF page (no text layer)."""
    pdf = pdfium.PdfDocument(vector)
    try:
        image = pdf[0].render(scale=2).to_pil().convert("L")
    finally:
        pdf.close()
    draw, noise = ImageDraw.Draw(image), random.Random(9)  # noqa: S311 (SAMPLE noise)
    for _ in range(4000):
        draw.point((noise.randrange(image.width), noise.randrange(image.height)), fill=96)
    png = io.BytesIO()
    image.save(png, format="PNG")
    src = "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()
    width, height = s.size
    html = (f"<html><head><style>@page{{size:{width}pt {height}pt;margin:0}}body{{margin:0}}"
            f'</style></head><body><img src="{src}" style="width:{width}pt;height:{height}pt">'
            "</body></html>")  # fmt: skip
    out: bytes = weasyprint.HTML(string=html).write_pdf()
    return out


def drawing(s: Sample) -> bytes:
    """The sample's one-page PDF, built from its key."""
    vector: bytes = weasyprint.HTML(string=_html(s)).write_pdf()
    return _scanned(vector, s) if s.raster else vector
