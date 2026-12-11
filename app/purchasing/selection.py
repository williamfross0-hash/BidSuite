"""Quote selection and the derived 9.2b review flags of items and quotes (B45a).

select_quote() is the person's choice of the Selected (or estimate-basis) quote of an item.
A rule never switches it: 9.2b "Quote revised: References to the old Quote ID are kept. If it
was the Selected or estimate-basis quote, the item shows Not verified 'selected quote
superseded' and the selection is never switched automatically (§6, §13)" (AT-P10).

item_flags() and quote_flags() work the flags out from the stored rows each time they are
shown, so nothing is written when a quote is revised, a source is superseded or a vendor is
set to Do not use:
- "Not verified – selected quote superseded" / "Not verified – estimate-basis quote
  superseded": the chosen quote is no longer the Current quote of its slot.
- "Conditional – source superseded, recheck": every citation of the item is stale and an
  Exception "source superseded – recheck" linked to it is not Closed (9.2b Document rule).
- quote "Vendor Do not use" / "Vendor excluded in SAM.gov": the quote is kept and flagged.

TODO(design): 9.2b names the estimate-basis quote beside the Selected one but gives no
display text for it; built as "Not verified – estimate-basis quote superseded".
"""

import uuid

from django.db import transaction

from app.core.audit import audit_context
from app.purchasing.contracts import ExceptionStatus, LinkedRecord
from app.purchasing.initialbuild import SOURCE, _bid, _person
from app.purchasing.models import (
    ExceptionLink,
    PurchasingException,
    PurchasingItem,
    Quote,
    SourceCitation,
    Vendor,
)
from app.purchasing.quotes import QuoteRefused
from app.purchasing.ruleevents import DO_NOT_USE, SUPERSEDED
from app.purchasing.vendors import SAM_EXCLUDED

SELECTED_SUPERSEDED = "Not verified – selected quote superseded"
BASIS_SUPERSEDED = "Not verified – estimate-basis quote superseded"
CONDITIONAL = "Conditional – source superseded, recheck"
VENDOR_DO_NOT_USE = "Vendor Do not use"
VENDOR_SAM_EXCLUDED = "Vendor excluded in SAM.gov"


def select_quote(
    bid_id: uuid.UUID, item_id: str, quote_id: str, *, by: str, estimate_basis: bool = False
) -> PurchasingItem:
    """Choose a Current quote of the item as its Selected (or estimate-basis) quote."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        item = PurchasingItem.objects.select_for_update().get(bid=bid, item_id=item_id)
        quote = Quote.objects.filter(bid=bid, quote_id=quote_id, item_id=item_id).first()
        if quote is None or not quote.is_current or quote.slot_not_applicable_reason:
            raise QuoteRefused(f"{quote_id} is not a Current quote of {item_id}")
        vendor = Vendor.objects.filter(bid=bid, vendor_id=quote.vendor_id).first()
        if vendor is not None and vendor.use_flag == DO_NOT_USE:
            raise QuoteRefused(f"{quote_id} is from a Do not use vendor")
        if estimate_basis:
            item.estimate_basis_quote_id = quote_id
        else:
            item.selected_quote_id = quote_id
        item.updated_by = user
        item.save()
        return item


def _superseded(bid_id: uuid.UUID, quote_id: str | None) -> bool:
    if not quote_id:
        return False
    return not Quote.objects.filter(bid_id=bid_id, quote_id=quote_id, is_current=True).exists()


def item_flags(bid_id: uuid.UUID, item_id: str) -> list[str]:
    """The derived review flags of one Purchasing item (empty = none)."""
    item = PurchasingItem.objects.get(bid_id=bid_id, item_id=item_id)
    flags = [SELECTED_SUPERSEDED] if _superseded(bid_id, item.selected_quote_id) else []
    if _superseded(bid_id, item.estimate_basis_quote_id):
        flags.append(BASIS_SUPERSEDED)
    cites = SourceCitation.objects.filter(
        bid_id=bid_id, record_type=LinkedRecord.ITEM.value, record_id=item_id
    )
    if cites.exists() and not cites.filter(stale=False).exists():
        issues = ExceptionLink.objects.filter(
            bid_id=bid_id, record_type=LinkedRecord.ITEM.value, record_id=item_id
        ).values_list("issue_id", flat=True)
        recheck = PurchasingException.objects.filter(
            bid_id=bid_id, issue_id__in=list(issues), description=SUPERSEDED
        ).exclude(status=ExceptionStatus.CLOSED.value)
        if recheck.exists():
            flags.append(CONDITIONAL)
    return flags


def quote_flags(bid_id: uuid.UUID, quote_id: str) -> list[str]:
    """The derived flags of one quote: its vendor set to Do not use or excluded."""
    quote = Quote.objects.get(bid_id=bid_id, quote_id=quote_id)
    vendor = Vendor.objects.filter(bid_id=bid_id, vendor_id=quote.vendor_id).first()
    if vendor is None:
        return []
    flags = [VENDOR_DO_NOT_USE] if vendor.use_flag == DO_NOT_USE else []
    if vendor.sam_exclusion_status == SAM_EXCLUDED:
        flags.append(VENDOR_SAM_EXCLUDED)
    return flags
