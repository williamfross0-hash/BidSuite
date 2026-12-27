"""Addendum documents and the change that records them (block B137; bsbugs BS-036; design 7.3,
7.10, 7.4c T2 and T12 check 1).

Registering a document as an addendum (T2) and recording the addendum as a 7.3 change are two
actions. A document that no recorded change names was never acknowledged and reopened no step,
and nothing said so. unrecorded() lists those documents; they hold the bid, the SF 1442 and
release check 1 until a person records the addendum or says which recorded one they belong to.
Several documents may belong to one addendum.

- An addendum document is a T2 row, not superseded, whose Document Type names an addendum, an
  amendment or an SF 30 (the 7.8a words).
- link(change, doc_ids) keeps the pairs (addendum_document rows). The SF 30 import links the
  document whose file it read.
- check01(): the automatic part of T12 check 1. Every bid: no unrecorded document. Federal and
  Defense bids: also no addendum change without its acknowledgment row (7.10).

TODO(design): 7.4c has no column that ties a document to its 7.3 change; a table of its own is
the smallest option (Document.changed_by_addendum names the addendum that changed a document).
"""

from __future__ import annotations

from collections.abc import Iterable

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import evaluation, release
from app.estimating.acceptance import TestResult
from app.estimating.grids import team_people
from app.estimating.models import AddendumDocument, Bid, ChangeEvent, ChangeTrigger, Document
from app.estimating.uploadchecks import ADDENDUM_WORDS

CHECK_ID = "01"  # T12 check 1: every SF 30 amendment or addendum acknowledged
QA_ID = "7.3-AD"


class LinkRefused(ValueError):
    """A document that cannot be tied to the addendum (shown as a message)."""


def unrecorded(bid: Bid) -> list[Document]:
    """The addendum documents that no recorded addendum names, in Doc ID order."""
    linked = AddendumDocument.objects.filter(bid=bid).values_list("doc_id", flat=True)
    rows = (
        Document.objects.filter(bid=bid, superseded_by__isnull=True)
        .exclude(doc_id__in=list(linked))
        .exclude(document_type="")
        .order_by("doc_id")
    )
    return [d for d in rows if ADDENDUM_WORDS.search(d.document_type)]


def addenda(bid: Bid) -> list[ChangeEvent]:
    """The bid's recorded addenda, newest first."""
    return list(
        ChangeEvent.objects.filter(bid=bid, trigger=ChangeTrigger.ADDENDUM.value).order_by(
            "-created_at"
        )
    )


def link(change: ChangeEvent, doc_ids: Iterable[str], *, by: User) -> list[str]:
    """Tie unrecorded addendum documents to a recorded addendum."""
    if change.trigger != ChangeTrigger.ADDENDUM.value:
        raise LinkRefused("only an addendum has addendum documents")
    if by not in team_people(change.bid):
        raise LinkRefused("only the bid team records an addendum")
    wanted = sorted({d for d in doc_ids if d})
    waiting = {d.doc_id for d in unrecorded(change.bid)}
    wrong = [d for d in wanted if d not in waiting]
    if wrong:
        raise LinkRefused(f"{', '.join(wrong)}: not an addendum document that waits to be recorded")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        for doc_id in wanted:
            AddendumDocument.objects.create(
                bid=change.bid, doc_id=doc_id, change=change, created_by=by
            )
    return wanted


def problems(bid: Bid) -> list[str]:
    """One reason per unrecorded addendum document."""
    return [
        f"{d.doc_id} {d.title or d.file_name} is registered as an addendum, but no addendum is "
        "recorded for it"
        for d in unrecorded(bid)
    ]


def check(bid: Bid) -> TestResult:
    found = problems(bid)
    return TestResult.failed(found) if found else TestResult.passed()


def check01(bid: Bid) -> TestResult:
    """T12 check 1, automatic part (see the module notes)."""
    found = problems(bid)
    if bid.bid_type in release.FEDERAL_TYPES:
        open_ones = ChangeEvent.objects.filter(
            bid=bid, trigger=ChangeTrigger.ADDENDUM.value, ack__isnull=True
        ).order_by("created_at")
        found += [f"not acknowledged on the Forms page: {c.detail}" for c in open_ones]
    return TestResult.failed(found) if found else TestResult.passed()


def load() -> None:
    """Called by apps.py: the hold and the automatic part of release check 1."""
    release.register_automatic(CHECK_ID, check01)
    evaluation.register(
        evaluation.Kind.QA, QA_ID, check, name="Addendum documents recorded as changes (7.3)",
        holds=True, owner="Bid team",
    )  # fmt: skip
