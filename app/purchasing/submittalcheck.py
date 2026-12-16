"""Submittal check matrix (design 9.6 "Submittal check", 5.3; block B81c).

9.6: "For one supplier submittal (product data, certificates, test reports) attached to a
submittal record, AI task PUR-08 compares the submittal with the accepted PUR-01
requirements for its Item IDs and proposes a matrix: each requirement with Met, Not met or
Cannot tell, the requirement's citation and the submittal page that supports the answer ...
the matrix is kept with the submittal, and the submittal's status still changes only by a
person's action (5.3). PUR-08 sends only that supplier's submittal."

This module holds the program's side, with no AI: which files are attached to a submittal
(attachments), the requirements a check covers (requirements), each attached file's text
per page (pages), and the matrix row a person's accepted PUR-08 row becomes (record). It
never changes a submittal: its 5.3 status moves only through submittals.set_status.

TODO(design): 9.6 names no field for "the supplier submittal attached to a submittal
record": a file is attached when an event of the current revision names it (submittal_event
attachment_id = a current PDF bid file of the bid). The submittal's supplier field names
the supplier; a submittal with no supplier cannot be checked.
TODO(design): "accepted PUR-01 requirements": the item_requirement fields an accepted PUR-01
row wrote (source_evidence "PUR-01: <Doc ID> p.<n>; ..."), one requirement per filled
product field (REQUIREMENT_FIELDS); the sourcing fields (mandated seller, source
restriction, SearchRestricted) are not submittal content. A requirement with no cited page
is left out (it has no citation to give).
TODO(design): 9.6 "with both citations" for Cannot tell, which by 9.6 means the submittal
does not show the requirement: a Cannot tell row needs the requirement's citation only; Met
and Not met need both. A row is refused at acceptance when a needed citation is missing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import BidFile, User
from app.estimating.models import Bid, Document
from app.purchasing.models import (
    ItemRequirement,
    Submittal,
    SubmittalAnswer,
    SubmittalCheck,
    SubmittalEvent,
)
from app.purchasing.submittals import affected_items
from app.takeoff.analyzer import PdfiumReader
from app.takeoff.register import RegisterRefused, _stored_path

SOURCE = "Submittal check"
PUR01 = "PUR-01:"
REQUIREMENT_FIELDS = {
    "manufacturer": "Manufacturer",
    "model_number": "Model or part number",
    "required_attributes": "Required attributes",
    "acceptable_manufacturers": "Acceptable manufacturers",
    "substitution_conditions": "Substitution conditions",
    "domestic_content": "Domestic content and prohibited sources",
}
_PAGE = re.compile(r"(\S+) p\.(\d+)")


class SubmittalCheckRefused(Exception):
    """A 9.6 submittal check rule refused the row; the message says why."""


@dataclass(frozen=True)
class Requirement:
    """One accepted PUR-01 requirement of one Item ID, with its cited pages."""

    requirement_id: str  # "<Item ID>/<field>"
    item_id: str
    label: str
    text: str
    pages: tuple[tuple[str, int], ...]  # (Doc ID, page)

    @property
    def citation(self) -> str:
        return "; ".join(f"{d} p.{p}" for d, p in self.pages)


def current(bid: Bid, submittal_id: str) -> Submittal:
    sub = Submittal.objects.filter(bid=bid, submittal_id=submittal_id, is_current=True).first()
    if sub is None:
        raise SubmittalCheckRefused(f"no current revision of submittal {submittal_id}")
    return sub


def attachments(bid: Bid, sub: Submittal) -> list[BidFile]:
    """The current PDF bid files the revision's events attach (oldest first)."""
    ids = SubmittalEvent.objects.filter(
        bid=bid, submittal_id=sub.submittal_id, revision=sub.revision
    ).values_list("attachment_id", flat=True)
    numbers = sorted({int(i) for i in ids if i.isdecimal()})
    found = BidFile.objects.filter(
        bid_ref=str(bid.bid_id), file_id__in=numbers, superseded=False
    ).order_by("file_id")
    return [f for f in found if f.name.lower().endswith(".pdf")]


def attached(bid: Bid, sub: Submittal, file_id: int) -> BidFile:
    found = next((f for f in attachments(bid, sub) if f.file_id == file_id), None)
    if found is None:
        raise SubmittalCheckRefused(
            f"file {file_id} is not a current PDF attached to {sub.submittal_id} rev {sub.revision}"
        )
    return found


def other_suppliers(bid: Bid, sub: Submittal, file: BidFile) -> list[str]:
    """Current submittals of another supplier that also attach this file (5.5)."""
    found = []
    for other in Submittal.objects.filter(bid=bid, is_current=True).exclude(
        submittal_id=sub.submittal_id
    ):
        if other.supplier.strip() != sub.supplier.strip() and any(
            f.file_id == file.file_id for f in attachments(bid, other)
        ):
            found.append(other.submittal_id)
    return found


def requirements(bid: Bid, sub: Submittal) -> list[Requirement]:
    """The accepted PUR-01 requirements of the revision's Item IDs (9.6)."""
    items = affected_items(bid.bid_id, sub.submittal_id, sub.revision)
    out = []
    for req in ItemRequirement.objects.filter(bid=bid, item_id__in=items).order_by("item_id"):
        evidence = req.source_evidence.strip()
        if not evidence.startswith(PUR01):
            continue
        pages = tuple((d, int(p)) for d, p in _PAGE.findall(evidence[len(PUR01) :]))
        if not pages:
            continue
        for name, label in REQUIREMENT_FIELDS.items():
            text = str(getattr(req, name) or "").strip()
            if text:
                out.append(Requirement(f"{req.item_id}/{name}", req.item_id, label, text, pages))
    return out


def pages(file: BidFile) -> list[str | None]:
    """The file's text per page; None for a page with no text layer (no OCR here)."""
    try:
        path: Path = _stored_path(file)
    except RegisterRefused as error:
        raise SubmittalCheckRefused(str(error)) from None
    return [p.text if p.text_layer else None for p in PdfiumReader().pages(path)]


def _file_names(bid: Bid, file: BidFile) -> set[str]:
    """How a citation may name the file: its file ID or a T2 Doc ID it is attached to."""
    docs = Document.objects.filter(bid=bid, attachment_id=file.file_id)
    return {str(file.file_id), *docs.values_list("doc_id", flat=True)}


def _submittal_pages(bid: Bid, file: BidFile, cites: Sequence[Mapping[str, Any]]) -> list[int]:
    names, count = _file_names(bid, file), len(pages(file))
    found = []
    for cite in cites:
        page = cite.get("page")
        if str(cite.get("document_id") or "").strip() not in names or page is None:
            raise SubmittalCheckRefused("a submittal citation must name a page of this file")
        if not 1 <= int(page) <= count:
            raise SubmittalCheckRefused(f"the file has no page {page}")
        found.append(int(page))
    return sorted(set(found))


def record(
    bid: Bid, sub: Submittal, file: BidFile, row: Mapping[str, Any], *, by: User,
    call_log_id: int, review_row_id: int,
) -> SubmittalCheck:  # fmt: skip
    """A person's accepted (or edited) PUR-08 row becomes one matrix row (9.6)."""
    if not sub.is_current:
        raise SubmittalCheckRefused(f"{sub.submittal_id} rev {sub.revision} is not current")
    if not sub.supplier.strip():
        raise SubmittalCheckRefused("the submittal names no supplier")
    attached(bid, sub, file.file_id)
    known = {r.requirement_id: r for r in requirements(bid, sub)}
    req = known.get(str(row.get("requirement_id") or ""))
    if req is None:
        raise SubmittalCheckRefused(f"{row.get('requirement_id')!r} is not a requirement checked")
    answer = SubmittalAnswer(row["answer"])
    cited = {(str(c.get("document_id") or "").strip(), c.get("page"))
             for c in row.get("requirement_citations") or []}  # fmt: skip
    if not cited & set(req.pages):
        raise SubmittalCheckRefused(f"the row must cite the requirement ({req.citation})")
    found = _submittal_pages(bid, file, row.get("submittal_citations") or [])
    if answer is not SubmittalAnswer.CANNOT_TELL and not found:
        raise SubmittalCheckRefused(f"{answer.value} needs the submittal page that supports it")
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        return SubmittalCheck.objects.create(
            bid=bid, submittal_id=sub.submittal_id, revision=sub.revision, file_id=file.file_id,
            supplier=sub.supplier.strip(), requirement_id=req.requirement_id,
            item_id=req.item_id, requirement=f"{req.label}: {req.text}",
            requirement_citation=req.citation, answer=answer.value, submittal_pages=found,
            reason=str(row.get("reason") or ""), ai_call_log_id=call_log_id,
            ai_review_row_id=review_row_id, created_by=by,
        )  # fmt: skip


def matrix(bid: Bid, submittal_id: str, revision: str) -> list[SubmittalCheck]:
    """The matrix kept with a submittal revision: the newest row per requirement."""
    rows = SubmittalCheck.objects.filter(bid=bid, submittal_id=submittal_id, revision=revision)
    newest: dict[str, SubmittalCheck] = {}
    for row in rows.order_by("created_at", "pk"):
        newest[row.requirement_id] = row
    return [newest[k] for k in sorted(newest)]
