"""B106: text from the bid's files for the AI task slots (design 7.8, 10.2a). SAMPLE data
only: synthetic PDFs made with WeasyPrint, no real bid, document or model.

Done when: the PDF text layer reaches the slots page by page, a page with no text layer goes
as Unknown (no OCR, nothing guessed), a non-PDF file gives no text, a cut is never silent,
drawing sheets give the EST-01 title blocks, and load() puts the readers in each registry.
"""

from pathlib import Path

import pytest
import weasyprint  # type: ignore[import-untyped]
from django.conf import settings
from test_b18a_steps import Team, _bid
from test_b34_takeoff import _pdf, _stored, team  # noqa: F401

from app.ai import awardtask, doctext, esttasks, midtasks, notestask, purtasks, svctask, wagetask
from app.ai.contracts import UNKNOWN_SLOT

pytestmark = pytest.mark.django_db


def _drawing(text: str) -> bytes:
    html = (
        "<html><head><style>@page { size: 36in 24in; }</style></head>"
        f"<body><p>{text}</p></body></html>"
    )
    data: bytes = weasyprint.HTML(string=html).write_pdf()
    return data


def test_b106_pdf_text_reaches_the_slots(team: Team) -> None:  # noqa: F811
    """A two-page SAMPLE spec (text, then a scan) and a drawing sheet on one bid."""
    bid = _bid(team, "SAMPLE-B106")
    root = Path(settings.BIDSUITE_FILES_ROOT)
    spec = _stored(bid, "SAMPLE_Spec.pdf", _pdf(["SAMPLE SECTION 23 05 00", ""]), team, root)
    _stored(bid, "SAMPLE_M101.pdf", _drawing("SAMPLE TITLE BLOCK M-101"), team, root)
    _stored(bid, "SAMPLE_Notes.txt", b"SAMPLE plain text, not a PDF", team, root)

    rows = doctext.documents(bid)
    assert isinstance(rows, list)
    assert [(r["name"], r["page"]) for r in rows] == [
        ("SAMPLE_Spec.pdf", 1),
        ("SAMPLE_Spec.pdf", 2),
    ]
    assert "SAMPLE SECTION 23 05 00" in str(rows[0]["text"])
    assert rows[1]["text"] == dict(UNKNOWN_SLOT)  # the scan: Unknown, never OCRed or guessed

    first = doctext.first_pages(bid)
    assert isinstance(first, list) and [r["name"] for r in first] == ["SAMPLE_Spec.pdf"]
    blocks = doctext.title_blocks(bid)
    assert isinstance(blocks, list) and [r["name"] for r in blocks] == ["SAMPLE_M101.pdf"]
    assert "SAMPLE TITLE BLOCK M-101" in str(blocks[0]["text"])

    one = doctext.file_text(spec)
    assert one is not None and one.startswith("[page 1]\n")
    assert "[page 2]\nUnknown (no text layer)" in one


def test_b106_no_text_and_cuts(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """A non-PDF or scan-only file gives None (Unknown); a long text says where it was cut."""
    bid = _bid(team, "SAMPLE-B106B")
    root = Path(settings.BIDSUITE_FILES_ROOT)
    txt = _stored(bid, "SAMPLE_Quote.txt", b"SAMPLE quote text", team, root)
    scan = _stored(bid, "SAMPLE_Scan.pdf", _pdf([""]), team, root)
    assert doctext.file_text(txt) is None
    assert doctext.file_text(scan) is None
    assert doctext.file_text(None) is None
    assert doctext.documents(bid) is None  # no text in any file: the gate slot stops the call

    long = _stored(bid, "SAMPLE_Long.pdf", _pdf(["SAMPLE " * 40]), team, root)
    monkeypatch.setattr(doctext, "MAX_CHARS", 50)
    cut = doctext.file_text(long)
    assert cut is not None and cut.endswith("[text cut at 50 characters]")
    rows = doctext.documents(bid)
    assert isinstance(rows, list)
    assert str(rows[-1]["text"]).endswith("[text cut at 50 characters]")


def test_b106_load_fills_every_registry() -> None:
    """AiConfig.ready() ran load(): every "text from the bid's files" slot has a reader."""
    doctext.load()
    assert esttasks.TEXT_SOURCES["title_blocks"] is doctext.title_blocks
    assert esttasks.TEXT_SOURCES["first_pages"] is doctext.first_pages
    assert esttasks.TEXT_SOURCES["solicitation"] is doctext.documents
    assert purtasks.TEXT_SOURCES["contract"] is doctext.documents
    assert svctask.TEXT_SOURCES["rfq"] is doctext.documents
    assert awardtask.AWARD_TEXT["award"] is doctext.document_text
    assert midtasks.QUOTE_TEXT["quote"] is doctext.document_text
    assert notestask.NOTES_TEXT["notes"] is doctext.document_text
    assert wagetask.WAGE_TEXT["determination"] is doctext.document_text
