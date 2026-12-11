"""The Sources sheet: the document register plus mapped takeoff Sheet Register entries
(9.1, 9.2, 9.2a, 9.2b; B42b).

9.2b: "Sources sheet = the bid's document register (T2, 7.4c) rows with a purchasing role,
plus mapped takeoff Sheet Register entries. There is no separate Sources table." So
sources(bid_id) reads them; nothing is stored. Each row has the 9.2a Sources fields in
order: Document ID, exact filename, title, revision/date, role, current/superseded, pages
reviewed, readability/OCR status, gaps. A Sheet Register entry is mapped to the Document ID
of the T2 row that registers its drawing file, so a requirement can be cited as Document ID
plus sheet/detail (9.2a). Blank values stay blank, never invented.

TODO(design): 9.2b says "rows with a purchasing role", while 9.2a/Purchasing §12 say
"Register each uploaded file" and 9.2 "Document register shared with estimating and
takeoff": built: every T2 row is listed; role = its purchasing role (blank = Unknown).
TODO(design): a sheet whose drawing file has no T2 row has no Document ID to cite: built:
Document ID blank with the gap "Drawing file not in the document register (T2)"
(recommended: register drawing files in T2 at upload). Replaced sheets (8.3 Revisions)
are listed as Superseded, as superseded documents are; "Not used" sheets give a gap.
"""

import uuid
from dataclasses import dataclass

from app.estimating.models import Document
from app.rules.tracked import TrackedDate
from app.takeoff.models import NOT_USED, Sheet

CURRENT = "Current"
SUPERSEDED = "Superseded"
SHEET_ROLE = "Takeoff Sheet Register"
NOT_REGISTERED = "Drawing file not in the document register (T2)"


@dataclass(frozen=True)
class SourceRow:
    """One Sources row (9.2a). sheet_id is the takeoff register row it was mapped from
    (None for a document register row)."""

    doc_id: str
    file_name: str
    title: str
    revision_date: str
    role: str
    status: str
    pages_reviewed: str
    readability: str
    gaps: str
    sheet_id: int | None = None


def _join(*parts: str) -> str:
    return " ".join(p for p in parts if p)


def _document(doc: Document) -> SourceRow:
    current = doc.superseded_by is None and doc.is_current is not False
    return SourceRow(
        doc_id=doc.doc_id,
        file_name=doc.file_name,
        title=doc.title,
        revision_date=_join(doc.revision, doc.issue_date.isoformat() if doc.issue_date else ""),
        role=doc.purchasing_role,
        status=CURRENT if current else SUPERSEDED,
        pages_reviewed=doc.pages_reviewed,
        readability=_join(doc.vector_or_raster, doc.readability_status),
        gaps=doc.gaps,
    )


def _sheet(sheet: Sheet, doc_ids: dict[int, str]) -> SourceRow:
    date: TrackedDate = getattr(sheet, "sheet_date")  # noqa: B009 (TrackedDateField)
    doc_id = doc_ids.get(sheet.bid_file_id, "")
    gaps = [] if doc_id else [NOT_REGISTERED]
    if sheet.progress == NOT_USED:
        gaps.append(f"Not used: {sheet.not_used_reason}")
    return SourceRow(
        doc_id=doc_id,
        file_name=sheet.bid_file.name,
        title=_join(sheet.sheet_number or sheet.label, sheet.title),
        revision_date=_join(sheet.revision, date.value.isoformat() if date.value else ""),
        role=SHEET_ROLE,
        status=CURRENT if sheet.replaced_by_id is None else SUPERSEDED,
        pages_reviewed=f"PDF page {sheet.page}",
        readability=sheet.kind,
        gaps="; ".join(gaps),
        sheet_id=sheet.pk,
    )


def sources(bid_id: uuid.UUID) -> list[SourceRow]:
    """The bid's Sources sheet: T2 rows by Document ID, then Sheet Register entries."""
    docs = list(Document.objects.filter(bid_id=bid_id).order_by("doc_id"))
    doc_ids: dict[int, str] = {}
    # The first current T2 row of each file by Doc ID, else its first row.
    for doc in sorted(docs, key=lambda d: d.superseded_by is not None):
        doc_ids.setdefault(doc.attachment_id, doc.doc_id)
    sheets = Sheet.objects.filter(bid_id=bid_id).select_related("bid_file")
    rows = [_document(d) for d in docs]
    rows += [_sheet(s, doc_ids) for s in sheets.order_by("bid_file_id", "page")]
    return rows
