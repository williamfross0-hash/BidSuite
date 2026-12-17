"""Text from the bid's files for the AI task slots (design 7.8, 10.2a; block B106).

Before B106 every "text from the bid's files" slot (EST-01 title blocks and first pages,
EST-05 solicitation, EST-08 quote, EST-13 addendum, the award, wage-determination and
meeting-notes tasks, PUR-01 contract, SVC-01 RFQ) gave None, so the gate slots stopped
each call. load() fills those registries with the PDF text layer read by pypdfium2
(takeoff.analyzer.PdfiumReader, the same reader as the takeoff analyzer).

- A page with no text layer (a scan) goes as Unknown with its page number: no OCR is run
  here, so nothing is guessed from an image. A file that is not a PDF, is missing, differs
  from its stored hash, or cannot be read gives no text (None = Unknown, 10.2a).
- One document's text (quote, award, notes, wage determination, addendum) is that file's
  pages, "[page N]" before each: nothing from another file goes with it (5.5: one
  supplier's quote never goes in a request about another).
- A bid-level slot is a list of {file_id, name, page, text} rows from the bid's current
  files; with no text in any of them the slot is None.
- Each slot is cut at MAX_CHARS characters and says so in its last row or line, so a cut
  is never silent; the gateway's pre-run token estimate and budgets still apply (10.5).

TODO(design): 7.8 names the slots but no reader, page format or size limit: the text layer
only, "[page N]" markers and MAX_CHARS are the build's. OCR for scanned pages (Tesseract,
4.1) is not run here. EST-01 "title blocks" is read as the first page of each large-format
sheet (wider or taller than 17 in, the drawing sizes), "first pages" as page 1 of every
other file. EST-05 "solicitation, forms, addenda", PUR-01 "contract documents" and SVC-01
"RFQ" are read as the full text of the bid's current non-drawing files.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from typing import TYPE_CHECKING

from app.ai.contracts import UNKNOWN_SLOT
from app.core.models import BidFile
from app.takeoff.analyzer import PdfiumReader
from app.takeoff.contracts import PageText
from app.takeoff.register import _stored_path

if TYPE_CHECKING:
    from app.estimating.models import Bid, Document

MAX_CHARS = 200_000
DRAWING_PT = Decimal(17 * 72)  # 17 in: a page this wide or tall is a drawing sheet
CUT = "[text cut at {n} characters]"


def _pages(row: BidFile) -> list[PageText]:
    if not row.name.casefold().endswith(".pdf"):
        return []
    try:
        return list(PdfiumReader().pages(_stored_path(row)))
    except Exception:  # noqa: BLE001 (any unreadable file: Unknown)
        return []  # unreadable: Unknown, never guessed


def _is_drawing(pages: list[PageText]) -> bool:
    return bool(pages) and max(pages[0].width_pt, pages[0].height_pt) > DRAWING_PT


def _files(bid: Bid) -> Iterator[tuple[BidFile, list[PageText]]]:
    rows = BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False).order_by("pk")
    for row in rows:
        pages = _pages(row)
        if pages:
            yield row, pages


def _rows(found: list[tuple[BidFile, PageText]]) -> object:
    out: list[dict[str, object]] = []
    used = 0
    for row, page in found:
        text: object = page.text if page.text_layer else dict(UNKNOWN_SLOT)
        if isinstance(text, str):
            if used + len(text) > MAX_CHARS:
                out.append({"file_id": str(row.file_id), "name": row.name, "page": page.page,
                            "text": text[: max(MAX_CHARS - used, 0)] + " " +
                            CUT.format(n=MAX_CHARS)})  # fmt: skip
                break
            used += len(text)
        out.append({"file_id": str(row.file_id), "name": row.name, "page": page.page,
                    "text": text})  # fmt: skip
    return out if any(isinstance(r["text"], str) and r["text"].strip() for r in out) else None


def title_blocks(bid: Bid) -> object:
    """EST-01: page 1 of each drawing sheet file."""
    return _rows([(row, pages[0]) for row, pages in _files(bid) if _is_drawing(pages)])


def first_pages(bid: Bid) -> object:
    """EST-01: page 1 of every other file."""
    return _rows([(row, pages[0]) for row, pages in _files(bid) if not _is_drawing(pages)])


def documents(bid: Bid) -> object:
    """EST-05 / PUR-01 / SVC-01: every page of the bid's current non-drawing files."""
    return _rows([(row, p) for row, pages in _files(bid) if not _is_drawing(pages) for p in pages])


def file_text(row: BidFile | None) -> str | None:
    """One file's text, "[page N]" before each page; None when it has none."""
    pages = _pages(row) if row is not None else []
    if not any(p.text_layer for p in pages):
        return None
    parts = [f"[page {p.page}]\n" + (p.text if p.text_layer else "Unknown (no text layer)")
             for p in pages]  # fmt: skip
    text = "\n".join(parts)
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "\n" + CUT.format(n=MAX_CHARS)


def document_text(bid: Bid, doc: Document | None) -> str | None:
    """A register document's text (its attachment), for the one-document slots."""
    if doc is None or doc.bid_id != bid.bid_id:
        return None
    return file_text(doc.attachment)


def load() -> None:
    """Put the readers in each task's text registry (called from AiConfig.ready)."""
    from app.ai import (
        awardtask,
        drafttasks,
        esttasks,
        midtasks,
        notestask,
        purtasks,
        svctask,
        wagetask,
    )

    esttasks.TEXT_SOURCES["title_blocks"] = title_blocks
    esttasks.TEXT_SOURCES["first_pages"] = first_pages
    esttasks.TEXT_SOURCES["solicitation"] = documents
    purtasks.TEXT_SOURCES["contract"] = documents
    svctask.TEXT_SOURCES["rfq"] = documents
    awardtask.AWARD_TEXT["award"] = document_text
    drafttasks.AWARD_TEXT["award"] = document_text
    midtasks.QUOTE_TEXT["quote"] = document_text
    notestask.NOTES_TEXT["notes"] = document_text
    wagetask.WAGE_TEXT["determination"] = document_text
