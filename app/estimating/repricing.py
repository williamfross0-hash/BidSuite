"""Pricing that follows the estimate (block B136; bsbugs BS-009, BS-017, BS-034; 7.6, 7.7).

- A T6 "% of Cost" row may name where its base comes from (Markup.base_from): the T5 total
  direct cost, or that plus the T6 indirects. BidSuite then works the base amount out. Blank =
  the base amount is typed, as before.
- 7.7 step 2 "Allocate indirects and markup to bid lines by the documented method (stored on
  the bid)": Bid.alloc_method. The one method built spreads both in proportion to each line's
  Estimate Cost Rollup, to the cent; the last cent goes to the line with the largest cost, so
  the lines add up exactly. Blank = typed per line, as before.
- refresh() runs after every T5, T6 and T10 save: the bases, then the T10 rollups,
  allocations and prices of the latest version. A line whose difference changed loses its
  difference approval, as on a save. A submitted, decided or withdrawn version is not touched.

TODO(design): 7.6 and 7.7 name no list of bases or methods. A person chooses each one; none is
applied unasked. "Direct cost plus indirects" is the cost of 7.6 "selling price = cost x
(1 + markup)" and is offered for Overhead and Fee only: on an indirect it would be circular.
"""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

from django.db import transaction

from app.core import markupbonding
from app.core.audit import audit_context
from app.core.models import User
from app.estimating import acceptance, estimate, evaluation, markups, reconcile
from app.estimating.acceptance import TestResult
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    ALLOC_METHODS,
    T6_BASE_SOURCES,
    Bid,
    BidCaptureValue,
    Markup,
    QuoteLevel,
)
from app.rules.contracts import CENT, Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked, total

DIRECT, COST = T6_BASE_SOURCES
BY_COST = ALLOC_METHODS[0]
ALLOCATED = f"{BY_COST} (7.7 step 2)"
CLOSED = {
    BidStatus.SUBMITTED.value,
    BidStatus.AWARDED.value,
    BidStatus.NOT_AWARDED.value,
    BidStatus.WITHDRAWN.value,
}


def base_amount(row: Markup) -> Tracked | None:
    """The base of a % of Cost row that names its source; None = the typed base stands."""
    if row.basis != "% of Cost" or not row.base_from:
        return None
    if row.base_from == COST and row.category not in markups.MARKUP_CATEGORIES:
        raise GridInputError(
            {"base_from": "an indirect cannot be a percentage of the indirects: choose "
             f"{DIRECT}"}
        )  # fmt: skip
    if not estimate.lines(row.bid):
        return Tracked.unknown("the estimate (T5) has no line yet")
    parts = [estimate.direct_cost_total(row.bid).as_tracked()]
    if row.base_from == COST:
        others = [r for r in markups.rows(row.bid) if r.category not in markups.MARKUP_CATEGORIES]
        parts += [reconcile.tracked(r, "amount") for r in others]
    base = total(parts).as_tracked()
    if base.value is None:
        return Tracked.unknown(f"{row.base_from}: {base.reason or 'Unknown'}")
    return Tracked(base.value, base.marker, f"{row.base_from} (7.6)", reason=base.reason).rounded()


def _same(a: Tracked, b: Tracked) -> bool:
    return (a.value, a.marker) == (b.value, b.marker)


def _refresh_bases(bid: Bid, by: User) -> None:
    linked = [r for r in markups.rows(bid) if r.base_from and r.basis == "% of Cost"]
    linked.sort(key=lambda r: r.category in markups.MARKUP_CATEGORIES)  # indirects first
    for row in linked:
        before = [reconcile.tracked(row, n) for n in ("base_amount", "amount")]
        markups.prepare(row)
        after = [reconcile.tracked(row, n) for n in ("base_amount", "amount")]
        if not all(_same(a, b) for a, b in zip(before, after, strict=True)):
            row.updated_by = by
            row.save()


def spread(amount: Tracked, costs: list[Tracked]) -> list[Tracked]:
    """amount shared in proportion to costs, to the cent, adding up to amount exactly."""
    whole = total(costs).as_tracked()
    if amount.marker is Marker.NOT_APPLICABLE:
        return [amount for _ in costs]
    if amount.value is None or whole.value is None:
        what = "the amount to spread" if amount.value is None else "a bid line's estimate cost"
        return [Tracked.unknown(f"{what} is Unknown") for _ in costs]
    if whole.value == 0:
        return [Tracked.unknown("the bid lines have no estimate cost") for _ in costs]
    shares: list[Tracked] = []
    for cost in costs:
        if cost.marker is Marker.NOT_APPLICABLE or cost.value == 0:
            shares.append(Tracked.known_zero("the line has no estimate cost"))
        else:
            share = (amount * cost / whole).rounded(CENT)
            shares.append(Tracked(share.value, share.marker, ALLOCATED))
    known = [(c.value, -i) for i, c in enumerate(costs) if c.value is not None]
    last = -max(known)[1]
    rest = amount - total(s for i, s in enumerate(shares) if i != last).as_tracked()
    shares[last] = Tracked(rest.value, rest.marker, ALLOCATED)
    return [s if s.value != 0 else Tracked.known_zero("its share rounds to 0.00") for s in shares]


def _refresh_bidform(bid: Bid, by: User) -> None:
    rows = reconcile.lines(bid)
    if not rows or rows[0].version.status in CLOSED:
        return
    rollups = reconcile._rollups(bid)
    inputs = [reconcile.inputs_of(r) for r in rows]
    if Bid.objects.values_list("alloc_method", flat=True).get(pk=bid.pk) == BY_COST:
        costs = [reconcile.rollup_cost(i, rollups.get(i.bid_item, [])) for i in inputs]
        summary = markups.price_summary(bid)
        shared = zip(
            spread(summary.indirects.as_tracked(), costs),
            spread(summary.markups.as_tracked(), costs),
            strict=True,
        )
        inputs = [
            reconcile.with_allocation(i, indirects, markup)
            for i, (indirects, markup) in zip(inputs, shared, strict=True)
        ]
    for row, given in zip(rows, inputs, strict=True):
        worked = reconcile.compute(given, rollups.get(given.bid_item, []))
        worked |= {"alloc_indirects": given.alloc_indirects, "alloc_markup": given.alloc_markup}
        changed = {
            n: t.rounded() for n, t in worked.items()
            if not _same(reconcile.tracked(row, n), t.rounded())
        }  # fmt: skip
        if not changed:
            continue
        for name, value in changed.items():
            setattr(row, name, value)
        if "difference" in changed:  # as on a save: the approval was for another difference
            row.difference_category, row.explanation, row.explanation_approval = None, "", None
        row.updated_by = by
        row.save()


# CS2d (7.15.3): fn(bid, by) before the bases: the Cost Summary's labor on the lines.
_before: list[Callable[[Bid, User], None]] = []


def register_before(fn: Callable[[Bid, User], None] | None) -> None:
    _before.clear()
    if fn is not None:
        _before.append(fn)


def refresh(bid: Bid, by: User) -> None:
    """Work the bases and the bid form out again; saves only the rows that changed."""
    for first in _before:
        first(bid, by)
    _refresh_bases(bid, by)
    _refresh_bidform(bid, by)


def _team(bid: Bid, by: User) -> None:
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team may change the pricing of this bid"})


def set_method(bid: Bid, method: str, *, by: User) -> None:
    """Store the bid's allocation method (7.7 step 2) and apply it at once."""
    _team(bid, by)
    if method not in ("", *ALLOC_METHODS):
        raise GridInputError({"alloc_method": "choose one of the listed ways"})
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = Bid.objects.select_for_update().get(pk=bid.pk)
        row.alloc_method, row.updated_by = method, by
        row.save()
        refresh(row, by)


def standard_rates(bid: Bid) -> list[tuple[str, str, Tracked]]:
    """The company markup bases in the bid's snapshot (4D.3) that T6 has no row for yet."""
    snap = (
        BidCaptureValue.objects.filter(bid=bid, field_id="company_markup_bases")
        .order_by("-version__seq")
        .first()
    )
    have = {r.category for r in markups.rows(bid)}
    found = []
    kept_all = snap.value_json if snap else {}
    for category in markupbonding.CATEGORIES:
        kept = kept_all.get(category) or {}
        rate = _snapshot(kept.get("rate") or {})
        if kept.get("basis") and category not in have and rate.marker is not Marker.UNKNOWN:
            found.append((category, str(kept["basis"]), rate))
    return found


def _snapshot(kept: dict[str, Any]) -> Tracked:
    marker = Marker(kept.get("marker", Marker.UNKNOWN.value))
    if marker is Marker.UNKNOWN:
        return Tracked.unknown(str(kept.get("reason") or "not entered in company settings"))
    value, as_of = kept.get("value"), kept.get("as_of")
    return Tracked(
        None if value is None else Decimal(str(value)), marker,
        kept.get("source") or "Company standard markup base",
        date.fromisoformat(as_of) if as_of else None, kept.get("reason"),
    )  # fmt: skip


def add_standard_rows(bid: Bid, *, by: User) -> list[Markup]:
    """BS-017: one T6 row per company standard markup base that T6 does not have yet. A
    % of Cost row gets a base source (see the module notes); the person can change any of it."""
    _team(bid, by)
    added = []
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        used = {r.markup_id for r in markups.rows(bid)}
        for category, basis, rate in standard_rates(bid):
            n = next(i for i in range(1, 1000) if f"M-{i:02d}" not in used)
            row = Markup(
                bid=bid, markup_id=f"M-{n:02d}", category=category, basis=basis,
                source_approval="Company standard markup base", created_by=by,
            )  # fmt: skip
            if basis == "% of Cost":
                row.base_from = COST if category in markups.MARKUP_CATEGORIES else DIRECT
            for name in ("base_amount", "duration"):
                setattr(row, name, Tracked.unknown("not entered"))
            setattr(row, "rate", rate)  # noqa: B010 (TrackedField property)
            markups.prepare(row)
            row.save()
            used.add(row.markup_id)
            added.append(row)
        refresh(bid, by)
    return added


def unpriced_quotes(bid: Bid) -> list[str]:
    """BS-034: the selected quotes whose leveled amount is Unknown, with what is missing."""
    from app.estimating import quotes  # noqa: PLC0415 (quotes registers with markups)

    found = []
    tagged = quotes._tagged(bid.bid_id).values("level_id")
    for q in QuoteLevel.objects.filter(bid=bid, selected=True).exclude(level_id__in=tagged):
        if reconcile.tracked(q, "leveled_amount").marker is not Marker.UNKNOWN:
            continue
        names = {"original_amount": "amount", "freight": "freight", "tax": "sales tax",
                 "bond": "bond"}  # fmt: skip
        missing = [
            word for name, word in names.items()
            if reconcile.tracked(q, name).marker is Marker.UNKNOWN
        ]  # fmt: skip
        what = f"{', '.join(missing)} Unknown" if missing else "an adjustment is Unknown"
        who = f"{q.level_id} {q.bidder or 'no supplier name'} ({q.item_id or 'no Item ID'})"
        found.append(f"{who}: {what}")
    return found


def price_notes(bid: Bid) -> list[str]:
    """The warning above T5, T6, T7 and T10 while a selected quote is not fully priced."""
    open_quotes = unpriced_quotes(bid)
    if not open_quotes:
        return []
    n = len(open_quotes)
    return [
        f"The price is not complete: {n} selected quote{'s have' if n != 1 else ' has'} an "
        f"Unknown part, which this price does not include. {'; '.join(open_quotes)}. Enter the "
        'amount in Quote leveling, or "Not applicable: <reason>".'
    ]


def other_item_quotes(bid: Bid) -> list[str]:
    """BS-033: estimate lines whose subcontract cost names a quote of another Item ID."""
    items = dict(QuoteLevel.objects.filter(bid=bid).values_list("level_id", "item_id"))
    return [
        f"{ln.item_id} uses quote {ln.sub_level_id}, entered for {items[ln.sub_level_id]}. "
        "The subcontracting share counts a quote once, by its own amount: enter this price as "
        "its own quote row."
        for ln in estimate.lines(bid)
        if ln.sub_level_id in items and items[ln.sub_level_id] not in ("", ln.item_id)
    ]


def quote_check(bid: Bid) -> TestResult:
    found = unpriced_quotes(bid)
    return TestResult.failed(found) if found else TestResult.passed()


CHECK = "7.6-QT"


def load() -> None:
    """Called by apps.py: the T6 bases, what follows a save, and the unpriced-quote hold."""
    markups.register_base_source(base_amount)
    estimate.register_after_save(refresh)
    reconcile.register_after_save(refresh)
    acceptance.register_guard(reconcile.STEP, CHECK, unpriced_quotes)
    evaluation.register(
        evaluation.Kind.QA, CHECK, quote_check, name="Selected quotes fully priced (5.1, 7.6)",
        holds=True, owner="Estimator",
    )  # fmt: skip
