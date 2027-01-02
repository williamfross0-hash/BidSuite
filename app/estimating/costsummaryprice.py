"""One price (design 7.15.3; block CS2d): a bid that uses its Cost Summary for its price.

- switch() turns it on or off; compare() does the same and takes it back, to show the price
  before and after. Nothing switches by itself, and a submitted or closed bid is not touched.
- While it is on, the labor cost is shared back to the estimate lines by their hours
  (share_labor, run by repricing.refresh after every save), so cost reports, the bid form and
  purchasing go on reading the lines. parts() takes the place of the T6 rows in
  markups.price_summary(), which every other reader of the price uses.
- changed() reopens a price approval already given; wage_problems() checks the class rates
  against the governing wage decision (7.4d), for gate G-5.

The Cost Summary rounds each line to the cent and the estimate keeps four places: the part of a
cent between them goes with the indirects, so the price is the one on the page.

TODO(design): 7.15.3 names no rule for a class that the wage decision does not list (often the
apprentice). As on an estimate line (7.4d rule 5) it is reported until it is mapped.
TODO(design): the company's starting choice for new bids (the owner's design, "How labor is
priced") has no place in 7.15.1; every bid starts with labor priced on each line.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import Item, User
from app.estimating import costsummarybid as csb
from app.estimating import estimate, markups, repricing, steps, wagedecisions
from app.estimating.capture import latest_version
from app.estimating.grids import GridInputError
from app.estimating.models import (
    ApprovalAction,
    Bid,
    ChangeTrigger,
    CostSummary,
    Markup,
    WageDecision,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

SHARED = "Cost Summary, shared by hours (7.15.3)"
ON = "The bid's price now comes from the Cost Summary"
OFF = "The bid's price no longer comes from the Cost Summary"


def in_use(bid: Bid) -> CostSummary | None:
    return CostSummary.objects.filter(bid=bid, in_use=True).first()


def _closed(bid: Bid) -> bool:
    version = latest_version(bid)
    return version is not None and version.status in repricing.CLOSED


def check_open(bid: Bid) -> None:
    if _closed(bid):
        raise csb.CostSummaryRefused("this bid was submitted or closed; its price is kept")


def _worked_out(summary: CostSummary) -> csb.Result:
    return csb.result(csb.read(summary), csb.costs(summary.bid))


def parts(bid: Bid) -> tuple[list[Tracked], list[Tracked]] | None:
    """What takes the place of the T6 indirects and of the T6 markups; None = the T6 rows."""
    summary = in_use(bid)
    if summary is None:
        return None
    made = _worked_out(summary)
    indirects = [made.price.amount(k) for k in ("small_tools", "sales_tax")]
    indirects += [made.conditions, made.bond]
    marks = [made.price.amount(k) for k in ("overhead", "profit", "sub_markup", "equipment_markup")]
    direct = estimate.direct_cost_total(bid)
    if made.final.complete and direct.complete:
        added = total([direct.as_tracked(), *indirects, *marks])
        cents = made.final.as_tracked() - added.as_tracked()
        if cents.value:
            indirects.append(cents)
    return indirects, marks


def _unchecked(bid: Bid) -> bool:
    """As estimate.line_rate(): nobody has said whether a wage decision applies (BS-058)."""
    if WageDecision.objects.filter(bid=bid).exists():
        decision = wagedecisions.governing(bid)
        return decision is None or not wagedecisions._checked(decision)
    return estimate.none_applies(bid) is None


def share_labor(bid: Bid, by: User) -> None:
    """Write each line's share of the labor cost and its direct cost; only what changed."""
    summary = in_use(bid)
    if summary is None or _closed(bid):
        return
    lines = [
        line for line in estimate.lines(bid)
        if csb.value(line, "labor_hours").marker is not Marker.NOT_APPLICABLE
    ]  # fmt: skip
    if not lines:
        return
    cost, unchecked = _worked_out(summary).labor.cost.as_tracked(), _unchecked(bid)
    shares = repricing.spread(cost, [csb.value(line, "labor_hours") for line in lines])
    for line, share in zip(lines, shares, strict=True):
        labor = replace(share, source_ref=SHARED)
        if unchecked and labor.marker is Marker.NONE:
            labor = replace(labor, marker=Marker.NOT_VERIFIED, reason=estimate.NO_WAGE_DECISION)
        others = [csb.value(line, n) for n in ("mat_cost", "equip_cost", "sub_cost", "odc")]
        new = {"labor_cost": labor, "direct_cost": total([labor, *others]).as_tracked().rounded()}
        if all(repricing._same(csb.value(line, n), t) for n, t in new.items()):
            continue
        for name, amount in new.items():
            setattr(line, name, amount)
        line.updated_by = by
        line.save()


def changed(bid: Bid, by: User, detail: str) -> None:
    """A change to the bid's own price: the lines and the bid form follow, and a price approval
    already given is reopened (7.15.3, 7.3)."""
    repricing.refresh(bid, by)
    given = (ApprovalAction.PRICE_APPROVAL, ApprovalAction.PRICE_FIRST)
    if any(steps._active(bid, steps.PRICE_STEP, action).exists() for action in given):
        steps.record_change(bid.bid_id, ChangeTrigger.PRICE_CHANGE, by=str(by.pk), detail=detail)


# --- the switch --------------------------------------------------------------------------


@dataclass(frozen=True)
class Comparison:
    on: bool  # what the switch would do
    before: Tracked
    after: Tracked
    rows: int  # T6 rows that stop (or start) counting

    @property
    def shown(self) -> str:
        return f"{self.before.value}>{self.after.value}"


def _price(bid: Bid) -> Tracked:
    return markups.price_summary(bid).price.to_cents()


def _turn(bid: Bid, user: User, on: bool) -> None:
    summary = csb.locked(bid, None)
    if summary.in_use == on:
        raise csb.CostSummaryRefused("it is switched already; open the page again", 409)
    if on and not _worked_out(summary).final.complete:
        raise csb.CostSummaryRefused("fill in what is missing first: this page has no full price")
    summary.in_use = on
    summary.revision, summary.updated_by = summary.revision + 1, user
    summary.save()
    if not on:  # each line goes back to its own rate
        items = {i.item_id: i for i in Item.objects.filter(bid=bid)}
        for line in estimate.lines(bid):
            inputs = estimate.inputs_of(line)
            try:
                estimate._store(bid, items[line.item_id], inputs, user, last=False)
            except GridInputError as e:
                why = "; ".join(e.errors.values())
                raise csb.CostSummaryRefused(f"estimate line {line.item_id}: {why}") from e
    changed(bid, user, ON if on else OFF)


def compare(bid: Bid, user: User, on: bool) -> Comparison:
    """The price before and after, by switching and taking it back."""
    csb.check_may(bid, user)
    check_open(bid)
    with transaction.atomic(), audit_context(person=str(user.pk), source="user"):
        before = _price(bid)
        _turn(bid, user, on)
        after = _price(bid)
        transaction.set_rollback(True)
    return Comparison(on, before, after, Markup.objects.filter(bid=bid).count())


@transaction.atomic
def switch(bid: Bid, user: User, on: bool, shown: str) -> None:
    """Refused when the prices are no longer the ones the person was shown."""
    csb.check_may(bid, user)
    check_open(bid)
    if compare(bid, user, on).shown != shown:
        raise csb.CostSummaryRefused("a price changed since you looked; compare them again", 409)
    with audit_context(person=str(user.pk), source="user", reason=ON if on else OFF):
        _turn(bid, user, on)


# --- what other pages say -----------------------------------------------------------------


def wage_problems(bid: Bid) -> list[str]:
    """7.4d on the Cost Summary's class rates; the regular rate is the full cost of an hour, so
    it may not be below the decision's base rate and fringe together."""
    summary, decision = in_use(bid), wagedecisions.governing(bid)
    if summary is None or decision is None:
        return []
    draft, name = csb.read(summary), wagedecisions.label(decision)
    out = []
    for labor_class in csb.classes(draft, csb.costs(bid)):
        found = wagedecisions.line_wage(bid, labor_class, name)
        least = total(found).as_tracked() if found else Tracked.unknown("no rate")
        if least.value is None:
            out.append(f"Cost Summary: classification {labor_class} not in {name} (G-5)")
            continue
        for year in draft.years:
            rates = year.rates.get(labor_class)
            if year.share.value == 0 or rates is None:
                continue
            if rates.regular.value is not None and rates.regular.value < least.value:
                out.append(
                    f"Cost Summary: {labor_class} in {year.year} is {rates.regular.value:,.2f} an "
                    f"hour, below the {least.value:,.2f} (base and fringe) of {name} (G-5)"
                )
    return out


def estimate_notice(bid: Bid) -> list[str]:
    text = "Labor Cost here is this bid's Cost Summary labor, shared by hours, not hours x rate."
    return [text] if in_use(bid) else []


def markup_notice(bid: Bid) -> list[str]:
    text = "This bid's price comes from its Cost Summary: the rows here are not in the price."
    return [text] if in_use(bid) else []


def load() -> None:
    """Called by apps.py."""
    markups.register_price_parts(parts)
    repricing.register_before(share_labor)
