"""Management report A6 Estimate, award and buyout variance (block B53c; design 7.9b A6, 9.3,
5.1, AT-RP9).

"For awarded bids in the period, price as submitted, award value, committed buyout cost and
margin at each stage, by cost code, rolled up across jobs from each job's buyout-versus-
estimate variance (purchasing handoff summary, Section 9)." Each job's variance is B45b
buyout.variance() (9.3: buyout = the Selected quote's Complete delivered cost, estimate = the
item's basis-of-estimate amount). The report has one row per job and one row per cost code;
a cost-code row is the total() of every job's item variances with that code, so the rows
always match each job's own variance (AT-RP9). Unknown stays Unknown (5.1).

Margins: at submission = price as submitted − estimate; at award = award value − estimate;
at buyout = award value − committed buyout. Price as submitted = the awarded version's T10
total as A1 reads it; award value = the 7.12 contract sum (sov.schedule, Base lines).
Restricted bids follow the 7.9b rule (split_visible); practice bids are left out (11.2a).

TODO(design): 7.9b A6 "in the period": read as the bid's due date From–To (as A1); no award
date is held. "Cost code": purchasing items carry none, so an item's code is its T5 line's
cost code (blank or no T5 line, for example a -PUR item: "Unknown"). Price as submitted and
award value are not held by cost code (shown on job rows only). The margin formulas above are
not written in the design. 9.9 change orders are not added to the award value (no revised
package value is defined yet).
"""

from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime

from app.core.models import User
from app.estimating import reportdata, sov
from app.estimating.models import LIVE_BID, Bid, EstimateLine
from app.estimating.reports import (
    Report,
    ReportRefused,
    ReportTable,
    money_text,
    register,
    split_visible,
    total_text,
)
from app.purchasing.buyout import Variance, variance
from app.rules.status import BidStatus
from app.rules.tracked import Total, Tracked, total

NO_CODE = "Unknown"
NOT_HELD = "Not held by cost code"
HEADERS = (
    "Rolled up by",
    "Bid or cost code",
    "Price as submitted",
    "Award value",
    "Estimate",
    "Committed buyout",
    "Buyout variance",
    "Margin at submission",
    "Margin at award",
    "Margin at buyout",
)


def _award_value(bid: Bid) -> Tracked:
    try:
        found = sov.schedule(bid).contract_sum
    except ReportRefused:
        return Tracked.unknown("no award setup")
    if found.component_count == 0:  # never Known zero for an empty contract sum (5.1)
        return Tracked.unknown("no Base lines on the awarded version")
    return found.as_tracked()


def _sum(values: list[Tracked]) -> Total:
    return total(values)


def _price(bid: Bid) -> Tracked:
    try:
        return reportdata._price(sov.awarded_version(bid))
    except ReportRefused:
        return Tracked.unknown("no award setup")


def _job(bid: Bid, items: tuple[Variance, ...]) -> tuple[str, ...]:
    price, award = _price(bid), _award_value(bid)
    estimate, buyout = _sum([v.estimate for v in items]), _sum([v.buyout for v in items])
    est, buy = estimate.as_tracked(), buyout.as_tracked()
    if not items:
        est = buy = Tracked.unknown("no included purchasing items")
    margins = (price - est, award - est, award - buy)
    return (
        "Job", bid.bid_no, money_text(price), money_text(award), total_text(estimate),
        total_text(buyout), total_text(_sum([v.variance for v in items])),
        *(money_text(m) for m in margins),
    )  # fmt: skip


def code_of(bid: Bid) -> dict[str, str]:
    """Item ID → its T5 line's cost code (blank kept out)."""
    lines = EstimateLine.objects.filter(bid=bid).exclude(cost_code="")
    return {ln.item_id: ln.cost_code for ln in lines}


def by_cost_code(bids: list[Bid]) -> dict[str, list[Variance]]:
    """Every included item's variance across the jobs, grouped by cost code."""
    out: dict[str, list[Variance]] = defaultdict(list)
    for bid in bids:
        codes = code_of(bid)
        for row in variance(bid.bid_id).items:
            out[codes.get(row.key, NO_CODE)].append(row)
    return out


def variance_report(user: User, filters: Mapping[str, str], now: datetime) -> ReportTable:
    """A6 (AT-RP9): job rows, then cost-code rows rolled up from each job's variance."""
    start, end = reportdata._day(filters, "from", "From"), reportdata._day(filters, "to", "To")
    bids = Bid.objects.filter(
        status=BidStatus.AWARDED.value,
        mode=LIVE_BID,
        due_utc__date__gte=start,
        due_utc__date__lte=end,
    )
    shown, hidden = split_visible(user, list(bids.order_by("due_utc", "bid_no")))
    rows = [_job(bid, variance(bid.bid_id).items) for bid in shown]
    every: list[Variance] = []
    for code, items in sorted(by_cost_code(shown).items()):
        every += items
        rows.append((
            "Cost code", code, NOT_HELD, NOT_HELD, total_text(_sum([v.estimate for v in items])),
            total_text(_sum([v.buyout for v in items])),
            total_text(_sum([v.variance for v in items])), NOT_HELD, NOT_HELD, NOT_HELD,
        ))  # fmt: skip
    return ReportTable(
        key="A6",
        title="Estimate, award and buyout variance",
        filters_text=f"Due date from {start} to {end}",
        headers=HEADERS,
        rows=tuple(rows),
        totals=(
            ("Awarded bids", str(len(shown))),
            ("Total buyout variance", total_text(_sum([v.variance for v in every]))),
        ),
        restricted=hidden,
        notes=(
            "Margin at submission = price as submitted − estimate; at award = award value − "
            "estimate; at buyout = award value − committed buyout.",
            "A cost code is the item's T5 line cost code; Unknown = none recorded.",
        ),
        bids=tuple(shown),
    )


register(Report("A6", "Estimate, award and buyout variance", variance_report, ("from", "to")))
