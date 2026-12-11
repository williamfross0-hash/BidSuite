"""9.2b polymorphic references, checked per record_type (B44b).

exception_link (and later source_citation and change_log) point at several record types, so
no single foreign key covers them. 9.2b: "A trigger checks on insert and update that
(bid_id, record_id) exists in the table for record_type: Item → purchasing_item, Quote →
quote, Submittal → submittal (current revision), Flowdown → flowdown, Package → po_package,
Vendor → vendor, Document → document. The same trigger rejects a reference to another bid."

The trigger on exception_link is in migration purchasing 0005 (PostgreSQL function, SQLite
triggers); check_reference() is the same check in code, so a refusal has a plain message.
The 9.2b change rules use referring() to find the records that point at one record.
"""

import uuid

from django.db.models import Model

from app.estimating.models import Document
from app.purchasing.contracts import LinkedRecord
from app.purchasing.models import (
    ExceptionLink,
    Flowdown,
    PoPackage,
    PurchasingItem,
    Quote,
    Submittal,
    Vendor,
)

# record_type → (model, ID column); Submittal adds "current revision" below.
TARGETS: dict[LinkedRecord, tuple[type[Model], str]] = {
    LinkedRecord.ITEM: (PurchasingItem, "item_id"),
    LinkedRecord.QUOTE: (Quote, "quote_id"),
    LinkedRecord.SUBMITTAL: (Submittal, "submittal_id"),
    LinkedRecord.FLOWDOWN: (Flowdown, "flowdown_id"),
    LinkedRecord.PACKAGE: (PoPackage, "package_id"),
    LinkedRecord.VENDOR: (Vendor, "vendor_id"),
    LinkedRecord.DOCUMENT: (Document, "doc_id"),
}


class ReferenceRefused(ValueError):
    """A reference to a record that is not a record of that type on the same bid."""


def exists(bid_id: uuid.UUID, record_type: LinkedRecord, record_id: str) -> bool:
    """Whether (bid_id, record_id) is a record of record_type on this bid (9.2b)."""
    model, column = TARGETS[LinkedRecord(record_type)]
    query = model._default_manager.filter(bid_id=bid_id, **{column: record_id})
    if record_type == LinkedRecord.SUBMITTAL:
        query = query.filter(is_current=True)
    return query.exists()


def check_reference(bid_id: uuid.UUID, record_type: LinkedRecord, record_id: str) -> None:
    """Refuse a reference that does not name a record of that type on the same bid."""
    if not exists(bid_id, record_type, record_id):
        kind = LinkedRecord(record_type).value
        extra = " (current revision)" if record_type == LinkedRecord.SUBMITTAL else ""
        raise ReferenceRefused(f"{record_id} is not a {kind}{extra} of this bid")


def referring(bid_id: uuid.UUID, record_type: LinkedRecord, record_id: str) -> list[str]:
    """Issue IDs of the Exceptions whose affected records include this record."""
    rows = ExceptionLink.objects.filter(
        bid_id=bid_id, record_type=LinkedRecord(record_type).value, record_id=record_id
    )
    return sorted({r.issue_id for r in rows})
