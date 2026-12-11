"""Quote price, order basis, delivery and terms, and the 9.3 cost rules of one quote (B45b).

set_price() records the 9.2a Quotes "Price and order basis" and "Delivery and terms" groups
of a Current quote in its QuotePrice side table. The supplier's offer is kept as given
(CLAUDE.md "Original supplier quotes are never edited"): a known value is never changed, a
new offer is a revised quote (quotes.revise_quote); only Unknown or blank fields can be
filled in later ("Missing price, tax, freight and fees are blank numeric inputs with
status", 9.2a).

quote_cost() works out the calculated fields (design 9.3, Purchasing §6, §14):
- "Takeoff quantity, waste and purchase-unit rounding are used as delivered; rounding is
  never applied twice. Supplier pack and minimum-order rounding happen at the quote level":
  the required quantity defaults to the item's quantity exactly as Initial Build carried it
  (no waste or rounding added); only the selling units ordered are rounded up here.
- "Calculate cost from selling units ordered": extension = vendor order quantity × price
  per selling unit.
- "Known subtotal vs Complete delivered cost: the latter only when every component (price,
  freight, tax, fees) is known or documented as zero/not applicable."
- "Tax exemption is never assumed for a government project": on a Federal, Defense or State
  and local bid, tax Known zero or Not applicable is refused without a documented source.

TODO(design): 9.2a lists "pack content" and "base-unit conversion" without defining them;
built: conversion = base units per selling unit (Tracked), pack content = text, selling
units ordered rounded up to whole units, then at least the minimum order (selling units).
TODO(design): 9.3 "government project" is not mapped to bid types; built: every bid type
but Commercial (4D.4 A).
TODO(design): 9.2a "net to buy" has no formula; the required quantity defaults to the user
override when it is known, else the documented quantity (allowance/committed not applied).
"""

import uuid
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Any

from django.db import transaction

from app.core.audit import audit_context
from app.estimating.contracts import BidType
from app.purchasing.initialbuild import _bid, _person
from app.purchasing.models import PurchasingItem, Quote, QuotePrice
from app.purchasing.quotes import QuoteRefused
from app.rules.tracked import Marker, Tracked, TrackedDate, total

SOURCE = "Quotes"
NOT_ENTERED = "Not entered"
GOVERNMENT = frozenset({BidType.FEDERAL, BidType.STATE_LOCAL, BidType.DEFENSE})
AMOUNTS = ("unit_price", "minimum_order", "required_qty", "conversion", "discounts",
           "freight", "tax", "other_charges", "lead_time")  # fmt: skip
DATES = ("quote_date", "expiration", "date_checked", "quoted_delivery")
TEXTS = ("quote_number", "currency", "selling_unit", "pack_content", "price_tier",
         "completeness", "stock", "availability", "lead_time_clock", "destination",
         "payment_terms", "retainage", "warranty", "return_terms", "source_reference")  # fmt: skip
FACTORS = ("unit_price", "required_qty", "conversion")  # never Not applicable (5.1)
COMPLETE = "Complete delivered cost"
KNOWN_SUBTOTAL = "Known subtotal"


class PriceRefused(QuoteRefused):
    """set_price() refused: archived quote, changed known value, or an assumed tax exemption."""


@dataclass(frozen=True)
class QuoteCost:
    """The calculated 9.2a price fields of one quote. delivered is the Complete delivered
    cost, Unknown while any component is Unknown; known_subtotal never stands for it."""

    quote_id: str
    order_qty: Tracked  # selling units ordered (pack and minimum-order rounding)
    normalized_unit_price: Tracked  # per base unit
    extension: Tracked
    known_subtotal: Decimal
    unknown_count: int
    delivered: Tracked

    @property
    def complete(self) -> bool:
        return self.delivered.marker is not Marker.UNKNOWN

    @property
    def label(self) -> str:
        if self.complete:
            return COMPLETE
        return f"{KNOWN_SUBTOTAL} ({self.unknown_count} component(s) Unknown)"


def _filled(value: object) -> bool:
    if isinstance(value, (Tracked, TrackedDate)):
        return value.marker is not Marker.UNKNOWN
    return bool(value)


def _required(item: PurchasingItem) -> Tracked:
    """The item's quantity as delivered (9.3: no waste or rounding added here)."""
    override: Tracked = getattr(item, "override_qty")  # noqa: B009
    if override.marker is not Marker.UNKNOWN:
        return override
    documented: Tracked = getattr(item, "documented_qty")  # noqa: B009
    return documented


def _blank(bid_id: uuid.UUID, quote: Quote) -> QuotePrice:
    row = QuotePrice(bid_id=bid_id, quote_id=quote.quote_id)
    for name in AMOUNTS:
        setattr(row, name, Tracked.unknown(NOT_ENTERED))
    for name in DATES:
        setattr(row, name, TrackedDate.unknown(NOT_ENTERED))
    item = PurchasingItem.objects.get(bid_id=bid_id, item_id=quote.item_id)
    row.required_qty = _required(item)  # type: ignore[assignment]
    return row


def _check_tax(bid_type: str, tax: Tracked) -> None:
    exempt = tax.marker in (Marker.KNOWN_ZERO, Marker.NOT_APPLICABLE)
    if exempt and BidType(bid_type) in GOVERNMENT and not tax.source_ref:
        raise PriceRefused(
            "Tax exemption is never assumed for a government project (9.3): give the "
            "document that shows tax is zero or not applicable as its source"
        )


def set_price(bid_id: uuid.UUID, quote_id: str, *, by: str, **values: Any) -> QuotePrice:
    """Record price, order basis, delivery and terms of a Current quote (9.2a Quotes)."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    unknown = set(values) - set(AMOUNTS) - set(DATES) - set(TEXTS)
    if unknown:
        raise PriceRefused(f"not a Price or Delivery field: {sorted(unknown)}")
    for name in FACTORS:
        value = values.get(name)
        if isinstance(value, Tracked) and value.marker is Marker.NOT_APPLICABLE:
            raise PriceRefused(f"{name} is a factor and cannot be Not applicable (5.1)")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        quote = Quote.objects.filter(bid=bid, quote_id=quote_id).first()
        if quote is None or not quote.is_current or quote.slot_not_applicable_reason:
            raise PriceRefused(f"{quote_id} is not a Current quote: its record is kept as given")
        row = QuotePrice.objects.select_for_update().filter(bid=bid, quote_id=quote_id).first()
        new = row is None
        if row is None:
            row = _blank(bid.bid_id, quote)
            row.created_by = user
        for name, value in values.items():
            old = getattr(row, name)
            if not new and _filled(old) and old != value:
                raise PriceRefused(
                    f"{name} of {quote_id} is already recorded; a changed offer is a "
                    "revised quote (new Quote ID)"
                )
            setattr(row, name, value)
        _check_tax(bid.bid_type, getattr(row, "tax"))  # noqa: B009
        row.updated_by = user
        row.save()
        return row


def _order_qty(row: QuotePrice) -> Tracked:
    """Selling units ordered: base units / conversion, rounded up, then the minimum order."""
    required: Tracked = getattr(row, "required_qty")  # noqa: B009
    conversion: Tracked = getattr(row, "conversion")  # noqa: B009
    units = required / conversion
    if units.value is None:
        return units
    whole = units.value.to_integral_value(rounding=ROUND_CEILING)
    minimum: Tracked = getattr(row, "minimum_order")  # noqa: B009
    if minimum.marker is Marker.NOT_APPLICABLE:
        return Tracked(whole, units.marker, source_ref="calculated")
    if minimum.value is None:
        return Tracked.unknown("minimum order Unknown")
    weak = Marker.NOT_VERIFIED if Marker.NOT_VERIFIED in (units.marker, minimum.marker) else (
        Marker.NONE)  # fmt: skip
    return Tracked(max(whole, minimum.value), weak, source_ref="calculated")


def quote_cost(bid_id: uuid.UUID, quote_id: str) -> QuoteCost:
    """The calculated price fields of one quote (Unknown parts stay Unknown, 5.1)."""
    row = QuotePrice.objects.filter(bid_id=bid_id, quote_id=quote_id).first()
    if row is None:
        none = Tracked.unknown("no price recorded")
        return QuoteCost(quote_id, none, none, none, Decimal(0), 1, none)
    order = _order_qty(row)
    price: Tracked = getattr(row, "unit_price")  # noqa: B009
    extension = order * price
    discounts: Tracked = getattr(row, "discounts")  # noqa: B009
    parts = [extension, discounts.negate()] + [
        getattr(row, n) for n in ("freight", "tax", "other_charges")
    ]
    summed = total(parts)
    delivered = summed.as_tracked() if summed.complete else Tracked.unknown(
        f"{summed.unknown_count} component(s) Unknown")  # fmt: skip
    return QuoteCost(
        quote_id=quote_id,
        order_qty=order,
        normalized_unit_price=price / getattr(row, "conversion"),  # noqa: B009
        extension=extension,
        known_subtotal=summed.known_subtotal,
        unknown_count=summed.unknown_count,
        delivered=delivered,
    )
