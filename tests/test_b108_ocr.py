"""B108: Tesseract OCR for scanned pages in the AI text slots (design 4.1, 10.2a). SAMPLE data
only: a synthetic scan made with Pillow and WeasyPrint."""

import base64
import io
import shutil
from pathlib import Path

import pytest
import weasyprint  # type: ignore[import-untyped]
from django.conf import settings
from PIL import Image, ImageDraw, ImageFont
from test_b18a_steps import Team, _bid
from test_b34_takeoff import _stored, team  # noqa: F401

from app.ai import doctext

pytestmark = pytest.mark.django_db
WORDS = "SAMPLE SCANNED NOTICE"


def _scan() -> bytes:
    """One page that is only a picture of the words (no text layer)."""
    image = Image.new("RGB", (1600, 300), "white")
    ImageDraw.Draw(image).text((40, 100), WORDS, fill="black", font=ImageFont.load_default(72))
    png = io.BytesIO()
    image.save(png, format="PNG")
    src = "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()
    html = f'<html><body><img style="width:100%" src="{src}"></body></html>'
    data: bytes = weasyprint.HTML(string=html).write_pdf()
    return data


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract is not installed")
def test_b108_scanned_page_is_read_and_marked(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B108")
    row = _stored(bid, "SAMPLE_Scan.pdf", _scan(), team, Path(settings.BIDSUITE_FILES_ROOT))
    text = doctext.file_text(row)
    assert text is not None and text.startswith("[page 1]\n" + doctext.OCR_MARK)
    assert WORDS in text.upper()


def test_b108_without_tesseract_the_scan_is_unknown(
    team: Team,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No Tesseract, or a page past OCR_MAX_PAGES: the scan stays Unknown, nothing guessed."""
    bid = _bid(team, "SAMPLE-B108B")
    row = _stored(bid, "SAMPLE_Scan.pdf", _scan(), team, Path(settings.BIDSUITE_FILES_ROOT))
    with monkeypatch.context() as patch:
        patch.setattr("app.ai.doctext.shutil.which", lambda name: None)
        assert doctext.file_text(row) is None
        assert doctext.documents(bid) is None
    monkeypatch.setattr(doctext, "OCR_MAX_PAGES", 0)
    pages = doctext._pages(row)
    assert pages[0].text_layer is False
    assert doctext._rows([(row, pages[0])]) is None
