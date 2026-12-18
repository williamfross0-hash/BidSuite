"""Design 7.4f scope assignment, trade packages and coverage, and gate G-12 "Scope
coverage" (B54a). Records are written only here, by the bid team, for the latest bid
version; the G-12 check holds step 6 acceptance (acceptance.register_guard) and READY
(evaluation gate, holds=True).

G-12 conditions (7.4f), worked out in a fixed number of set-based queries (AT-X4):
1. every in-scope item (Active, origin TAKEOFF or EST) has a performer other than Unknown;
2. every bid item / CLIN has a priced estimate line or a disclosed exclusion;
3. every item a selected quote marks Excluded or Qualified is assigned elsewhere;
4. no item has self-performed cost and a selected quote unless explained;
5. every unresolved scope item has an owner and a treatment;
6. easy-to-miss answers (8.4a): checked by the takeoff block's probe (register_takeoff_check).

TODO(design): 7.4f condition 2 "a disclosed exclusion" for a bid item: exclusion.bid_item
(extension). Condition 3 "assigned to another performer": scope_assignment has no quote
link; a Subcontract / Supplier / Service quote assignment in the quote's package (or with
either package blank) is still the quote's. Condition 4 "split into separate lines with an
explanation": scope_assignment.split_explanation (extension); a labor, material or
equipment cost that is not Not applicable or Known zero counts as self-performed (Unknown
included). Whether G-12 applies in the 7.3b qualifications-only phase is not stated (since
B61a it does not hold READY there, 7.3a.4). Who may record scope rows is not stated (the bid team).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.db import IntegrityError, models, transaction

from app.core.audit import audit_context
from app.core.models import Item, ItemOrigin, ItemStatus, User
from app.estimating import acceptance, evaluation
from app.estimating.acceptance import TestResult
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    COVERAGE,
    PACKAGE_PERFORMERS,
    RESPONSIBILITY,
    SCOPE_PERFORMERS,
    TREATMENTS,
    Allowance,
    Bid,
    BidformLine,
    EstimateLine,
    Exclusion,
    QuoteLevel,
    QuoteScopeItem,
    ScopeAssignment,
    TradePackage,
    UnresolvedScope,
)
from app.estimating.release import latest_version
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

GATE_ID = "G-12"
HELD_STEP = 6
IN_SCOPE = (ItemOrigin.TAKEOFF, ItemOrigin.EST)
QUOTED = frozenset({"Subcontract", "Supplier", "Service quote"})
NO_COST = frozenset({Marker.NOT_APPLICABLE, Marker.KNOWN_ZERO})
SELF_COST = ("labor_cost", "mat_cost", "equip_cost")

TakeoffCheck = Callable[[Bid], list[str]]
_takeoff_check: TakeoffCheck | None = None


def register_takeoff_check(fn: TakeoffCheck | None) -> None:
    """For the takeoff block (8.4a): G-12 condition 6 ("Out of scope" answers link to an
    exclusion, "Taken off" items have a performer); fn(bid) → reasons. None removes it."""
    global _takeoff_check  # noqa: PLW0603 (one registry, as estimate.register_quantity_lookup)
    _takeoff_check = fn


def _refuse(message: str, field: str = "") -> GridInputError:
    return GridInputError({field: message})


def _one_of(value: str, allowed: tuple[str, ...], field: str) -> None:
    if value not in allowed:
        raise _refuse(f"must be one of: {', '.join(allowed)}", field)


def _save(
    model: type[models.Model], bid: Bid, by: User, keys: dict[str, Any], values: dict[str, Any]
) -> Any:
    """Create or update one row (bid team only), change-logged; database refusals
    (CHECK, composite FK) come back as GridInputError."""
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise _refuse("only the bid team may record scope coverage")
    try:
        with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
            row = model._default_manager.filter(bid=bid, **keys).first()
            if row is None:
                row = model(bid=bid, created_by=by, **keys)
            else:
                row.updated_by = by  # type: ignore[attr-defined]
            for name, value in values.items():
                setattr(row, name, value)
            row.save()
    except IntegrityError as exc:
        raise _refuse(f"refused by the database: {exc}") from exc
    return row


def _version(bid: Bid) -> Any:
    version = latest_version(bid)
    if version is None:
        raise _refuse("the bid has no version")
    return version


def add_package(
    bid: Bid, package_id: str, title: str, *, by: User, performer: str = "Unknown", **texts: str
) -> TradePackage:
    """A trade package of the latest version (7.4f trade_package; texts are its text
    columns: scope_description, inclusions_to_confirm, ..., make_or_buy_basis)."""
    _one_of(performer, (*PACKAGE_PERFORMERS, "Unknown"), "performer")
    version = _version(bid)
    values = {"title": title, "performer": performer, **texts}
    row: TradePackage = _save(
        TradePackage, bid, by, {"version": version, "package_id": package_id}, values
    )
    return row


def assign(
    bid: Bid,
    item_id: str,
    performer: str,
    *,
    by: User,
    package_id: str | None = None,
    exclusion_id: str | None = None,
    allowance_id: str | None = None,
    basis: str = "",
    split_explanation: str = "",
    **responsibility: str,
) -> ScopeAssignment:
    """The item's one performer on the latest version (furnish, install, test, warrant:
    Company | Sub | Owner | Other | Unknown)."""
    _one_of(performer, SCOPE_PERFORMERS, "performer")
    for name, value in responsibility.items():
        _one_of(name, ("furnish", "install", "test", "warrant"), name)
        _one_of(value, RESPONSIBILITY, name)
    line = EstimateLine.objects.filter(bid=bid, item_id=item_id).first()
    if performer == "Service quote" and line is not None:
        if any(_marker(line, n) is not Marker.NOT_APPLICABLE for n in SELF_COST):
            raise _refuse(
                "the T5 line carries self-performed labor, material or equipment cost "
                "(Not applicable on a Service quote item, 7.4f F-10)",
                "performer",
            )
    version = _version(bid)
    values = {
        "package_id": package_id,
        "performer": performer,
        "exclusion_id": exclusion_id,
        "allowance_id": allowance_id,
        "basis": basis,
        "split_explanation": split_explanation.strip(),
        **responsibility,
    }
    row: ScopeAssignment = _save(
        ScopeAssignment, bid, by, {"version": version, "item_id": item_id}, values
    )
    return row


def add_exclusion(
    bid: Bid,
    exclusion_id: str,
    description: str,
    reason: str,
    owner: str,
    *,
    by: User,
    item_id: str | None = None,
    bid_item: str = "",
    disclosed: bool = True,
) -> Exclusion:
    values = {
        "version": latest_version(bid),
        "item_id": item_id,
        "bid_item": bid_item,
        "description": description,
        "reason": reason,
        "owner": owner,
        "disclosed_in_package": disclosed,
    }
    row: Exclusion = _save(Exclusion, bid, by, {"exclusion_id": exclusion_id}, values)
    return row


def add_allowance(
    bid: Bid,
    allowance_id: str,
    description: str,
    basis: str,
    owner: str,
    amount: Tracked,
    *,
    by: User,
    item_id: str | None = None,
    in_gmp: bool | None = None,
) -> Allowance:
    """in_gmp: None is Unknown (7.4 allowance in_gmp boolean, nullable; B92b)."""
    values = {
        "version": latest_version(bid),
        "item_id": item_id,
        "description": description,
        "basis": basis,
        "owner": owner,
        "amount": amount,
        "in_gmp": in_gmp,
    }
    row: Allowance = _save(Allowance, bid, by, {"allowance_id": allowance_id}, values)
    return row


def add_unresolved(
    bid: Bid,
    scope_id: str,
    description: str,
    *,
    by: User,
    treatment: str = "Unknown",
    owner: str = "",
    allowance_id: str | None = None,
    exclusion_id: str | None = None,
    risk_id: str | None = None,
) -> UnresolvedScope:
    _one_of(treatment, TREATMENTS, "treatment")
    values = {
        "description": description,
        "treatment": treatment,
        "owner": owner.strip(),
        "allowance_id": allowance_id,
        "exclusion_id": exclusion_id,
        "risk_id": risk_id,
    }
    row: UnresolvedScope = _save(UnresolvedScope, bid, by, {"scope_id": scope_id}, values)
    return row


def mark_quote_scope(
    bid: Bid, level_id: str, item_id: str, coverage: str, *, by: User, note: str = ""
) -> QuoteScopeItem:
    """A quote's coverage of one Item ID (7.4f quote_scope_item, F-3)."""
    _one_of(coverage, COVERAGE, "coverage")
    keys = {"level_id": level_id, "item_id": item_id}
    row: QuoteScopeItem = _save(QuoteScopeItem, bid, by, keys, {"coverage": coverage, "note": note})
    return row


def _marker(row: object, name: str) -> Marker:
    value: Tracked = getattr(row, name)
    return value.marker


def _priced(row: EstimateLine) -> bool:
    value: Tracked = getattr(row, "direct_cost")  # noqa: B009
    return value.value is not None


def _reassigned(a: ScopeAssignment | None, package: str, disclosed: set[str]) -> bool:
    """7.4f condition 3: the item now has another performer, an allowance or a disclosed
    exclusion (see the module TODO for "another performer")."""
    if a is None or a.performer == "Unknown":
        return False
    if a.performer == "Excluded":
        return a.exclusion_id in disclosed
    if a.performer in QUOTED:
        return bool(package and a.package_id and a.package_id != package)
    return True


def problems(bid: Bid) -> list[str]:
    """Every G-12 failure (7.4f conditions 1-6), in condition order."""
    version = latest_version(bid)
    items = sorted(
        Item.objects.filter(
            bid_id=bid.pk, status=ItemStatus.ACTIVE, origin__in=IN_SCOPE
        ).values_list("item_id", flat=True)
    )
    assigned = (
        {a.item_id: a for a in ScopeAssignment.objects.filter(bid_id=bid.pk, version=version)}
        if version is not None
        else {}
    )
    out = [
        f"Item {i} has no scope assignment with a performer other than Unknown"
        for i in items
        if i not in assigned or assigned[i].performer == "Unknown"
    ]

    lines = list(EstimateLine.objects.filter(bid_id=bid.pk))
    form_items = set(
        BidformLine.objects.filter(bid_id=bid.pk, version=version)
        .exclude(bid_item="")
        .values_list("bid_item", flat=True)
    )
    excl = list(Exclusion.objects.filter(bid_id=bid.pk, disclosed_in_package=True))
    disclosed = {e.exclusion_id for e in excl}
    priced = {line.bid_item for line in lines if _priced(line)}
    for bid_item in sorted((form_items | {line.bid_item for line in lines}) - {""}):
        if bid_item not in priced and bid_item not in {e.bid_item for e in excl}:
            out.append(f"Bid item {bid_item} has no priced estimate line or disclosed exclusion")

    selected = {q.level_id: q for q in QuoteLevel.objects.filter(bid_id=bid.pk, selected=True)}
    coverage = list(QuoteScopeItem.objects.filter(bid_id=bid.pk, level_id__in=list(selected)))
    for c in sorted(coverage, key=lambda c: (c.item_id, c.level_id)):
        package = selected[c.level_id].work_package
        a = assigned.get(c.item_id)
        if c.coverage != "Included" and not _reassigned(a, package, disclosed):
            out.append(
                f"Item {c.item_id} is {c.coverage} by selected quote {c.level_id} "
                "and not assigned to another performer, an allowance or a disclosed exclusion"
            )

    quoted = {q.item_id for q in selected.values() if q.item_id} | {
        c.item_id for c in coverage if c.coverage == "Included"
    }
    for line in sorted(lines, key=lambda line: line.item_id):
        self_cost = any(_marker(line, n) not in NO_COST for n in SELF_COST)
        a = assigned.get(line.item_id)
        if line.item_id in quoted and self_cost and not (a and a.split_explanation):
            out.append(
                f"Item {line.item_id} has self-performed cost and a selected quote "
                "(split the lines and record an explanation)"
            )

    for u in UnresolvedScope.objects.filter(bid_id=bid.pk).order_by("scope_id"):
        if not u.owner or u.treatment == "Unknown":
            out.append(f"Unresolved scope {u.scope_id} needs an owner and a treatment")

    if _takeoff_check is not None:
        out.extend(_takeoff_check(bid))
    return out


def gate(bid: Bid) -> TestResult:
    """Gate G-12 "Scope coverage" (4D.5, 7.4f). 7.3a.3/7.3a.4 (B61a): on a qualifications-
    only version step 4 is optional and draft pricing does not block READY, so G-12 does
    not hold it (TODO(design): 7.4f does not say so itself)."""
    if evaluation.qualifications_only(bid):
        return TestResult.passed()
    reasons = problems(bid)
    return TestResult.failed(reasons) if reasons else TestResult.passed()


def has_scope_map(bid: Bid) -> bool:
    """7.3b output "scope_map" (B95): step 4 has produced a scope map, read as at least one
    7.4f scope assignment with a performer other than Unknown on the latest version.
    TODO(design): 7.3b does not say how much of the scope map must exist before step 5 starts;
    G-12 checks it is complete before step 6 is accepted."""
    version = latest_version(bid)
    return (
        version is not None
        and ScopeAssignment.objects.filter(bid_id=bid.pk, version=version)
        .exclude(performer="Unknown")
        .exists()
    )


def has_preliminary_scope_map(bid: Bid) -> bool:
    """7.3b output "preliminary_scope_map" (B95): the scope written at step 2 from the
    specification sections and the bid form, read as at least one 7.4f trade package with a
    scope description on the latest version. TODO(design): 7.3b names no record for the
    preliminary scope map; a package with a title only is not one (AT-E12)."""
    version = latest_version(bid)
    return (
        version is not None
        and TradePackage.objects.filter(bid_id=bid.pk, version=version)
        .exclude(scope_description="")
        .exists()
    )


def load() -> None:
    from app.estimating import steps  # noqa: PLC0415 (steps imports the gate registry)

    evaluation.register(evaluation.Kind.GATE, GATE_ID, gate, name="Scope coverage", holds=True)
    acceptance.register_guard(HELD_STEP, GATE_ID, problems)
    steps.register_output("scope_map", has_scope_map)  # step 5 start (7.3b, AT-E5)
    steps.register_output("preliminary_scope_map", has_preliminary_scope_map)
