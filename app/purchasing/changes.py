"""The Changes sheet: the bid's Purchasing change_log rows (9.2, 9.2a §12, 9.2b; B44b).

9.2b: "Changes sheet = change_log rows (6.1) for this bid with module 'Purchasing'." The
change log (B12) writes one row per changed field of every Purchasing record; changes()
returns those of one bid, oldest first, with the 9.2a columns: timestamp, record ID, field,
previous value, new or proposed value, reason, source. Superseded quotes, submittal
revisions and scope show as the field changes that marked them; nothing is deleted.

"Every meaningful edit" (9.2): the stamp columns (created/updated by and at) and the bid
key are left out; every other field change is listed. The record ID is the record's own
stable ID with its 9.2b record type in front (for example "Flowdown FLD-0001"), so IDs of
different record types cannot be confused.

TODO(design): 6.1/9.2b "module 'Purchasing'": change_log has no module column; built: the
rows whose record_type is a model of app.purchasing. "new or proposed value": proposed
values (AI proposals, B46) are not in change_log yet; only saved values are listed.
"""

import ast
import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from app.core.models import ChangeLog

MODULE = "purchasing."  # change_log.record_type is the model label (B12)
STAMPS = frozenset({"created_at", "updated_at", "created_by", "updated_by", "bid"})
RECORD_TYPES = {
    "purchasing.PurchasingWorkbook": "Workbook",
    "purchasing.PoPackage": "Package",
    "purchasing.PurchasingItem": "Item",
    "purchasing.PurchasingException": "Exception",
    "purchasing.ExceptionLink": "Exception link",
    "purchasing.Vendor": "Vendor",
    "purchasing.Quote": "Quote",
    "purchasing.Submittal": "Submittal",
    "purchasing.SubmittalEvent": "Submittal event",
    "purchasing.ItemSubmittal": "Item submittal",
    "purchasing.Flowdown": "Flowdown",
    "purchasing.ChangeOrder": "Change order",
    "purchasing.ChangeOrderRelease": "Change order release",
    "purchasing.Retainage": "Retainage",
}
_UUID = re.compile(r"UUID\('[0-9a-f-]+'\)")


@dataclass(frozen=True)
class ChangeRow:
    """One Changes sheet row (9.2a order)."""

    timestamp: datetime
    record_id: str
    field: str
    previous: str
    new: str
    reason: str
    source: str


def record_label(record_type: str, record_id: str) -> str:
    """'<type> <own ID>': the parts of the composite key after the bid (change_log keeps
    str(pk), e.g. "(UUID('…'), 'MP-0001')"); the workbook's key is the bid alone."""
    kind = RECORD_TYPES.get(record_type, record_type.removeprefix(MODULE))
    if not record_id.startswith("("):
        return kind if record_type == "purchasing.PurchasingWorkbook" else f"{kind} {record_id}"
    try:
        parts = ast.literal_eval(_UUID.sub("None", record_id))
    except ValueError, SyntaxError:
        return f"{kind} {record_id}"
    return f"{kind} " + " / ".join(str(p) for p in parts if p is not None)


def changes(bid_id: uuid.UUID) -> list[ChangeRow]:
    """The Changes sheet of one bid: its Purchasing change_log rows, oldest first."""
    rows = ChangeLog.objects.filter(bid_id=str(bid_id), record_type__startswith=MODULE)
    return [
        ChangeRow(
            timestamp=r.timestamp,
            record_id=record_label(r.record_type, r.record_id),
            field=r.field,
            previous=r.old or "",
            new=r.new or "",
            reason=r.reason,
            source=r.source,
        )
        for r in rows.exclude(field__in=STAMPS).order_by("timestamp", "change_id")
    ]
