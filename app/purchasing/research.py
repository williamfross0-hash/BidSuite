"""Writing an accepted PUR-05 supplier offer (Update and Source, design 9.1, 9.2a Quotes,
5.5, 5.6; block B46c1). Called by app.ai.purtasks inside the Review panel decision (10.4
4), so a refusal here undoes the decision and nothing is written.

An accepted offer becomes a Current Quote record in the free slot it names, through
quotes.place_quote, so every 9.2a / Purchasing §7–§10 rule applies: Search_Mode (blank or
invalid refuses), Do not use and aliases, Vendors list only, the Prioritize fallback reason,
distinct legal selling entities, locked / reserved / closed slots. Its public price,
currency, selling unit, lead time, availability, date checked and source URL go to
quote_price through quoteprices.set_price: a number keeps the marker the gateway gave it
(no document citation = Not verified, 10.4 2) with the URL as its source; none = Unknown
("not shown on the public page"). Rank 1
becomes the item's Recommended Quote ID unless a Current recommendation exists. The
drafted RFQ is kept as the quote's next action. Each written text field sets its Agent
Baseline (9.5) on the Quotes sheet.

Record control (9.2a): an item whose Research action is Keep or Exclude, or a slot already
held by a Current record, is never changed: the offer becomes one proposed-update Exception
(HOLD No) linked to the item or the quote in the slot.

Ethics (5.6, CLAUDE.md): an RFQ draft that names another supplier of this bid (a quote's
supplier or a listed vendor) or carries another quote's number is refused.

TODO(design): 9.1 "draft RFQs" names no record and 7.9c supplier messages are not built:
the draft is kept as the quote's Next action ("RFQ draft: …"), to be moved to a 7.9c message
draft (sent only when a person presses Send) when that block exists.
TODO(design): 9.1 does not say whether PUR-05 may replace an unlocked Current quote: it
fills only empty slots (an occupied slot gives a proposed update).
TODO(design): 10.4 2 cites documents only; a web price has a URL, not a Doc ID and page, so
it stays Not verified after acceptance (source = the URL) until a person records the
supplier's offer. Recommended: a URL citation type, or a person's "checked" action.
TODO(design): a "Formal supplier quotation" needs the supplier's reference and date (§9);
research from public information cannot supply one, so that evidence type is refused here.
"""

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db import transaction

from app.core.audit import audit_context
from app.purchasing.aiaccept import (
    LOCKING,
    AcceptRefused,
    _proposed,
    baseline,
)
from app.purchasing.contracts import EvidenceType, FallbackReason, LinkedRecord
from app.purchasing.models import PurchasingItem, Quote, QuotePrice, Vendor
from app.purchasing.quoteprices import set_price
from app.purchasing.quotes import QuoteRefused, current, place_quote
from app.purchasing.vendors import names
from app.purchasing.workbooksheets import QUOTE_TEXT, RECOMMENDATION
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TASK = "PUR-05"
SOURCE = "Purchasing AI review"
RFQ_PREFIX = "RFQ draft: "
QUOTE_FIELDS = ("contact", "email", "telephone", "address", "website", "rfq_url",
                "us_presence", "manufacturer", "model_number", "seller_sku", "match",
                "deviations", "eligibility", "ranking_reason", "missing_evidence")  # fmt: skip
HEADERS = dict(QUOTE_TEXT) | dict(RECOMMENDATION)


def _amount(value: Mapping[str, Any] | None, url: str, why: str) -> Tracked:
    """A proposed TrackedOut with its marker kept and the URL as its source; none = Unknown."""
    if not value or value.get("value") is None:
        return Tracked.unknown(why)
    marker = Marker(value.get("marker") or Marker.NONE.value)
    return Tracked(Decimal(value["value"]), marker, source_ref=url or None)


def _other_names(bid: Bid, supplier: str, vendor_id: str) -> set[str]:
    """Every other supplier name (folded) and quote number of this bid (5.6)."""
    own = supplier.strip().casefold()
    found = {q.supplier_name.strip().casefold() for q in Quote.objects.filter(bid=bid)}
    for vendor in Vendor.objects.filter(bid=bid):
        aliases = names(vendor)
        if vendor.vendor_id != vendor_id and own not in aliases:
            found |= aliases
        else:
            found -= aliases
    numbers = QuotePrice.objects.filter(bid=bid).values_list("quote_number", flat=True)
    found |= {n.strip().casefold() for n in numbers}
    return {n for n in found if n and n != own}


def check_rfq(bid: Bid, row: Mapping[str, Any]) -> str:
    """The RFQ draft, refused when it carries another supplier's name or quote number."""
    draft = str(row.get("rfq_draft") or "").strip()
    text = draft.casefold()
    others = _other_names(bid, str(row["supplier_name"]), str(row.get("vendor_id") or ""))
    if any(n in text for n in others):
        raise AcceptRefused("An RFQ never carries another supplier's name or quote number (5.6)")
    return draft


def accept_offer(bid: Bid, user: User, row: Mapping[str, Any], *, person: bool) -> None:
    """Write one accepted PUR-05 offer (see the module docstring)."""
    item = PurchasingItem.objects.filter(bid=bid, item_id=row["item_id"]).first()
    if item is None or not item.active:
        raise AcceptRefused(f"{row['item_id']} is not an active Purchasing item of this bid")
    evidence = row.get("evidence_type") or ""
    if evidence not in EvidenceType.__members__.values() or evidence == EvidenceType.FORMAL:
        raise AcceptRefused(f"Not an evidence type research can give: {evidence!r}")
    draft = check_rfq(bid, row)
    slot = int(row["slot"])
    findings = {k: row.get(k) for k in ("supplier_name", "slot", "evidence_type", "source_url")}
    if item.research_action in LOCKING:
        _proposed(bid, user, TASK, LinkedRecord.ITEM, item.item_id, findings, [])
        return
    held = current(bid, item.item_id).get(slot)
    if held is not None:
        _proposed(bid, user, TASK, LinkedRecord.QUOTE, held.quote_id, findings, [])
        return
    texts = {k: str(row.get(k) or "").strip() for k in QUOTE_FIELDS}
    texts["next_action"] = RFQ_PREFIX + draft if draft else ""
    url = str(row.get("source_url") or "").strip()
    try:
        quote = place_quote(
            bid.bid_id, item.item_id, slot, supplier_name=row["supplier_name"], by=str(user.pk),
            vendor_id=row.get("vendor_id") or None, evidence_type=EvidenceType(evidence),
            fallback_reason=FallbackReason(row["fallback_reason"])
            if row.get("fallback_reason") else None,
            evidence=f"{TASK}: {url}" if url else "", **texts,
        )  # fmt: skip
        set_price(
            bid.bid_id, quote.quote_id, by=str(user.pk), source_reference=url,
            unit_price=_amount(row.get("unit_price"), url, "not shown on the public page"),
            lead_time=_amount(row.get("lead_time"), url, "not shown on the public page"),
            currency=str(row.get("currency") or ""),
            selling_unit=str(row.get("selling_unit") or ""),
            availability=str(row.get("availability") or ""),
            date_checked=TrackedDate(date.today(), Marker.NONE, source_ref=url or TASK),
        )  # fmt: skip
    except (QuoteRefused, ValueError) as exc:
        raise AcceptRefused(str(exc)) from None
    with transaction.atomic(), audit_context(person=str(user.pk), source=SOURCE):
        if int(row.get("rank") or 0) == 1 and not _recommended(bid, item):
            item.recommended_quote_id, item.updated_by = quote.quote_id, user
            item.save()
        shown = {HEADERS[k]: v for k, v in texts.items() if v}
        baseline(bid, user, "quotes", quote.quote_id, shown, person=person)


def _recommended(bid: Bid, item: PurchasingItem) -> bool:
    """The item already has a Current recommended quote."""
    rid = item.recommended_quote_id
    return bool(rid) and Quote.objects.filter(bid=bid, quote_id=rid, is_current=True).exists()
