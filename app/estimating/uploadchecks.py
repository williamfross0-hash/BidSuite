"""Addendum and duplicate detection (block B81a; design 7.8a, 7.4c T2, 7.8 EST-13 offer).

7.8a: "on every upload the program compares the file's SHA-256 hash with the bid's
documents; an identical file is shown as a duplicate and is not registered twice. A file
whose name, title block or first page names an addendum, an amendment or an SF 30, or that
carries the number of a registered document or sheet with a new revision, is proposed as a
new addendum or revision in the document register (T2), and the offer to run EST-13
appears. The Bid Coordinator confirms each proposal." Runs in code, needs no AI.

on_upload (post_save of core.BidFile, connected in apps.py) runs record() once the upload's
transaction commits. record() writes one upload_check row for a Duplicate, Addendum or
Revision finding (nothing for a plain new file). The ai app offers EST-13 for each proposal
(post_save upload_check). confirm() registers the T2 row; dismiss() records the reason.
Document.save refuses a second T2 row with the same SHA-256 (models.py).

TODO(design): 7.8a "on every upload": the upload store is app/core (outside the block), so
the check runs after the upload commits. A file another record already refers to when the
upload commits (a generated output: filled form, report, letter) is not an upload: skipped.
TODO(design): 7.8a "title block or first page": the title block is read as part of the first
page's text layer (no OCR; a page with no text layer gives only the file name).
TODO(design): 7.8a "carries the number ... with a new revision": the new file's own revision
mark is not read. A later revision of a registered file's name, or a file that names a
registered Doc ID or sheet number (as a whole word) and is not that file, is proposed.
TODO(design): 7.8a names no order when a file is both: an addendum is proposed first.
TODO(design): confirm() needs the new Doc ID and marking from the Bid Coordinator (T2 has no
default for either); an addendum's Document Type is "Addendum"; a revision supersedes the
revised row (Superseded By) and keeps its type. No ChangeEvent is recorded here (the 7.3
record-change action and the SF 30 import do that).
TODO(design): 7.8a names no exception: a file uploaded as "Proprietary quotes" is only checked
for being a duplicate (BS-015, B137); an addendum is never uploaded in that category.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from django.apps import apps as django_apps
from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.files import files_root
from app.core.models import BidFile, User
from app.estimating import steps
from app.estimating.models import MARKINGS, Bid, Document, UploadCheck
from app.rules.categories import InformationCategory

log = logging.getLogger("bidsuite.uploadchecks")

DUPLICATE, ADDENDUM, REVISION = "Duplicate", "Addendum", "Revision"
PROPOSED, CONFIRMED, DISMISSED = "Proposed", "Confirmed", "Dismissed"
COORDINATOR = "Bid Coordinator"
ADDENDUM_WORDS = re.compile(  # whole words; "_" and "-" separate words in file names
    r"(?<![A-Za-z])(addendum|addenda|amendment)(?![A-Za-z])"
    r"|(?<![A-Za-z])SF[\s_-]*30(?![0-9])|(?<![A-Za-z])standard\s+form\s+30(?![0-9])",
    re.IGNORECASE,
)


class CheckRefused(ValueError):
    """A confirmation or dismissal the 7.8a rules refuse (shown as a message)."""


@dataclass(frozen=True)
class Finding:
    """What the program found on one upload."""

    kind: str
    doc_id: str
    found: str


def first_page_text(file: BidFile) -> str:
    """The first page's text layer of a PDF (title block included), or "" when the file is
    not a PDF, is missing or has no text."""
    if not file.name.lower().endswith(".pdf"):
        return ""
    try:
        pdf = pdfium.PdfDocument(str(files_root() / file.path))
    except OSError, pdfium.PdfiumError:
        return ""
    try:
        if len(pdf) == 0:
            return ""
        page = pdf[0]
        text: str = page.get_textpage().get_text_range()
        return text
    finally:
        pdf.close()


def _names(token: str, text: str) -> bool:
    """True when the text holds the token as a whole word (not inside a longer ID)."""
    pattern = rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])"
    return bool(token) and re.search(pattern, text) is not None


def _duplicate(bid: Bid, file: BidFile) -> Finding | None:
    doc = Document.objects.filter(bid=bid, sha256=file.sha256).order_by("doc_id").first()
    if doc is not None:
        return Finding(DUPLICATE, doc.doc_id, f"identical to Doc ID {doc.doc_id} (same SHA-256)")
    twin = (
        BidFile.objects.filter(bid_ref=file.bid_ref, sha256=file.sha256, file_id__lt=file.file_id)
        .order_by("file_id")
        .first()
    )
    if twin is not None:
        return Finding(DUPLICATE, "", f"identical to bid file {twin.name} revision {twin.revision}")
    return None


def _revision(bid: Bid, file: BidFile, text: str) -> Finding | None:
    earlier = BidFile.objects.filter(
        bid_ref=file.bid_ref, name=file.name, revision__lt=file.revision
    ).values_list("file_id", flat=True)
    doc = Document.objects.filter(bid=bid, attachment_id__in=list(earlier)).order_by("-doc_id")
    named = doc.first()
    if named is not None:
        return Finding(
            REVISION, named.doc_id, f"a new revision of {file.name}, registered as Doc ID "
            f"{named.doc_id}"
        )  # fmt: skip
    seen = f"{file.name}\n{text}"
    for row in Document.objects.filter(bid=bid).exclude(attachment=file).order_by("doc_id"):
        if _names(row.doc_id, seen):
            return Finding(REVISION, row.doc_id, f"names registered Doc ID {row.doc_id}")
    sheet_model = django_apps.get_model("takeoff", "Sheet")
    sheets = sheet_model.objects.filter(bid=bid).exclude(sheet_number="").exclude(bid_file=file)
    for sheet in sheets.order_by("sheet_number", "pk"):
        if _names(sheet.sheet_number, seen):
            doc_id = (
                Document.objects.filter(bid=bid, attachment_id=sheet.bid_file_id)
                .values_list("doc_id", flat=True)
                .first()
            )
            return Finding(REVISION, doc_id or "", f"names registered sheet {sheet.sheet_number}")
    return None


ACKNOWLEDGES = re.compile(r"acknowledg|\breceipt\s+of\b", re.IGNORECASE)
FORM_30 = re.compile(r"SF[\s_-]*30(?![0-9])|standard\s+form\s+30(?![0-9])", re.IGNORECASE)


def _own_lines(text: str) -> list[str]:
    """BS-097: the first-page lines that can name the file itself as an addendum. A line that
    only acknowledges one ("Addendum 1 acknowledged", as on a supplier's quote) does not; an
    addendum's own title line and any SF 30 line still do.
    TODO(design): 7.8a does not say how an acknowledgement is told from an addendum."""
    return [
        line for line in text.splitlines()
        if FORM_30.search(line) or not ACKNOWLEDGES.search(line)
    ]  # fmt: skip


def _addendum(file: BidFile, text: str) -> Finding | None:
    if ADDENDUM_WORDS.search(file.name):
        return Finding(ADDENDUM, "", "the file name names an addendum, amendment or SF 30")
    if any(ADDENDUM_WORDS.search(line) for line in _own_lines(text)):
        return Finding(ADDENDUM, "", "the first page names an addendum, amendment or SF 30")
    return None


def check(bid: Bid, file: BidFile) -> Finding | None:
    """The 7.8a finding for one bid file, or None for a plain new file. No write."""
    found = _duplicate(bid, file)
    if found is not None:
        return found
    if InformationCategory.PROPRIETARY_QUOTES.value in file.categories:
        return None  # BS-015: a supplier's quote names addenda and sheets, and is neither
    text = first_page_text(file)
    return _addendum(file, text) or _revision(bid, file, text)


def _bid(file: BidFile) -> Bid | None:
    try:
        key = uuid.UUID(file.bid_ref)
    except ValueError:
        return None
    return Bid.objects.filter(bid_id=key).first()


def _generated(file: BidFile) -> bool:
    """True when another record (an output, a filled form, a takeoff sheet ...) already
    refers to the file, so it is not a plain upload waiting for T2."""
    for rel in BidFile._meta.get_fields(include_hidden=True):  # related_name "+" included
        if not (rel.auto_created and rel.is_relation and not rel.concrete):
            continue
        model = rel.related_model
        if model in (Document, UploadCheck) or not isinstance(model, type):
            continue
        field = getattr(rel, "field", None)
        if field is not None and model._default_manager.filter(**{field.name: file}).exists():
            return True
    return False


def record(file: BidFile) -> UploadCheck | None:
    """Check one upload and keep a Duplicate, Addendum or Revision finding (once per file)."""
    bid = _bid(file)
    if bid is None or UploadCheck.objects.filter(file=file).exists() or _generated(file):
        return None
    found = check(bid, file)
    if found is None:
        return None
    status = DUPLICATE if found.kind == DUPLICATE else PROPOSED
    with audit_context(person="", source="system", reason="7.8a upload check"):
        made: UploadCheck = UploadCheck.objects.create(
            bid=bid, file=file, kind=found.kind, doc_id=found.doc_id, found=found.found,
            status=status,
        )  # fmt: skip
    return made


def _record_quietly(file_id: int) -> None:
    file = BidFile.objects.filter(file_id=file_id).first()
    if file is None:
        return
    try:
        record(file)
    except Exception:  # noqa: BLE001 (a check never breaks an upload; it is logged)
        log.exception("7.8a upload check failed for file %s", file_id)


def on_upload(sender: object, instance: BidFile, created: bool, **_: object) -> None:
    """post_save on core.BidFile: check a new upload once its transaction commits."""
    if created:
        file_id = instance.file_id
        transaction.on_commit(lambda: _record_quietly(file_id))


def checks(bid: Bid) -> list[UploadCheck]:
    """Every upload check of the bid, newest first (duplicates and proposals)."""
    rows = UploadCheck.objects.filter(bid=bid).select_related("file", "decided_by")
    return list(rows.order_by("-created_at", "-check_id"))


def proposals(bid: Bid) -> list[UploadCheck]:
    """The proposals waiting for the Bid Coordinator."""
    return [c for c in checks(bid) if c.status == PROPOSED]


def unregistered(bid: Bid) -> tuple[list[BidFile], list[BidFile]]:
    """The bid's current files that are not in T2 and wait for no decision here (B132): plain
    files, and files another record already uses (evidence, outputs), newest first."""
    decided = UploadCheck.objects.filter(bid=bid, status__in=(PROPOSED, DUPLICATE))
    files = (
        BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False)
        .exclude(file_id__in=decided.values("file_id"))
        .exclude(file_id__in=Document.objects.filter(bid=bid).values("attachment_id"))
        .order_by("-uploaded_at", "name")
    )
    plain: list[BidFile] = []
    used: list[BidFile] = []
    for file in files:
        (used if _generated(file) else plain).append(file)
    return plain, used


def received_on(bid: Bid, file: BidFile) -> str:
    """T2 Date Received of an upload: its day in the bid's time zone, as confirm() uses."""
    return f"{timezone.localtime(file.uploaded_at, ZoneInfo(bid.due_tz)).date():%Y-%m-%d}"


def _decider(row: UploadCheck, by: User) -> None:
    if row.status != PROPOSED:
        raise CheckRefused(f"This upload check is {row.status.lower()}: nothing to decide.")
    if not steps._may_act(row.bid, str(by.pk), COORDINATOR):
        raise CheckRefused("Only the bid's Bid Coordinator confirms an upload proposal.")


def confirm(row: UploadCheck, by: User, *, doc_id: str, marking: str) -> Document:
    """The Bid Coordinator registers the proposed addendum or revision in T2."""
    _decider(row, by)
    doc_id = doc_id.strip()
    if not doc_id:
        raise CheckRefused("Give the new document's Doc ID.")
    if marking not in MARKINGS:
        raise CheckRefused("Choose the document's marking (None, FCI, CUI or Export-controlled).")
    bid, file = row.bid, row.file
    revised = None
    if row.kind == REVISION and row.doc_id:
        revised = Document.objects.filter(bid=bid, doc_id=row.doc_id).first()
    received = timezone.localtime(file.uploaded_at, ZoneInfo(bid.due_tz)).date()
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        if Document.objects.filter(bid=bid, doc_id=doc_id).exists():
            raise CheckRefused(f"Doc ID {doc_id} is already used on this bid.")
        doc = Document(
            bid=bid, doc_id=doc_id, file_name=file.name, attachment=file, sha256=file.sha256,
            document_type="Addendum" if row.kind == ADDENDUM else getattr(
                revised, "document_type", ""),
            discipline=getattr(revised, "discipline", ""), date_received=received,
            marking=marking, notes=f"7.8a upload check: {row.found}", created_by=by,
        )  # fmt: skip
        try:
            doc.save()
        except ValueError as error:  # the same file already registered (Document.save)
            raise CheckRefused(str(error)) from None
        if revised is not None and not revised.superseded_by:
            revised.superseded_by = doc_id
            revised.updated_by = by
            revised.save()
        row.status, row.registered_doc_id = CONFIRMED, doc_id
        row.decided_by, row.decided_at = by, timezone.now()
        row.save()
    return doc


def dismiss(row: UploadCheck, by: User, reason: str) -> UploadCheck:
    """The Bid Coordinator dismisses a proposal, with a reason; nothing is registered."""
    _decider(row, by)
    if not reason.strip():
        raise CheckRefused("Give a reason for dismissing the proposal.")
    with audit_context(person=str(by.pk), source="user"):
        row.status, row.reason = DISMISSED, reason.strip()
        row.decided_by, row.decided_at = by, timezone.now()
        row.save()
    return row
