"""The threshold tier of step 7 price approval (design 5.4, 4D.2 3, 4D.3; block B97).

4D.3 "Approval threshold tiers ... used in 5.4 material test, step 7 price approval" and
4D.2 3 "A bid can never be set to approve at a lower level than the company table
requires": the bid price (T6, markups.price_summary; a service quote's own quote price,
7.11) picks the tier of the bid's own tiers (typedsnapshots.bid_tiers: the company tiers
copied at bid start, or the Bid Manager's override while it is not below them). The Pricing
Approver approves alone when they also hold that tier's approver designation on this bid;
otherwise a holder of it approves second (B120, steps.approve_price).

TODO(design): 5.4 and 7.3b do not say what price approval does when the bid has no tiers
(thresholds Unknown). Built as the plug approval does (romplug.required): the Pricing
Approver alone, and G-1 keeps the bid on HOLD for materiality Unknown.
TODO(design): with tiers on the bid and a bid price that is Unknown (or holds Unknown
items), the tier cannot be chosen without guessing; price approval is refused until the
price is known (5.1 "Unknown never becomes zero").
TODO(design): a Not verified price still picks its tier; the ApprovalRecord does not name
the tier, and a later price change outside 7.3's clearing list does not reopen the approval
(AI second review of B97, not a human review, medium findings 2, 3 and 6).
"""

from __future__ import annotations

from decimal import Decimal

from app.estimating import markups, typedsnapshots
from app.estimating.models import Bid
from app.estimating.romplug import _tier
from app.rules.tracked import Tracked


def _price(bid: Bid) -> Tracked:
    """The bid price: a service quote's own quote price (7.11), else the T6 bid price."""
    if hasattr(bid, "service_quote"):
        from app.servicequote import release  # service quotes price by their own strategy
        from app.servicequote.contracts import QuoteRefused

        try:
            return release.quote_price(bid).price
        except QuoteRefused as error:  # e.g. no pricing strategy chosen yet
            return Tracked.unknown(f"quote price: {error}")
    return markups.price_summary(bid).price


def price_cents(bid: Bid) -> Decimal | None:
    """The bid price an approver sees, to the cent; None while it is Unknown (B120)."""
    return _price(bid).to_cents().value


def required(bid: Bid) -> tuple[str | None, str]:
    """(the tier's approver designation or None, a refusal message or "")."""
    tiers = typedsnapshots.bid_tiers(bid)
    if not tiers:
        return None, ""
    price = _price(bid).to_cents()  # the tier follows the price the approver sees (5.1)
    if price.value is None:
        return None, (
            "price approval waits for a known bid price to choose the approval threshold "
            f"tier (the price is {price.marker.value or 'Unknown'})"
        )
    designation = _tier(tiers, price.value)
    if designation is None:
        return None, f"no approval threshold tier covers the bid price ${price.value:,.2f}"
    return designation, ""
