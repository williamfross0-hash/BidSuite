"""PDF analyzer for the sheet register (design 8.1 step 3; B34).

Per page: text layer and vector paths (vector or raster), scales found in the text,
not-to-scale notes and the file-name label. Pages are read with pypdfium2 (CLAUDE.md 3).

8.1 step 3 rules coded here:
- "NTS" and "not to scale" count only as whole words ("PLANTS" does not count);
- lines that define abbreviations (for example "NTS = NOT TO SCALE") are skipped;
- a sheet whose number is not known is labelled with its file name and page, underscores
  shown as spaces, long names cut at a word with "…".

TODO(design): 8.1 shows one abbreviation layout ("NTS = NOT TO SCALE"); a list laid out in
two columns without "=" is not recognised, and its NTS entry marks the sheet.
TODO(design): 8.1 "long names cut at a word": the length is not stated (LABEL_NAME_MAX, a
build choice), nor the label's wording ("<name> page <n>", ".pdf" dropped).
TODO(design): 8.1 "vector or raster (text layer and vector paths)": read as Vector only when
the page has both; a page missing either is Raster.
"""

import io
import re
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]
import pypdfium2.raw as pdfium_c  # type: ignore[import-untyped]

from app.takeoff.contracts import PageAnalysis, PageText, PdfReader, SheetKind

LABEL_NAME_MAX = 40

_NTS = re.compile(r"\bNTS\b|\bNOT\s+TO\s+SCALE\b", re.IGNORECASE)
# "<abbreviation> = <words>": a short token, "=", then text (8.1's "NTS = NOT TO SCALE").
_ABBREVIATION = re.compile(r"^\s*[A-Z0-9.&/\-]{1,10}\s*=\s*[A-Z][A-Z .,&/\-]*$", re.IGNORECASE)
_SCALES = re.compile(
    r"(?:\d+\s+)?\d+(?:/\d+)?\s*\"\s*=\s*1\s*'\s*-?\s*0\s*\""  # 1/4" = 1'-0"
    r"|\b1\s*\"\s*=\s*\d+\s*'"  # 1" = 20'
    r"|\b1\s*:\s*\d+\b",  # 1:50
)
_QUOTES = str.maketrans({"′": "'", "’": "'", "″": '"', "”": '"'})


def normalise(text: str) -> str:
    """Primes and curly quotes become ' and " so the scale patterns read them."""
    return text.translate(_QUOTES)


def is_abbreviation_line(line: str) -> bool:
    return bool(_ABBREVIATION.match(line.strip()))


def find_not_to_scale(text: str) -> str:
    """The first line with a whole-word NTS or "not to scale" note, skipping abbreviation
    lines; "" when there is none."""
    for line in text.splitlines():
        if _NTS.search(line) and not is_abbreviation_line(line):
            return line.strip()
    return ""


def find_scales(text: str) -> tuple[str, ...]:
    """Every distinct scale written in the text, in reading order, spaces tidied."""
    found: list[str] = []
    for match in _SCALES.finditer(normalise(text)):
        scale = re.sub(r"\s+", " ", match.group(0)).strip()
        if scale not in found:
            found.append(scale)
    return tuple(found)


def sheet_label(file_name: str, page: int) -> str:
    """8.1: the label of a sheet whose number is not yet known."""
    name = re.sub(r"\.pdf$", "", file_name, flags=re.IGNORECASE).replace("_", " ").strip()
    if len(name) > LABEL_NAME_MAX:
        cut = name[:LABEL_NAME_MAX]
        name = (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip() + "…"
    return f"{name} page {page}"


class PdfiumReader:
    """PdfReader on pypdfium2."""

    def pages(self, path: Path) -> Iterator[PageText]:
        pdf = pdfium.PdfDocument(path)
        try:
            for index in range(len(pdf)):
                page = pdf[index]
                text = page.get_textpage().get_text_range()
                paths = next(page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_PATH]), None)
                width, height = page.get_size()
                yield PageText(
                    page=index + 1,
                    text=text.replace("\r\n", "\n"),
                    text_layer=bool(text.strip()),
                    vector_paths=paths is not None,
                    width_pt=Decimal(str(width)),
                    height_pt=Decimal(str(height)),
                )
        finally:
            pdf.close()


class Analyzer:
    """PdfAnalyzer: the 8.1 step 3 facts for each page."""

    def __init__(self, reader: PdfReader | None = None) -> None:
        self.reader = reader or PdfiumReader()

    def analyze(self, path: Path, file_name: str) -> list[PageAnalysis]:
        result = []
        for page in self.reader.pages(path):
            nts = find_not_to_scale(page.text)
            vector = page.text_layer and page.vector_paths
            result.append(
                PageAnalysis(
                    page=page.page,
                    kind=SheetKind.VECTOR if vector else SheetKind.RASTER,
                    scales_found=find_scales(page.text),
                    not_to_scale=bool(nts),
                    not_to_scale_line=nts,
                    label=sheet_label(file_name, page.page),
                )
            )
        return result


def render_png(path: Path, page: int, scale: int) -> bytes:
    """The page image for the viewer (8.1 step 3), as PNG. scale 1 = 72 pixels an inch.

    TODO(design): 8.1 "renders the page image for the viewer": resolution and where the
    image is kept are not stated; the viewer block decides and stores it.
    """
    pdf = pdfium.PdfDocument(path)
    try:
        image = pdf[page - 1].render(scale=scale).to_pil()
        out = io.BytesIO()
        image.save(out, format="PNG")
        return out.getvalue()
    finally:
        pdf.close()
