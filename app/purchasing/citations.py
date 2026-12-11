"""9.2b source citations: where a Purchasing record's requirement comes from (B45a).

"Sources sheet = the bid's document register (T2, 7.4c) rows with a purchasing role, plus
mapped takeoff Sheet Register entries. There is no separate Sources table. Requirement
citations point at the register" (9.2b). A citation names one T2 row of the same bid and one
Item, Submittal (current revision), Flowdown, Quote or Exception. check_citation() is the
same check as the source_citation trigger of migration purchasing 0006, so a refusal has a
plain message; the trigger refuses whatever gets past the code (AT-P6).

The cited document being superseded marks the citation stale (ruleevents, AT-P9); a
citation is never re-pointed or deleted.

TODO(design): 9.2b fixes no Citation ID form; built: CIT-<NNNN>, one more than the highest
on the bid (as EXC-, VEN-, QTE-, FLD-).
"""

import re
import uuid

from django.db import transaction
from django.db.models import Model

from app.core.audit import audit_context
from app.estimating.models import Document
from app.purchasing.contracts import CitationRecord
from app.purchasing.initialbuild import SOURCE, _bid, _person
from app.purchasing.models import (
    Flowdown,
    PurchasingException,
    PurchasingItem,
    Quote,
    SourceCitation,
    Submittal,
)
from app.purchasing.references import ReferenceRefused

CITATION_PREFIX = "CIT-"
_NUMBER = re.compile(rf"^{CITATION_PREFIX}(\d+)$")

# record_type → (model, ID column); Submittal means its current revision (9.2b).
TARGETS: dict[CitationRecord, tuple[type[Model], str]] = {
    CitationRecord.ITEM: (PurchasingItem, "item_id"),
    CitationRecord.SUBMITTAL: (Submittal, "submittal_id"),
    CitationRecord.FLOWDOWN: (Flowdown, "flowdown_id"),
    CitationRecord.QUOTE: (Quote, "quote_id"),
    CitationRecord.EXCEPTION: (PurchasingException, "issue_id"),
}


def check_citation(bid_id: uuid.UUID, record_type: CitationRecord, record_id: str) -> None:
    """Refuse a citation of a record that is not a record of that type on the same bid."""
    kind = CitationRecord(record_type)
    model, column = TARGETS[kind]
    query = model._default_manager.filter(bid_id=bid_id, **{column: record_id})
    if kind == CitationRecord.SUBMITTAL:
        query = query.filter(is_current=True)
    if not query.exists():
        extra = " (current revision)" if kind == CitationRecord.SUBMITTAL else ""
        raise ReferenceRefused(f"{record_id} is not a {kind.value}{extra} of this bid")


def next_citation_id(bid_id: uuid.UUID) -> str:
    ids = SourceCitation.objects.filter(bid_id=bid_id).values_list("citation_id", flat=True)
    numbers = [int(m.group(1)) for i in ids if (m := _NUMBER.match(i))]
    return f"{CITATION_PREFIX}{max(numbers, default=0) + 1:04d}"


def add_citation(
    bid_id: uuid.UUID, doc_id: str, record_type: CitationRecord, record_id: str, *, by: str,
    pdf_page: int | None = None, printed_page: str = "", spec_paragraph: str = "",
    sheet_detail: str = "",
) -> SourceCitation:  # fmt: skip
    """Cite T2 document doc_id (same bid) as a source of one Purchasing record."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    if not Document.objects.filter(bid=bid, doc_id=doc_id).exists():
        raise ReferenceRefused(f"{doc_id} is not a document of this bid")
    check_citation(bid.bid_id, record_type, record_id)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        row = SourceCitation(
            bid=bid,
            citation_id=next_citation_id(bid.bid_id),
            doc_id=doc_id,
            pdf_page=pdf_page,
            printed_page=printed_page,
            spec_paragraph=spec_paragraph,
            sheet_detail=sheet_detail,
            record_type=CitationRecord(record_type).value,
            record_id=record_id,
            created_by=user,
        )
        row.save(force_insert=True)
        return row


def citations(
    bid_id: uuid.UUID, record_type: CitationRecord, record_id: str
) -> list[SourceCitation]:
    """The citations of one record, stale ones included, in Citation ID order."""
    rows = SourceCitation.objects.filter(
        bid_id=bid_id, record_type=CitationRecord(record_type).value, record_id=record_id
    )
    return list(rows.order_by("citation_id"))
