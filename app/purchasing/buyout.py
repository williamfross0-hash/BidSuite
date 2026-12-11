"""Estimate-basis totals and buyout-versus-estimate variance (design 9.3; B45b).

estimate_totals(): "One estimate-basis quote per included item; base, options, alternates
and other-party responsibilities totaled separately" (9.3). Each included item counts one
quote only: its estimate-basis Quote ID, else its Selected quote, else its Recommended quote
(9.2a "Selected blank → a suitable recommendation is the estimate basis"). Groups: Base,
each option or alternate as written in the item's base/option/alternate field, and each
responsibility other than Contractor (Subcontractor, Government/owner-furnished, Existing to
remain). Each group shows its Known subtotal, its Complete delivered total (Unknown while any
item is not fully priced, never a partial subtotal shown as complete, 9.2a Summary) and the
counts of fully priced, partially priced and unpriced items (Purchasing §14).

variance(): "Buyout-versus-estimate variance by Item ID and work package; variances above the
threshold are flagged to the Pricing Approver" (9.3). Buyout = the Selected quote's Complete
delivered cost (Quotes is the buyout record, Purchasing §2A); estimate = the item's
basis-of-estimate amount (T5, Initial Build). Unknown on either side gives an Unknown
variance, which is never flagged as within the threshold.

TODO(design): Appendix B has no buyout variance threshold (amount or percent) and 4D.3 no
Defaults entry for it; built: the caller passes an amount; without one every known variance
reads "Not checked – variance threshold not set". Recommended: a Setting on the Defaults page.
TODO(design): "flagged to the Pricing Approver" names no notice or record; built: a derived
flag naming the role (no message, no Exception).
TODO(design): 9.2a gives no value list for base/option/alternate; built: blank or "Base" is
base scope, any other text is its own group.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from app.purchasing.contracts import Responsibility
from app.purchasing.models import PurchasingItem
from app.purchasing.quoteprices import QuoteCost, quote_cost
from app.rules.tracked import Marker, Tracked, total

BASE = "Base"
FULLY, PARTIALLY, UNPRICED = "Fully priced", "Partially priced", "Unpriced"
FLAG = "Flag to Pricing Approver"
NO_THRESHOLD = "Not checked – variance threshold not set"
VARIANCE_UNKNOWN = "Not checked – variance Unknown"
NO_PACKAGE = "(no work package)"


@dataclass(frozen=True)
class ItemBasis:
    item_id: str
    group: str
    quote_id: str | None
    cost: QuoteCost | None
    state: str


@dataclass(frozen=True)
class GroupTotal:
    group: str
    known_subtotal: Decimal
    delivered: Tracked  # Complete delivered total, Unknown unless every item is fully priced
    fully: int
    partially: int
    unpriced: int
    items: tuple[ItemBasis, ...]


@dataclass(frozen=True)
class Variance:
    key: str  # Item ID, or work package
    buyout: Tracked
    estimate: Tracked
    variance: Tracked
    flag: str


@dataclass(frozen=True)
class VarianceReport:
    items: tuple[Variance, ...]
    packages: tuple[Variance, ...]


def included(bid_id: uuid.UUID) -> list[PurchasingItem]:
    """Active items marked Include in estimate Yes (blank = not confirmed, left out)."""
    rows = PurchasingItem.objects.filter(bid_id=bid_id, active=True, include_in_estimate=True)
    return list(rows.order_by("item_id"))


def basis_quote(item: PurchasingItem) -> str | None:
    """The one estimate-basis quote of an item (9.3)."""
    return item.estimate_basis_quote_id or item.selected_quote_id or item.recommended_quote_id


def group_of(item: PurchasingItem) -> str:
    if item.responsibility and item.responsibility != Responsibility.CONTRACTOR.value:
        return item.responsibility
    text = item.alternate.strip()
    return BASE if not text or text.casefold() == BASE.casefold() else text


def _state(cost: QuoteCost | None) -> str:
    if cost is None or cost.extension.marker is Marker.UNKNOWN:
        return UNPRICED
    return FULLY if cost.complete else PARTIALLY


def estimate_totals(bid_id: uuid.UUID) -> list[GroupTotal]:
    """Totals of the estimate-basis quotes, one group per scope or responsibility."""
    groups: dict[str, list[ItemBasis]] = defaultdict(list)
    for item in included(bid_id):
        quote_id = basis_quote(item)
        cost = quote_cost(bid_id, quote_id) if quote_id else None
        groups[group_of(item)].append(
            ItemBasis(item.item_id, group_of(item), quote_id, cost, _state(cost))
        )
    out = []
    for name in sorted(groups, key=lambda g: (g != BASE, g)):
        rows = groups[name]
        costs = [r.cost for r in rows]
        known = total(Tracked(c.known_subtotal, Marker.NONE) for c in costs if c is not None)
        delivered = total(
            c.delivered if c is not None else Tracked.unknown("no quote") for c in costs
        )
        states = [r.state for r in rows]
        out.append(GroupTotal(
            name, known.known_subtotal, delivered.as_tracked(), states.count(FULLY),
            states.count(PARTIALLY), states.count(UNPRICED), tuple(rows),
        ))  # fmt: skip
    return out


def _flag(variance: Tracked, threshold: Tracked | None) -> str:
    if variance.value is None:
        return VARIANCE_UNKNOWN
    if threshold is None or threshold.value is None:
        return NO_THRESHOLD
    return FLAG if abs(variance.value) > threshold.value else ""


def _buyout(bid_id: uuid.UUID, item: PurchasingItem) -> Tracked:
    if not item.selected_quote_id:
        return Tracked.unknown("no Selected quote")
    return quote_cost(bid_id, item.selected_quote_id).delivered


def variance(bid_id: uuid.UUID, threshold: Tracked | None = None) -> VarianceReport:
    """Buyout minus basis-of-estimate amount by Item ID and by work package (9.3)."""
    items = []
    by_package: dict[str, list[Variance]] = defaultdict(list)
    for item in included(bid_id):
        buyout = _buyout(bid_id, item)
        estimate: Tracked = getattr(item, "basis_amount")  # noqa: B009
        diff = buyout - estimate
        row = Variance(item.item_id, buyout, estimate, diff, _flag(diff, threshold))
        items.append(row)
        by_package[item.work_package or NO_PACKAGE].append(row)
    packages = []
    for name in sorted(by_package):
        rows = by_package[name]
        diff = total(r.variance for r in rows).as_tracked()
        packages.append(Variance(
            name, total(r.buyout for r in rows).as_tracked(),
            total(r.estimate for r in rows).as_tracked(), diff, _flag(diff, threshold),
        ))  # fmt: skip
    return VarianceReport(tuple(items), tuple(packages))
