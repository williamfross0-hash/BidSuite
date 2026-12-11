"""Initial Build: open takeoff RFIs into Exceptions, keeping original IDs (9.1; B42b).

carry_takeoff_rfis(bid_id, by=) adds one Exception (9.2b purchasing_exception) for each open
RFI of origin Takeoff (T8) that has none yet: source_kind "Takeoff RFI", source_rfi_id = the
RFI's own ID, never renumbered (Purchasing §2A "open takeoff RFIs into Exceptions, keeping
original IDs"). Its affected record IDs (exception_link) are the RFI's Affected Item IDs
(rfi_item) and the takeoff lines that cite it (T4 Linked RFI), where the item has a
Purchasing row. A later run adds only RFIs not yet carried; a carried Exception is never
changed by it. start_purchasing() runs it in the same transaction as the Item ID mapping.

TODO(design): 9.2b fixes no Issue ID form; built: EXC-<NNNN>, one more than the highest on
the bid. "Open" is not defined for T8 (9.2b status Open | Answered | Closed | Withdrawn):
built: status blank or Open.
TODO(design): 9.2a gives no category, priority, HOLD or consequence for a carried RFI;
built: category blank (Unknown; the sourcing categories do not fit an RFI), priority blank,
HOLD No, consequence = the RFI's impact on quantity and price, action needed = its
suggested resolution, owner = the RFI's owner, date = the Initial Build day.
TODO(design): Estimating RFIs (source "Estimating RFI") are not named by 9.1 Initial Build;
not carried here. The 9.2b RFI change rules (answered, withdrawn, reopened) are a later block.
"""

import re
import uuid

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid, Rfi, RfiItem
from app.purchasing.contracts import ExceptionSource, LinkedRecord, PurchasingStartRefused
from app.purchasing.initialbuild import SOURCE, _bid, _person
from app.purchasing.models import (
    ExceptionLink,
    PurchasingException,
    PurchasingItem,
    PurchasingWorkbook,
    Quote,
    Submittal,
    Vendor,
)
from app.rules.tracked import Tracked
from app.takeoff.models import DetailLine

ISSUE_PREFIX = "EXC-"
OPEN_RFI = ("", "Open")
_NUMBER = re.compile(rf"^{ISSUE_PREFIX}(\d+)$")


def next_issue_id(bid: Bid) -> str:
    """EXC-<NNNN>: one more than the highest Issue ID number on the bid (never reused)."""
    ids = PurchasingException.objects.filter(bid=bid).values_list("issue_id", flat=True)
    numbers = [int(m.group(1)) for i in ids if (m := _NUMBER.match(i))]
    return f"{ISSUE_PREFIX}{max(numbers, default=0) + 1:04d}"


def link(exc: PurchasingException, record_type: LinkedRecord, record_id: str, by: User) -> None:
    """Add an affected record ID. TODO(design): 9.2b's per-record_type trigger waits for
    the Flowdown table (B44b); Item, Quote, Vendor (B43) and Submittal (current revision,
    B44a) are checked here."""
    bid_id = exc.bid_id
    if record_type == LinkedRecord.ITEM:
        found = PurchasingItem.objects.filter(bid_id=bid_id, item_id=record_id).exists()
    elif record_type == LinkedRecord.QUOTE:
        found = Quote.objects.filter(bid_id=bid_id, quote_id=record_id).exists()
    elif record_type == LinkedRecord.VENDOR:
        found = Vendor.objects.filter(bid_id=bid_id, vendor_id=record_id).exists()
    elif record_type == LinkedRecord.SUBMITTAL:  # 9.2b: Submittal → current revision
        found = Submittal.objects.filter(
            bid_id=bid_id, submittal_id=record_id, is_current=True
        ).exists()
    else:
        found = True
    if not found:
        raise ValueError(f"{record_id} is not a {record_type.value} of this bid")
    ExceptionLink.objects.get_or_create(
        bid_id=exc.bid_id,
        issue_id=exc.issue_id,
        record_type=record_type.value,
        record_id=record_id,
        defaults={"created_by": by},
    )


def _consequence(rfi: Rfi) -> str:
    price: Tracked = getattr(rfi, "impact_price")  # noqa: B009 (TrackedField)
    parts = [f"Quantity: {rfi.impact_quantity}" if rfi.impact_quantity else ""]
    parts.append(f"Price: {price.value}" if price.value is not None else "")
    return "; ".join(p for p in parts if p)


def _affected(rfi: Rfi, mapped: set[str]) -> list[str]:
    ids = set(RfiItem.objects.filter(bid=rfi.bid, rfi_id=rfi.rfi_id).values_list(
        "item_id", flat=True))  # fmt: skip
    ids |= set(DetailLine.objects.filter(bid=rfi.bid, linked_rfi_id=rfi.rfi_id).values_list(
        "item_id", flat=True))  # fmt: skip
    return sorted(ids & mapped)


def carry(bid: Bid, user: User) -> list[PurchasingException]:
    done = set(
        PurchasingException.objects.filter(
            bid=bid, source_kind=ExceptionSource.TAKEOFF_RFI
        ).values_list("source_rfi_id", flat=True)
    )
    mapped = set(PurchasingItem.objects.filter(bid=bid).values_list("item_id", flat=True))
    rfis = Rfi.objects.filter(bid=bid, origin="Takeoff", status__in=OPEN_RFI).order_by("rfi_id")
    added: list[PurchasingException] = []
    for rfi in rfis:
        if rfi.rfi_id in done:
            continue
        evidence = "; ".join(
            p for p in (f"Document {rfi.doc_id}" if rfi.doc_id else "", rfi.location,
                        rfi.conflict_between) if p)  # fmt: skip
        exc = PurchasingException(
            bid=bid,
            issue_id=next_issue_id(bid),
            source_kind=ExceptionSource.TAKEOFF_RFI.value,
            source_rfi_id=rfi.rfi_id,
            description=rfi.question,
            evidence=evidence,
            consequence=_consequence(rfi),
            action_needed=rfi.suggested_resolution,
            owner=str(rfi.owner_id) if rfi.owner_id else "",
            raised_on=timezone.localdate(),
            created_by=user,
        )
        exc.save(force_insert=True)
        for item_id in _affected(rfi, mapped):
            link(exc, LinkedRecord.ITEM, item_id, user)
        added.append(exc)
    return added


def carry_takeoff_rfis(bid_id: uuid.UUID, *, by: str) -> list[PurchasingException]:
    """Carry the bid's open takeoff RFIs into Exceptions; returns the Exceptions added."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    if not PurchasingWorkbook.objects.filter(bid=bid).exists():
        raise PurchasingStartRefused("Purchasing has not been started on this bid")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return carry(bid, user)
