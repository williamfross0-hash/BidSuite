"""Quotes sheet: quote slots under Search_Mode, locks and the mandatory seller (9.2a; B43).

place_quote() is the one way a supplier offer enters a slot (a person's entry now, PUR-01
results in B46). It runs the Search_Mode guard first (vendors.gate) and then the 9.2a rules:
- Do not use refuses the seller, its aliases (trading names) and listings, in every mode;
- a listed vendor needs Use = "Use" (blank is not permission) and enters as Listed;
- an outside-list supplier enters as "Outside list – approval not established"; Vendors
  list only refuses it (AT-P1); Prioritize needs a fallback reason (Purchasing §7);
- one Current record per Item ID and slot; a locked slot (Keep this quote), the reserved
  Quote 1 of a mandatory seller and a slot closed by a single-seller contract are never
  replaced (§8, §10); three distinct sellers per item (§9).
revise_quote() gives a revised offer a new Quote ID and archives the predecessor (§10).
reserve_mandatory() reserves Quote 1 for a seller the contract or an approval record
requires (§8): with single_seller, Quotes 2 and 3 read "Not applicable – contract source
restriction" (AT-P4); if the seller is Do not use, excluded in SAM.gov, outside the US or
absent from a strict Vendors list it stays in Quote 1, the item goes to HOLD and an
Exception is logged (AT-P5).

TODO(design): Quote ID form not fixed (9.2b); built QTE-<NNNN>. Whether a contract permits
only one seller has no T1 field; the person passes single_seller. "Approval conflict" (9.2a
HOLD case) has no detectable rule; not raised automatically. A slot 2/3 that is locked when
single_seller is set is refused (unlock first) rather than overridden either way.
TODO(design): 9.2b "item shows Not verified 'selected quote superseded'" is a display rule
of the Purchasing sheet (B45); revise_quote keeps the item's quote references unchanged.
"""

import re
import uuid
from typing import Any

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.purchasing.contracts import (
    SLOT_NOT_APPLICABLE,
    EvidenceType,
    FallbackReason,
    HoldReason,
    LinkedRecord,
    ListedStatus,
    SearchMode,
)
from app.purchasing.exceptions import link
from app.purchasing.initialbuild import _bid, _person
from app.purchasing.models import PurchasingItem, Quote, Vendor
from app.purchasing.vendors import (
    INVALID_MODE,
    NOT_IN_US,
    SAM_EXCLUDED,
    do_not_use,
    gate,
    log_exception,
    names,
    workbook,
)

SOURCE = "Quotes"
QUOTE_PREFIX = "QTE-"
_NUMBER = re.compile(rf"^{QUOTE_PREFIX}(\d+)$")
_KEPT = ("item_id", "slot", "vendor_id", "listed_status", "supplier_name", "mandatory_seller",
         "requirement_source", "hold_reason", "fallback_reason", "evidence_type")  # fmt: skip


class QuoteRefused(Exception):
    """A 9.2a / Purchasing §7–§10 rule refused the quote."""


def next_quote_id(bid: Bid) -> str:
    ids = Quote.objects.filter(bid=bid).values_list("quote_id", flat=True)
    numbers = [int(m.group(1)) for i in ids if (m := _NUMBER.match(i))]
    return f"{QUOTE_PREFIX}{max(numbers, default=0) + 1:04d}"


def current(bid: Bid, item_id: str) -> dict[int, Quote]:
    """The item's Current record per slot."""
    rows = Quote.objects.filter(bid=bid, item_id=item_id, is_current=True)
    return {q.slot: q for q in rows}


def _item(bid: Bid, item_id: str) -> PurchasingItem:
    item = PurchasingItem.objects.filter(bid=bid, item_id=item_id).first()
    if item is None or not item.active:
        raise QuoteRefused(f"{item_id} is not an active Purchasing item of this bid")
    return item


def _free(slot_quote: Quote | None) -> None:
    """Refuse a slot that may not be replaced; archive one that may."""
    if slot_quote is None:
        return
    if slot_quote.keep_lock:
        raise QuoteRefused(f"slot {slot_quote.slot} is locked (Keep this quote)")
    if slot_quote.mandatory_seller:
        raise QuoteRefused("Quote 1 is reserved for the mandatory seller")
    if slot_quote.slot_not_applicable_reason:
        raise QuoteRefused(f"slot {slot_quote.slot}: {SLOT_NOT_APPLICABLE}")
    slot_quote.is_current = False
    slot_quote.save()


def _new(bid: Bid, user: User, **fields: Any) -> Quote:
    quote = Quote(bid=bid, quote_id=next_quote_id(bid), is_current=True, created_by=user,
                  **fields)  # fmt: skip
    quote.save(force_insert=True)
    return quote


def _listing(
    bid: Bid, mode: SearchMode, supplier_name: str, vendor_id: str | None,
    fallback: FallbackReason | None,
) -> tuple[Vendor | None, str]:  # fmt: skip
    """The vendor and listed status of an offer under the mode in force (§7)."""
    if vendor_id is not None:
        vendor = Vendor.objects.filter(bid=bid, vendor_id=vendor_id).first()
        if vendor is None:
            raise QuoteRefused(f"no vendor {vendor_id} on this bid")
        if vendor.use_flag != "Use":
            raise QuoteRefused(f"{vendor_id} is not marked Use (blank is not permission)")
        return vendor, ListedStatus.LISTED.value
    if do_not_use(bid, supplier_name):
        raise QuoteRefused(f"{supplier_name} is Do not use (or its alias)")
    key = supplier_name.strip().casefold()
    if any(key in names(v) for v in Vendor.objects.filter(bid=bid)):
        raise QuoteRefused(f"{supplier_name} is on the Vendors list: quote it by its Vendor ID")
    if mode == SearchMode.LIST_ONLY:
        raise QuoteRefused("Vendors list only: an outside-list supplier is never quoted")
    if mode == SearchMode.PRIORITIZE and fallback is None:
        raise QuoteRefused("Prioritize mode: an outside-list quote needs a fallback reason")
    return None, ListedStatus.OUTSIDE_LIST.value


def place_quote(
    bid_id: uuid.UUID, item_id: str, slot: int, *, supplier_name: str, by: str,
    vendor_id: str | None = None, fallback_reason: FallbackReason | None = None,
    evidence_type: EvidenceType | None = None, **fields: Any,
) -> Quote:  # fmt: skip
    """Put a supplier offer in slot 1–3 of an item as its Current record."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        mode = gate(bid, user)  # logs the Exception in its own committed transaction
    if mode is None:
        raise QuoteRefused(f"{INVALID_MODE}: no supplier search or quote")
    if slot not in (1, 2, 3):
        raise QuoteRefused("Slot is 1, 2 or 3")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        _item(bid, item_id)
        vendor, listed = _listing(bid, mode, supplier_name, vendor_id, fallback_reason)
        name = vendor.legal_name if vendor else supplier_name.strip()
        slots = current(bid, item_id)
        for other in slots.values():
            same = vendor is not None and other.vendor_id == vendor.vendor_id
            if other.slot != slot and (same or other.supplier_name.casefold() == name.casefold()):
                raise QuoteRefused(f"{name} already holds slot {other.slot} of {item_id}")
        _free(slots.get(slot))
        return _new(
            bid, user, item_id=item_id, slot=slot, supplier_name=name,
            vendor_id=vendor.vendor_id if vendor else None, listed_status=listed,
            fallback_reason=FallbackReason(fallback_reason).value if fallback_reason else None,
            evidence_type=EvidenceType(evidence_type).value if evidence_type else None,
            **fields,
        )  # fmt: skip


def revise_quote(bid_id: uuid.UUID, quote_id: str, *, by: str, **fields: Any) -> Quote:
    """A revised offer: a new Quote ID in the same slot; the predecessor is archived."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        old = Quote.objects.select_for_update().get(bid=bid, quote_id=quote_id)
        if not old.is_current or old.keep_lock or old.slot_not_applicable_reason:
            raise QuoteRefused(f"{quote_id} is archived, locked or a closed slot")
        kept = {name: getattr(old, name) for name in _KEPT}
        old.is_current = False
        old.save()
        return _new(bid, user, supersedes_quote_id=old.quote_id, **{**kept, **fields})


def set_lock(bid_id: uuid.UUID, quote_id: str, keep: bool, *, by: str) -> Quote:
    """Keep this quote Yes/No (a person's choice, preserved on re-upload, §13)."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        quote = Quote.objects.select_for_update().get(bid=bid, quote_id=quote_id)
        quote.keep_lock = keep
        quote.updated_by = user
        quote.save()
        return quote


def hold_reasons(mode: str, vendor: Vendor | None, us_presence: str) -> list[HoldReason]:
    """The 9.2a mandatory-seller HOLD cases that apply (Purchasing §8)."""
    reasons = []
    if vendor is not None and vendor.use_flag == "Do not use":
        reasons.append(HoldReason.DO_NOT_USE)
    if mode == SearchMode.LIST_ONLY.value and (vendor is None or vendor.use_flag != "Use"):
        reasons.append(HoldReason.NOT_ON_STRICT_LIST)
    if NOT_IN_US in (us_presence, vendor.us_presence if vendor else ""):
        reasons.append(HoldReason.OUTSIDE_US)
    if vendor is not None and vendor.sam_exclusion_status == SAM_EXCLUDED:
        reasons.append(HoldReason.SAM_EXCLUDED)
    return reasons


def reserve_mandatory(
    bid_id: uuid.UUID, item_id: str, *, supplier_name: str, requirement_source: str, by: str,
    req_id: str | None = None, vendor_id: str | None = None, us_presence: str = "",
    single_seller: bool = False, **fields: Any,
) -> Quote:  # fmt: skip
    """Reserve Quote 1 for a mandatory seller; HOLD the item when a §8 case applies."""
    if not requirement_source.strip():
        raise QuoteRefused(
            "a seller is mandatory only when the contract or an approval requires it"
        )
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        item = _item(bid, item_id)
        key = supplier_name.strip().casefold()
        vendors = Vendor.objects.filter(bid=bid)
        vendor = (vendors.filter(vendor_id=vendor_id).first() if vendor_id
                  else next((v for v in vendors if key in names(v)), None))  # fmt: skip
        reasons = hold_reasons(workbook(bid).search_mode, vendor, us_presence)
        slots = current(bid, item_id)
        _free(slots.get(1))
        if single_seller:
            for slot in (2, 3):
                if slots.get(slot) and slots[slot].slot_not_applicable_reason:
                    continue
                _free(slots.get(slot))
                _new(bid, user, item_id=item_id, slot=slot,
                     slot_not_applicable_reason=SLOT_NOT_APPLICABLE)  # fmt: skip
        listed = vendor is not None and vendor.use_flag == "Use"
        quote = _new(
            bid, user, item_id=item_id, slot=1, mandatory_seller=True,
            supplier_name=vendor.legal_name if vendor else supplier_name.strip(),
            vendor_id=vendor.vendor_id if vendor else None,
            listed_status=(ListedStatus.LISTED if listed else ListedStatus.OUTSIDE_LIST).value,
            requirement_source=requirement_source, us_presence=us_presence,
            hold_reason=reasons[0].value if reasons else None, **fields,
        )  # fmt: skip
        item.mandatory_seller_req_id = req_id or item.mandatory_seller_req_id
        if reasons:
            item.hold = True
            exc = log_exception(
                bid, user, f"Mandatory seller HOLD: {'; '.join(r.value for r in reasons)}",
                evidence=f"{quote.supplier_name} – {requirement_source}", hold=True,
                consequence="Item on HOLD; the seller stays in Quote 1 as reference",
                action_needed="Decision by the contract owner or an authorized official",
                owner=str(user.pk),
            )  # fmt: skip
            link(exc, LinkedRecord.ITEM, item_id, user)
            link(exc, LinkedRecord.QUOTE, quote.quote_id, user)
            if vendor is not None:
                link(exc, LinkedRecord.VENDOR, vendor.vendor_id, user)
        item.updated_by = user
        item.save()
        return quote
