"""7.4e historical_cost: archiving a bid, and management report A7 Cost history (block B53c;
design 7.4e "Closeout", 7.9b A7, 5.1, AT-RP9).

archive_bid() is the 7.4e closeout rule "archiving a bid copies its accepted estimate lines
into historical_cost (source_kind = 'BidEstimate')": one record per T5 line of the bid, unit
cost = direct cost / quantity (5.1: Unknown stays Unknown, division by zero is Unknown, the
line's Not verified marker is kept), dated with the bid's due date. A bid is copied once.

cost_history() (A7) lists "unit costs ... from the company's own historical_cost records ...
by cost code, item, size and source bid, with their dates": BidEstimate and JobActual records
only ("Only the company's own past bids, buyouts and job actuals are used; no purchased cost
data"), so AwardTabulation and LawfulCompetitorPricing records (other firms' prices) are left
out. A record from a CUI or Export-controlled bid counts as one restricted bid unless the
person is on its team (7.9b); a practice bid's records are never used (11.2a).

TODO(design): 7.4e names no archive action, status or person: built as archive_bid(), allowed
for the bid team once the bid has a result (AWARDED, NOT AWARDED or WITHDRAWN). "Accepted
estimate lines": T5 lines carry no acceptance mark and have no version, so every T5 line of
the bid is copied. as_of = the bid's due date (UTC). business_unit = the line's unit, else the
bid's; location = the bid's.
TODO(design): 7.9b A7 "production rates", "size" and "recorded adjustments": historical_cost
(7.4e) has no column for any of them, so A7 shows none (stated on the report). 7.4e
source_kind has no buyout kind: buyouts are not copied. No job-actual import is built (7.4e
"imported later").
"""

from collections.abc import Mapping
from datetime import datetime

from django.db import transaction

from app.core.models import User
from app.estimating.models import (
    LIVE_BID,
    Bid,
    EstimateLine,
    HistoricalCost,
    HistoricalCostKind,
)
from app.estimating.reconcile import tracked
from app.estimating.reports import (
    Report,
    ReportTable,
    money_text,
    on_team,
    register,
    split_visible,
)
from app.rules.status import BidStatus
from app.rules.tracked import NotApplicableFactor, Tracked

OWN = (HistoricalCostKind.BID_ESTIMATE.value, HistoricalCostKind.JOB_ACTUAL.value)
RESULTS = (BidStatus.AWARDED.value, BidStatus.NOT_AWARDED.value, BidStatus.WITHDRAWN.value)
NO_CODE = "Unknown"
HEADERS = (
    "Cost code",
    "Item",
    "Unit",
    "Unit cost",
    "Source",
    "Source bid",
    "Date",
    "Business unit",
    "Location",
)
NOT_HELD = (
    "Production rates, size and recorded adjustments: historical_cost (7.4e) holds none of "
    "them, so none are shown.",
    "Only the company's own records are used (BidEstimate and JobActual); award tabulations "
    "and competitor pricing are left out.",
)


class ArchiveRefused(Exception):
    """The bid cannot be archived into cost history (who, result, practice bid, or done)."""


def unit_cost(line: EstimateLine) -> Tracked:
    """Direct cost / quantity (5.1); Unknown or Not applicable stays Unknown, never zero."""
    try:
        cost = tracked(line, "direct_cost") / tracked(line, "qty")
    except NotApplicableFactor:
        return Tracked.unknown("direct cost or quantity is Not applicable")
    if cost.value is None:
        return cost
    source = f"{line.bid.bid_no} T5 {line.item_id}: direct cost / quantity"
    return Tracked(cost.value, cost.marker, source_ref=source).rounded()


@transaction.atomic
def archive_bid(bid: Bid, *, by: User) -> list[HistoricalCost]:
    """7.4e closeout: copy the bid's T5 lines into historical_cost as BidEstimate."""
    if not on_team(by, bid):
        raise ArchiveRefused("Only the bid team may archive the bid.")
    if bid.mode != LIVE_BID or bid.is_practice:
        raise ArchiveRefused("Practice bids are left out of cost history (11.2a).")
    if bid.status not in RESULTS:
        raise ArchiveRefused("Record the bid's result before archiving it (7.4e closeout).")
    kind = HistoricalCostKind.BID_ESTIMATE.value
    if HistoricalCost.objects.filter(source_bid=bid, source_kind=kind).exists():
        raise ArchiveRefused("This bid's estimate is already in cost history.")
    out = []
    for line in EstimateLine.objects.filter(bid=bid).select_related("bid").order_by("item_id"):
        row = HistoricalCost(
            source_bid=bid,
            source_kind=kind,
            business_unit=line.business_unit_id or bid.business_unit_id or "",
            cost_code=line.cost_code,
            description=line.description,
            unit=line.unit,
            location=bid.location,
            as_of=bid.due_utc.date(),
            created_by=by,
        )
        setattr(row, "unit_cost", unit_cost(line))  # noqa: B010
        row.save()
        out.append(row)
    return out


def _source(row: HistoricalCost) -> str:
    cost = tracked(row, "unit_cost")
    return f"{row.source_kind} ({cost.source_ref})" if cost.source_ref else row.source_kind


def cost_history(user: User, filters: Mapping[str, str], now: datetime) -> ReportTable:
    """A7 Cost history (AT-RP9): the company's own records, each with its source and date."""
    code = filters.get("cost_code", "").strip()
    rows = HistoricalCost.objects.filter(source_kind__in=OWN).select_related("source_bid")
    if code:
        rows = rows.filter(cost_code=code)
    records = [
        r for r in rows.order_by("cost_code", "description", "as_of")
        if r.source_bid is None or (r.source_bid.mode == LIVE_BID and not r.source_bid.is_practice)
    ]  # fmt: skip
    bids = list({r.source_bid_id: r.source_bid for r in records if r.source_bid}.values())
    shown, hidden = split_visible(user, [b for b in bids if b is not None])
    seen = {b.pk for b in shown}
    out = []
    for r in records:
        if r.source_bid_id is not None and r.source_bid_id not in seen:
            continue
        out.append((
            r.cost_code or NO_CODE, r.description or "Unknown", r.unit or "Unknown",
            money_text(tracked(r, "unit_cost")), _source(r),
            r.source_bid.bid_no if r.source_bid else "None", r.as_of.isoformat(),
            r.business_unit or "Unknown", r.location or "Unknown",
        ))  # fmt: skip
    return ReportTable(
        key="A7",
        title="Cost history",
        filters_text=f"Cost code: {code or 'all'}",
        headers=HEADERS,
        rows=tuple(out),
        totals=(("Records", str(len(out))),),
        restricted=hidden,
        notes=NOT_HELD,
        bids=tuple(shown),
    )


register(Report("A7", "Cost history", cost_history, ("cost_code",)))
