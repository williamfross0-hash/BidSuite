"""9.8 award record, approval authority and separation of duties (B52a).

9.8: "Award record (one per PO or subcontract package): the basis ...; the competing quotes
from the Quotes slots; the price-reasonableness method ...; and a sole-source justification
when there are fewer valid quotes than the package's expected number. The buyer prepares it,
and AI task PUR-06 may draft it." (B52c: an accepted PUR-06 draft is written only through
prepare(source="PUR-06", citations=...), app.ai.awarddraft; it is never approved by it.)
"Company threshold tiers (4D.3) include a kind 'PO or
subcontract release'. The approver must hold the designation for the tier that covers the
package value. The buyer who prepared the award record cannot approve it."

- prepare(): the buyer (a bid-team member) writes or rewrites the record until it is
  approved; competing_quotes is the package's Current quote IDs at that moment.
- quote_count(): (valid, expected) for the package: per item the valid Current quotes and the
  open slots, the package taking the fewest over its items.
- package_value(): total() of the delivered cost of each item's Selected quote; Unknown while
  any item has no Selected quote or an Unknown cost (5.1).
- approve(): refused for the person who prepared it (also a CHECK), while a needed sole-source
  justification is missing, while the package value is Unknown, while no tier covers it, or
  when the approver does not hold the tier's designation (role table). Stores the value and
  designation it was approved at (release check 11, B52b, compares them).
- problems(): release check 2 (B52b): no record, not approved, or too few valid quotes without
  a justification.

TODO(design): 4D.3 threshold tiers have no kind column (app/core, outside this block): the
bid's business-unit tiers in effect are used for "PO or subcontract release". Recommended: a
core block adding the kind to the tier set, then tier_for(kind=...).
TODO(design): 9.8 "the package's expected number" of quotes is not defined: built as the three
Quotes slots less any slot closed "Not applicable – contract source restriction" (9.2a).
"Valid quote" is not defined: a Current quote with a supplier, no HOLD reason and evidence
other than "price unavailable" or "no eligible supplier".
TODO(design): 9.8 "the person who releases a package cannot record receipt for it": there is
no receipt record yet (release is B52b; receipt is the receiving block's).
"""

import uuid
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from app.core import thresholds
from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.models import User
from app.purchasing.contracts import EvidenceType
from app.purchasing.flowdowns import _open
from app.purchasing.models import (
    AwardBasis,
    AwardRecord,
    PoPackage,
    PriceMethod,
    PurchasingItem,
    Quote,
)
from app.purchasing.quoteprices import quote_cost
from app.rules.status import PoStatus
from app.rules.tracked import Tracked, total

SOURCE = "Award record"  # change_log source (6.1)
SLOTS = 3  # Quotes 1-3 (9.2a)
NOT_VALID = frozenset({EvidenceType.PRICE_UNAVAILABLE.value, EvidenceType.NO_SUPPLIER.value})


class AwardRecordRefused(ValueError):
    """prepare() or approve() refused, with the reason."""


def items(bid_id: uuid.UUID, package_id: str) -> list[PurchasingItem]:
    return list(
        PurchasingItem.objects.filter(bid_id=bid_id, package_id=package_id).order_by("item_id")
    )


def competing(bid_id: uuid.UUID, package_id: str) -> list[Quote]:
    """The Current quotes in the Quotes slots of the package's items (closed slots left out)."""
    ids = [i.item_id for i in items(bid_id, package_id)]
    return list(
        Quote.objects.filter(bid_id=bid_id, item_id__in=ids, is_current=True)
        .filter(slot_not_applicable_reason__isnull=True)
        .order_by("item_id", "slot")
    )


def valid(quote: Quote) -> bool:
    return bool(
        quote.supplier_name.strip()
        and not quote.hold_reason
        and quote.evidence_type
        and quote.evidence_type not in NOT_VALID
    )


def quote_count(bid_id: uuid.UUID, package_id: str) -> tuple[int, int]:
    """(valid quotes, expected quotes) for the package: the fewest over its items."""
    rows = items(bid_id, package_id)
    if not rows:
        return 0, SLOTS
    current = Quote.objects.filter(
        bid_id=bid_id, item_id__in=[r.item_id for r in rows], is_current=True
    )
    counts = []
    for row in rows:
        mine = [q for q in current if q.item_id == row.item_id]
        closed = sum(1 for q in mine if q.slot_not_applicable_reason)
        counts.append((sum(1 for q in mine if valid(q)), SLOTS - closed))
    return min(c[0] for c in counts), min(c[1] for c in counts)


def package_value(bid_id: uuid.UUID, package_id: str) -> Tracked:
    """total() of the Selected quotes' delivered cost; Unknown while any part is Unknown."""
    parts = []
    for row in items(bid_id, package_id):
        if row.selected_quote_id is None:
            parts.append(Tracked.unknown(f"{row.item_id} has no Selected quote"))
        else:
            parts.append(quote_cost(bid_id, row.selected_quote_id).delivered)
    if not parts:
        return Tracked.unknown("the package has no items")
    summed = total(parts)
    if not summed.complete:
        return Tracked.unknown(f"{summed.unknown_count} item(s) unpriced")
    return summed.as_tracked()


def _justification_missing(bid_id: uuid.UUID, record: AwardRecord) -> str:
    have, expected = quote_count(bid_id, record.package_id)
    if have < expected and not record.sole_source_justification.strip():
        return f"{have} valid quote(s), {expected} expected, and no sole-source justification"
    return ""


def prepare(
    bid_id: uuid.UUID,
    package_id: str,
    *,
    by: str,
    basis: AwardBasis,
    price_method: PriceMethod,
    narrative: str = "",
    sole_source_justification: str = "",
    source: str = "Manual",
    citations: list[dict[str, object]] | None = None,
) -> AwardRecord:
    """Write (or rewrite, until approved) the package's award record as its buyer.
    citations: the accepted PUR-06 draft's citations (B52c); None for a person's record."""
    bid, user = _open(bid_id, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        package = PoPackage.objects.filter(bid=bid, package_id=package_id).first()
        if package is None:
            raise AwardRecordRefused(f"{package_id} is not a package of this bid")
        if package.status == PoStatus.WITHDRAWN.value:
            raise AwardRecordRefused(f"{package_id} is withdrawn")
        record = (
            AwardRecord.objects.select_for_update().filter(bid=bid, package_id=package_id).first()
        )
        if record is not None and record.approved_by_id is not None:
            raise AwardRecordRefused("an approved award record is not changed")
        if record is None:
            record = AwardRecord(bid=bid, package_id=package_id, created_by=user)
        record.basis = AwardBasis(basis).value
        record.price_method = PriceMethod(price_method).value
        record.narrative = narrative.strip()
        record.sole_source_justification = sole_source_justification.strip()
        record.source = source
        record.citations = citations
        record.competing_quotes = [q.quote_id for q in competing(bid.bid_id, package_id)]
        record.prepared_by = user
        record.updated_by = user
        record.save()
        return record


def approve(bid_id: uuid.UUID, package_id: str, *, by: str) -> AwardRecord:
    """The approver's decision (9.8 authority and separation of duties)."""
    user = User.objects.filter(pk=int(by)).first() if by.isdecimal() else None
    if user is None:
        raise AwardRecordRefused("no such person")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        record = (
            AwardRecord.objects.select_for_update()
            .select_related("bid")
            .filter(bid_id=bid_id, package_id=package_id)
            .first()
        )
        if record is None:
            raise AwardRecordRefused(f"{package_id} has no award record")
        if record.approved_by_id is not None:
            raise AwardRecordRefused("the award record is already approved")
        if record.prepared_by_id == user.pk:
            raise AwardRecordRefused("the buyer who prepared the award record cannot approve it")
        missing = _justification_missing(bid_id, record)
        if missing:
            raise AwardRecordRefused(missing)
        value = package_value(bid_id, package_id)
        if value.value is None:
            raise AwardRecordRefused(f"the package value is Unknown ({value.reason})")
        unit = record.bid.business_unit_id
        tier = thresholds.tier_for(unit, value.value)
        if tier is None:
            raise AwardRecordRefused(f"no approval tier of unit {unit} covers {value.value:.2f}")
        needed = tier.approver_designation
        if not DbRoleTable().holds(str(user.pk), needed):
            raise AwardRecordRefused(
                f"the package value {value.value:.2f} is in tier {tier.tier_no}, "
                f"which needs the {needed} designation"
            )
        record.approved_by = user
        record.approved_at = timezone.now()
        record.approver_designation = needed
        record.approved_value = Decimal(value.value)
        record.updated_by = user
        record.save()
        return record


def problems(bid_id: uuid.UUID, package_id: str) -> list[str]:
    """Release check 2 (9.8): why the award record does not pass, or []."""
    record = AwardRecord.objects.filter(bid_id=bid_id, package_id=package_id).first()
    if record is None:
        return ["no award record"]
    reasons = []
    missing = _justification_missing(bid_id, record)
    if missing:
        reasons.append(missing)
    if record.approved_by_id is None:
        reasons.append("award record not approved")
    return reasons
