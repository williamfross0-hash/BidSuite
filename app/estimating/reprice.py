"""Estimate lines that do not use the bid's current labor rates (BS-110; design 4D.3 "Bid
labor rates", 7.6).

A T5 line keeps the base rate, fringe and burden % it was saved with, so a rate changed later
(on the bid, by a refresh, or by a wage decision recorded since) does not reach it until it
is saved again. find() lists those lines with the cost now and the cost at the current rate;
reprice() works them all out again from their own inputs, in one step, and is refused when
what would change is no longer what the person was shown.

A line whose labor is Not applicable has no rate to follow. A line on a superseded wage
decision keeps that decision: 7.4d rule 3 flags it and a person names the new one.

TODO(design): 4D.3 does not say what a rate change does to saved lines. Owner's decision,
2026-12-30: show the lines, then one button re-prices them; nothing changes by itself.
"""

from dataclasses import dataclass

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import Item, ItemStatus, User
from app.estimating import estimate
from app.estimating.capture import latest_version
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import Bid, EstimateLine
from app.estimating.repricing import CLOSED
from app.rules.contracts import Marker
from app.rules.tracked import Total, Tracked, total

REASON = "Re-priced to the bid's current labor rates"
RATES = ("base_rate", "fringe", "burden_pct")


class RepriceRefused(ValueError):
    """The lines cannot be re-priced; the message says why."""


@dataclass(frozen=True)
class OldRateLine:
    line: EstimateLine
    rate: estimate.Rate  # the current rate
    new: dict[str, Tracked]  # the formula columns at the current rate; {} when refused
    problem: str = ""  # why this line cannot be worked out again


@dataclass(frozen=True)
class Found:
    lines: list[OldRateLine]
    before: Total  # every line of the bid, as saved
    after: Total  # the same with the lines above re-priced


def value(line: EstimateLine, name: str) -> Tracked:
    found: Tracked = getattr(line, name)
    return found


def _closed(bid: Bid) -> bool:
    """A submitted, decided or withdrawn version is not touched (as repricing.refresh)."""
    version = latest_version(bid)
    return version is not None and version.status in CLOSED


def _stale(bid: Bid) -> tuple[list[EstimateLine], list[tuple[EstimateLine, estimate.Rate]]]:
    """Every line of the bid, and those whose rate is not the current one."""
    from app.estimating import costsummaryprice  # noqa: PLC0415 (it imports repricing)

    rows, rates = estimate.lines(bid), dict[tuple[str, str], estimate.Rate]()
    if _closed(bid) or costsummaryprice.in_use(bid):  # 7.15.3: no line is priced at its rate
        return rows, []
    old = []
    for line in rows:
        if value(line, "labor_cost").marker is Marker.NOT_APPLICABLE:
            continue
        key = (line.wage_class, line.wage_decision)
        if key not in rates:
            rates[key] = estimate.line_rate(bid, *key)
        # Only the numbers: a rate that was only checked since gives the same cost.
        if any(value(line, n).value != getattr(rates[key], n).value for n in RATES):
            old.append((line, rates[key]))
    return rows, old


def count(bid: Bid) -> int:
    """How many lines do not use the bid's current labor rates."""
    return len(_stale(bid)[1])


def find(bid: Bid) -> Found:
    rows, old = _stale(bid)
    active = set(
        Item.objects.filter(
            bid=bid, status=ItemStatus.ACTIVE, item_id__in=[ln.item_id for ln, _ in old]
        ).values_list("item_id", flat=True)
    )
    out = []
    for line, rate in old:
        new: dict[str, Tracked] = {}
        problem = "" if line.item_id in active else "its item is no longer Active"
        if not problem:
            try:
                calc = estimate.compute(value(line, "qty"), estimate.inputs_of(line), rate)
                new = {name: t.rounded() for name, t in calc.items()}  # as they are stored (5.1)
            except GridInputError as e:
                problem = "; ".join(e.errors.values())
        out.append(OldRateLine(line, rate, new, problem))
    changed = {o.line.item_id: o.new["direct_cost"] for o in out if o.new}
    return Found(
        out,
        total(value(ln, "direct_cost") for ln in rows),
        total(changed.get(ln.item_id, value(ln, "direct_cost")) for ln in rows),
    )


def seen(found: Found) -> str:
    """What the person was shown, to compare when the button is pressed."""
    parts = [
        f"{o.line.item_id}={o.new['direct_cost'].value}<{value(o.line, 'direct_cost').value}"
        for o in found.lines
        if o.new
    ]
    return "|".join(parts)


@transaction.atomic
def reprice(bid: Bid, *, by: User, shown: str) -> list[EstimateLine]:
    """Work every listed line out again at the current rates, each from its own inputs."""
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise RepriceRefused("only the bid team may re-price estimate lines")
    Bid.objects.select_for_update().get(pk=bid.pk)
    if _closed(bid):
        raise RepriceRefused("this bid was submitted or closed; its figures are kept")
    found = find(bid)
    ready = [o for o in found.lines if o.new]
    if not ready:
        raise RepriceRefused("every line that can be re-priced uses the current rates already")
    if seen(found) != shown:
        raise RepriceRefused(
            "the lines or the rates changed since this page was opened; look at the new figures"
        )
    items = {i.item_id: i for i in Item.objects.filter(bid=bid)}
    done = []
    with audit_context(person=str(by.pk), source="user", reason=REASON):
        for o in ready:
            inputs = estimate.inputs_of(o.line)
            try:
                done.append(estimate._store(bid, items[o.line.item_id], inputs, by, last=False))
            except GridInputError as e:
                why = "; ".join(e.errors.values())
                raise RepriceRefused(f"{o.line.item_id}: {why}") from e
        estimate.after_save(bid, by)
    return done
