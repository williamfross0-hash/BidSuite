"""AI task TKO-05: specification sections (design 8.3c, 7.8, 10.2a; block B80a).

TKO-05 runs only through tasks.start_task (B28b), started on one T2 document of the bid
(start_on_document; the AI page's button names it). It reads the document's pages and
proposes one Section row per section (section number, title, products and materials, and
testing, inspection and submittal requirements, each with its page), and, for current
takeoff lines whose Material/Spec Ref is blank, Line rows naming the section, citing its
text. Every row is Not verified until the Estimator accepts it: an accepted Section row
enters the specification register (app.takeoff.specs.add_section); an accepted Line row sets
the line's Material/Spec Ref to a section already in the register (specs.set_line_ref).

TODO(design): 8.3c gives no document type for "the project specifications" (T2 Document
Type is free text): the Estimator starts TKO-05 on the document they choose; no offer is
made (7.8 lists no TKO-05 event). 7.8 lists no step or max_category: step 4 (Scope and
takeoff, D3) and the highest category, as TKO-01 to TKO-04; the 5.5 gate decides.
TODO(design): a Section row's Document ID is the T2 document its page citations name (by
Document ID or by its file ID); its pages are the cited pages and its products' and
requirements' pages. A Line row must cite a page of the section it names.
"""

from __future__ import annotations

import contextvars
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from app.ai import tasks
from app.ai.contracts import CATEGORY_ORDER, UNKNOWN_SLOT, AiInput, AiTask
from app.ai.esttasks import _bid, _categories
from app.ai.midtasks import ESTIMATOR
from app.ai.models import AiTaskStart
from app.ai.schemas.takeoff import SpecOut
from app.ai.tkotemplates import ASSET, TKO_05
from app.estimating.models import Document
from app.takeoff import specs
from app.takeoff.analyzer import PdfiumReader
from app.takeoff.detail import LineRefused
from app.takeoff.register import RegisterRefused, _stored_path

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TASK_TKO05 = AiTask("TKO-05", TKO_05.template_id, ASSET, SpecOut, False, CATEGORY_ORDER[-1])
SECTION, LINE = "Section", "Line"

_DOC: contextvars.ContextVar[str | None] = contextvars.ContextVar("tko05_doc", default=None)


def start_on_document(document: Document, user: User) -> AiTaskStart:
    """Start TKO-05 on one specification document of the bid's register (T2)."""
    token = _DOC.set(document.doc_id)
    try:
        return tasks.start_task(TASK_TKO05.task_id, document.bid, user)
    finally:
        _DOC.reset(token)


def _pages(document: Document) -> object:
    """The document's text layer per page; a page with no text is Unknown (no OCR here). No
    text at all = None: the gate slot is Unknown and the gateway stops the call (10.2a)."""
    try:
        path = _stored_path(document.attachment)
    except RegisterRefused as error:
        raise tasks.StartRefused(str(error)) from None
    pages = [{"page": p.page, "text": p.text if p.text_layer else dict(UNKNOWN_SLOT)}
             for p in PdfiumReader().pages(path)]  # fmt: skip
    return pages if any(p["text"] != UNKNOWN_SLOT for p in pages) else None


def input_tko05(bid: Bid) -> AiInput:
    doc_id = _DOC.get()
    document = Document.objects.filter(bid=bid, doc_id=doc_id).first() if doc_id else None
    if document is None:
        raise tasks.StartRefused("Start TKO-05 from a specification document in the register")
    attachment = document.attachment
    register = [{"section_number": s.section_number, "title": s.title, "document_id": s.doc_id}
                for s in specs.sections(bid)]  # fmt: skip
    lines = [{"item_id": n.item_id, "package": n.package, "description": n.description,
              "system": n.system, "size": n.size} for n in specs.blank_ref_lines(bid)]  # fmt: skip
    slots = {
        "bid": _bid(bid),
        "document": {"doc_id": document.doc_id, "title": document.title or document.file_name,
                     "revision": document.revision, "file_id": str(attachment.file_id)},
        "pages": _pages(document),
        "register": register,
        "lines": lines,
    }  # fmt: skip
    return AiInput(
        slots=slots,
        categories=_categories(bid, [attachment]),
        file_ids=(str(attachment.file_id),),
    )


def _document_of(bid: Bid, row: Mapping[str, Any]) -> tuple[Document, list[int]]:
    """The T2 document the row's page citations name, with the cited pages."""
    for cite in row.get("citations") or []:
        ref, page = str(cite.get("document_id", "")), cite.get("page")
        if page is None:
            continue
        found = Document.objects.filter(bid=bid, doc_id=ref).first()
        if found is None and ref.isdigit():
            found = Document.objects.filter(bid=bid, attachment_id=int(ref)).first()
        if found is not None:
            pages = [
                c["page"]
                for c in row["citations"]
                if c.get("page") is not None
                and str(c.get("document_id")) in (found.doc_id, str(found.attachment_id))
            ]
            return found, pages  # fmt: skip
    raise tasks.DecisionRefused("TKO-05: the row must cite a page of a document in the register")


def _write_line(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    item_id = str(row.get("item_id") or "")
    line = next((n for n in specs.blank_ref_lines(bid) if n.item_id == item_id), None)
    if line is None:
        raise tasks.DecisionRefused(f"{item_id or 'The row'}: not a line with a blank reference")
    try:
        found = specs.section(bid, str(row.get("section_number") or ""))
    except specs.SpecRefused as error:
        raise tasks.DecisionRefused(f"{error}; accept the section first") from None
    _, pages = _document_of(bid, row)
    if not set(pages) & set(found.pages):
        raise tasks.DecisionRefused(f"{item_id}: cite a page of section {found.section_number}")
    try:
        specs.set_line_ref(line, found.section_number, by=user)
    except (specs.SpecRefused, LineRefused) as error:
        raise tasks.DecisionRefused(str(error)) from None


def write_tko05(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted TKO-05 row goes to the register or to the line (module docstring)."""
    if row.get("kind") == LINE:
        _write_line(bid, user, row)
        return
    document, pages = _document_of(bid, row)
    items = [*(row.get("products") or []), *(row.get("requirements") or [])]
    cited = "; ".join(f"{document.doc_id} p.{p}" for p in sorted(set(pages)))
    try:
        specs.add_section(
            bid, section_number=str(row.get("section_number") or ""),
            title=str(row.get("title") or ""), doc_id=document.doc_id,
            pages=[*pages, *(i.get("page") for i in items)],
            products=row.get("products") or [], requirements=row.get("requirements") or [],
            source=f"TKO-05 accepted: {cited}", by=user,
        )  # fmt: skip
    except specs.SpecRefused as error:
        raise tasks.DecisionRefused(str(error)) from None


SPEC = tasks.TaskSpec(
    TASK_TKO05, "Read specification sections into the register", (4,), (ESTIMATOR,),
    "sections", input_tko05,
)  # fmt: skip


def load() -> None:
    """Called from apps.py: registers TKO-05 and its record writer."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_TKO05.task_id] = write_tko05
