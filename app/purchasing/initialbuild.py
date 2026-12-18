"""Initial Build: start Purchasing and carry takeoff and estimate by Item ID (9.1; B42a).

start_purchasing(bid_id, by=) opens the bid's Purchasing workbook in Initial Build, runs
map_items() and carries the open takeoff RFIs into Exceptions (exceptions.carry, B42b).
map_items() adds one purchasing_item per active item that has a current takeoff line
or an estimate line, under the same Item ID (9.1 "map Item IDs"; 6.2). A
mapped row is never renumbered or changed by a later run (Purchasing §13: user edits are
kept); only items not yet mapped are added. Every award starts Purchasing, whatever its bid
type (9.1, AT-A2); the bid type at start is recorded on the workbook.

Carried from the takeoff line (8.2 T4): description, revision, parent, package (as the
trade), sheet/detail, location, Quantity with Waste (S) in the line's unit as the documented
quantity, the method as the quantity basis, confidence. Carried from the estimate line
(7.4 T5): Total Direct Cost as the basis-of-estimate amount, bid item, work package, and
the estimate quantity when there is no takeoff line. Missing values stay Unknown.

G-14 (B49a): start_purchasing and map_items are refused until the award setup (7.12) is
accepted (app.estimating.award.state). The one exception (4D.5 G-14, "an approved at-risk
package (9.1)", B75b) is atrisk._provision, which opens the workbook and maps only the
request's items through _map(only=).
TODO(design): 9.1 / 4A name no role that may start Purchasing; built: the bid's creator
or a bid team member (as every bid page, 4A).
TODO(design): 9.2a "Takeoff waste and rounding used as delivered and never applied twice":
built: S (quantity with waste) in the line's base unit; V (rounded purchase units) is not
carried, since pack rounding happens at quote level (§6, §14).
TODO(design): 9.2a gives no quantity basis for an estimate-only (-EST) item; built: None
(Unknown).
B92a: service-quote (SVC-) lines are mapped too (7.11 "flow into Purchasing"): the part as
the description, the line quantity, and the line total as the basis-of-estimate amount; and
the awarded scope assignments set responsibility and package (packages.carry_scope, AT-SC7).
TODO(design): 7.11 gives no unit or quantity basis for an SVC- line: both stay blank.
Superseded items and superseded takeoff lines are not mapped (6.2, 8.7).
"""

import uuid
from dataclasses import replace

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import Item, ItemStatus, User
from app.estimating.award import state as award_state
from app.estimating.contracts import BidType
from app.estimating.models import Bid, EstimateLine
from app.estimating.reports import on_team
from app.purchasing.contracts import (
    InitialBuildResult,
    MappedItem,
    PurchasingMode,
    PurchasingStartRefused,
    QuantityBasis,
)
from app.purchasing.models import PurchasingItem, PurchasingWorkbook
from app.rules.status import BidStatus
from app.rules.tracked import Tracked
from app.servicequote.models import ServiceLine
from app.takeoff.detail import quantity_with_waste
from app.takeoff.models import DetailLine, SupersededLine

SOURCE = "Initial Build"
# 8.2 T4 Method → 9.2a quantity basis (the same words, Purchasing §3 spelling).
BASIS = {
    "Counted": QuantityBasis.COUNTED,
    "Written Dimension": QuantityBasis.WRITTEN_DIMENSION,
    "Scaled": QuantityBasis.SCALED,
    "Schedule": QuantityBasis.SCHEDULE,
    "Calculated": QuantityBasis.CALCULATED,
}
_UNKNOWN = "Not carried by Initial Build"


def _person(bid: Bid, by: str) -> User:
    user = User.objects.filter(pk=int(by)).first() if by.isdecimal() else None
    if user is None or not on_team(user, bid):
        raise PurchasingStartRefused("only the bid's creator or team may start Purchasing")
    return user


def _bid(bid_id: uuid.UUID) -> Bid:
    bid = Bid.objects.filter(pk=bid_id).first()
    if bid is None:
        raise PurchasingStartRefused(f"no bid {bid_id}")
    return bid


def start_purchasing(bid_id: uuid.UUID, *, by: str) -> InitialBuildResult:
    """Open the Purchasing workbook (Initial Build) and map items (contracts.StartPurchasing)."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    if bid.status != BidStatus.AWARDED.value:
        raise PurchasingStartRefused(
            f"Purchasing starts once the bid is awarded (9.1); this bid is {bid.status}"
        )
    setup = award_state(bid)  # 4D.5 G-14: Initial Build waits for the accepted award setup
    if not setup.accepted:
        raise PurchasingStartRefused(
            "G-14 Award setup: Initial Build starts once the award setup (7.12) is accepted; "
            + "; ".join(setup.reasons)
        )
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        PurchasingWorkbook.objects.get_or_create(
            bid=bid, defaults={"bid_type": bid.bid_type, "created_by": user}
        )
        result = _map(bid, user)
        from app.purchasing.exceptions import carry  # noqa: PLC0415 (exceptions imports this module)

        carry(bid, user)  # 9.1: open takeoff RFIs into Exceptions, original IDs (B42b)
        return result


def map_items(bid_id: uuid.UUID, *, by: str) -> InitialBuildResult:
    """Add the items not yet mapped (contracts.MapItems); Purchasing must be started."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    if not PurchasingWorkbook.objects.filter(bid=bid).exists():
        raise PurchasingStartRefused("Purchasing has not been started on this bid")
    setup = award_state(bid)  # 4D.5 G-14 holds for the rest of the items too (9.1, B75b)
    if not setup.accepted:
        raise PurchasingStartRefused(
            "G-14 Award setup: only an approved at-risk package may map items before the award "
            "setup (7.12) is accepted; " + "; ".join(setup.reasons)
        )
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return _map(bid, user)


def _get(row: object, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _sourced(value: Tracked, ref: str) -> Tracked:
    return value if value.value is None else replace(value, source_ref=ref)


def _row(item: Item, line: DetailLine | None, est: EstimateLine | None) -> PurchasingItem:
    row = PurchasingItem(bid_id=item.bid_id, item_id=item.item_id)
    row.parent_item_id = item.parent_item_id
    row.work_package = (est.work_package if est else "") or item.work_package or ""
    row.description = item.description
    qty = Tracked.unknown(_UNKNOWN)
    if est is not None:
        row.description = est.description or row.description
        row.bid_item = est.bid_item
        row.takeoff_rev = est.takeoff_rev
        qty = _sourced(_get(est, "qty"), f"Estimate T5 Item ID {item.item_id}")
        row.base_unit = est.unit
        row.confidence = est.confidence
    if line is not None:
        row.description = line.description
        row.takeoff_rev = line.revision
        row.trade = line.package
        row.sheet_detail = " / ".join(p for p in (line.sheet_ref, line.detail) if p)
        row.location = line.location
        qty = _sourced(quantity_with_waste(line), f"Takeoff Detail S, Item ID {item.item_id}")
        row.base_unit = line.unit
        row.quantity_basis = BASIS[line.method].value
        row.confidence = line.confidence
    amount = _get(est, "direct_cost") if est is not None else Tracked.unknown("no estimate line")
    setattr(row, "documented_qty", qty)  # noqa: B010 (TrackedField property)
    ref = f"Estimate T5 Total Direct Cost, Item ID {item.item_id}"
    setattr(row, "basis_amount", _sourced(amount, ref))  # noqa: B010
    for name in ("allowance_qty", "committed_qty", "override_qty"):
        setattr(row, name, Tracked.unknown("not entered"))
    return row


def _service(row: PurchasingItem, line: ServiceLine) -> None:
    """7.11: an SVC- service-quote line flows into Purchasing (consumables, outside lab
    services): its part as the description, its quantity, and its line total as the basis."""
    ref = f"Service quote T5-S, Item ID {line.item_id}"
    part = " ".join(p for p in (line.part, line.part_number) if p)
    row.description = part or row.description
    setattr(row, "documented_qty", _sourced(_get(line, "quantity"), ref))  # noqa: B010
    total_ref = f"Service quote T5-S line total, Item ID {line.item_id}"
    setattr(row, "basis_amount", _sourced(_get(line, "line_total"), total_ref))  # noqa: B010


def _mapped(row: PurchasingItem, line: bool, est: bool) -> MappedItem:
    basis = QuantityBasis(row.quantity_basis) if row.quantity_basis else None
    return MappedItem(
        item_id=row.item_id,
        description=row.description,
        quantity=_get(row, "documented_qty"),
        base_unit=row.base_unit,
        basis=basis,
        basis_amount=_get(row, "basis_amount"),
        from_takeoff=line,
        from_estimate=est,
    )


def _map(bid: Bid, user: User, only: set[str] | None = None) -> InitialBuildResult:
    superseded = SupersededLine.objects.filter(line__bid=bid).values("line_id")
    lines = {
        ln.item_id: ln
        for ln in DetailLine.objects.filter(bid=bid).exclude(pk__in=superseded).order_by("pk")
    }
    estimates = {e.item_id: e for e in EstimateLine.objects.filter(bid=bid)}
    services = {s.item_id: s for s in ServiceLine.objects.filter(bid=bid)}  # 7.11 SVC- (B92a)
    done = set(PurchasingItem.objects.filter(bid=bid).values_list("item_id", flat=True))
    wanted = set(lines) | set(estimates) | set(services)
    items = Item.objects.filter(
        bid=bid, status=ItemStatus.ACTIVE, item_id__in=wanted if only is None else wanted & only
    ).order_by("item_id")
    added: list[MappedItem] = []
    already: list[str] = []
    new: list[tuple[PurchasingItem, bool, bool]] = []
    for item in items:
        if item.item_id in done:
            already.append(item.item_id)
            continue
        line, est = lines.get(item.item_id), estimates.get(item.item_id)
        row = _row(item, line, est)
        if line is None and est is None:
            _service(row, services[item.item_id])
        row.created_by = user
        new.append((row, line is not None, est is not None))
    from app.purchasing.packages import carry_scope  # noqa: PLC0415 (packages imports this module)

    carry_scope(bid, user, [row for row, _l, _e in new])  # 7.4f F-12, AT-SC7 (B92a)
    for row, from_line, from_est in new:
        row.save(force_insert=True)
        added.append(_mapped(row, from_line, from_est))
    return InitialBuildResult(
        bid_id=bid.bid_id,
        bid_type=BidType(bid.bid_type),
        mode=PurchasingMode(PurchasingWorkbook.objects.get(bid=bid).mode),
        added=tuple(added),
        already_mapped=tuple(already),
    )
