"""New purchasing items with the -PUR suffix (9.1, 9.2a, 6.2; B42b).

add_item() adds an item that Purchasing finds and takeoff and the estimate do not carry
(9.1 "map Item IDs (new items get -PUR)"; Purchasing §3 "otherwise assign a permanent ID in
the takeoff scheme with a purchasing suffix (e.g., -PUR) and record the source"): one
core Item of origin PUR and its Purchasing row, in one transaction. The Item ID is permanent
(6.2): it is never renumbered and the item is never deleted.

TODO(design): 6.2 gives only the suffix; built: <PKG>-<NNNN>-PUR, the takeoff scheme
<PKG>-<NNNN> (core.items) plus -PUR, where NNNN is one more than the highest number any
<PKG>-<NNNN> or <PKG>-<NNNN>-PUR item uses on the bid, so a -PUR number never repeats a
takeoff number. A source is required (Purchasing §3 "record the source"); it is kept on the
documented quantity and in the notes. The quantity basis is the caller's (9.2a list),
User-entered when not given. The basis-of-estimate amount is Unknown (no estimate line).
"""

import re
import uuid
from dataclasses import replace

from django.db import transaction

from app.core.audit import audit_context
from app.core.items import NUMBER_DIGITS, create_item
from app.core.models import Item, ItemOrigin
from app.purchasing.contracts import PurchasingStartRefused, QuantityBasis
from app.purchasing.initialbuild import SOURCE, _bid, _person
from app.purchasing.models import PurchasingItem, PurchasingWorkbook
from app.rules.tracked import Tracked

SUFFIX = "-PUR"
_PREFIX = re.compile(r"^[A-Za-z0-9]+$")


def next_pur_id(bid_id: uuid.UUID, prefix: str) -> str:
    """<PKG>-<NNNN>-PUR, numbered after every <PKG>-<NNNN>[-PUR] Item ID on the bid."""
    if not _PREFIX.match(prefix):
        raise ValueError(f"package prefix {prefix!r} must be letters and digits only")
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d{{{NUMBER_DIGITS}}})(?:{SUFFIX})?$")
    used = Item.objects.filter(bid_id=bid_id, item_id__startswith=f"{prefix}-")
    numbers = [int(m.group(1)) for i in used.values_list("item_id", flat=True)
               if (m := pattern.match(i))]  # fmt: skip
    nxt = max(numbers, default=0) + 1
    if nxt >= 10**NUMBER_DIGITS:
        raise ValueError(f"no {prefix}-<NNNN>{SUFFIX} number left on this bid (Unknown, 6.2)")
    return f"{prefix}-{nxt:0{NUMBER_DIGITS}d}{SUFFIX}"


def add_item(
    bid_id: uuid.UUID,
    *,
    prefix: str,
    description: str,
    source: str,
    by: str,
    quantity: Tracked | None = None,
    base_unit: str = "",
    basis: QuantityBasis = QuantityBasis.USER_ENTERED,
) -> PurchasingItem:
    """Add one new -PUR item and its Purchasing row; returns the row."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    if not PurchasingWorkbook.objects.filter(bid=bid).exists():
        raise PurchasingStartRefused("Purchasing has not been started on this bid")
    if not description.strip() or not source.strip():
        raise ValueError("a new purchasing item needs a description and its source")
    qty = quantity if quantity is not None else Tracked.unknown("not entered")
    if qty.value is not None:
        qty = replace(qty, source_ref=source)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        item = create_item(bid_id=bid.bid_id, item_id=next_pur_id(bid.bid_id, prefix),
                           origin=ItemOrigin.PUR, description=description, current_rev="",
                           created_by=user)  # fmt: skip
        row = PurchasingItem(bid=bid, item_id=item.item_id, description=description,
                             base_unit=base_unit, quantity_basis=basis.value,
                             notes=f"Source: {source}", created_by=user)  # fmt: skip
        setattr(row, "documented_qty", qty)  # noqa: B010 (TrackedField property)
        setattr(row, "basis_amount", Tracked.unknown("no estimate line (new -PUR item)"))  # noqa: B010
        for name in ("allowance_qty", "committed_qty", "override_qty"):
            setattr(row, name, Tracked.unknown("not entered"))
        row.save(force_insert=True)
        return row
