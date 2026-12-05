"""Bid-team reports B5 Labor hours and B6 Long-lead and owner-furnished items (block B63d2;
design 7.9b B5 and B6, 7.4b T5 and T7, 7.4d, 7.4e activity, 7.4f scope_assignment, 5.1,
AT-RP12). Read-only; every figure keeps its marker and nothing is filled in.

B5 groups the T5 estimate lines by trade, labor classification and wage decision (hours and
labor cost with total()), then by classification; the grand total is total() over every T5
line's labor hours, so the classification subtotals add up to the estimate. The latest
version's schedule activities are listed with crew, start offset and duration.

B6 lists the latest version's owner-furnished scope assignments and every T7 quote with a
lead time, with the need-by date and the gap.

TODO(design): 7.9b B5 "hours by trade": T5 has no trade column; trade = T5 Work Package
(blank = Unknown).
TODO(design): 7.9b B5 "crew-loading table by week where the bid's schedule gives dates" and
B6 "need-by date from the schedule": 7.4e activity holds start_offset_days and duration_days,
no calendar dates (and 7.4e does not say calendar or working days), so crew loading by week,
every need-by date and every gap are Unknown; the driving activity's offset is shown.
TODO(design): 7.9b B6 "items marked long lead": no bid-time table holds a long-lead mark (the
9.2a long-lead Yes/No is a purchasing field after award), so the mark is Unknown.
"""

from collections.abc import Callable, Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal

from app.core.models import Item, User
from app.estimating import wagedecisions
from app.estimating.grids import tracked_text
from app.estimating.models import (
    Activity,
    Bid,
    EstimateLine,
    QuoteLevel,
    ScopeAssignment,
    WageDecision,
)
from app.estimating.reconcile import latest_version, tracked
from app.estimating.reports import BidReport, ReportTable, register_bid, total_text
from app.rules.tracked import Total, total

UNKNOWN = "Unknown"
PLACES = Decimal("0.0001")  # 5.1 stored values: half-up to 4 places
NO_DATES = "Unknown – the bid's schedule (7.4e activity) holds day offsets, no calendar dates"
LONG_LEAD_UNKNOWN = "Long lead: Unknown (no bid-time long-lead mark)"
LABOR_HEADERS = (
    "Section",
    "Trade (work package)",
    "Classification",
    "Wage decision",
    "Lines or ID",
    "Labor hours",
    "Labor cost",
    "Detail",
)
LEAD_HEADERS = (
    "Item ID",
    "Description",
    "Mark",
    "Quote (T7)",
    "Bidder",
    "Lead time",
    "Need-by date",
    "Gap",
    "Schedule",
)


def _text(value: str | None) -> str:
    return value.strip() if value and value.strip() else UNKNOWN


def hours_text(t: Total) -> str:
    """Hours to 4 places (5.1), marker kept; a total with an Unknown shows the known subtotal
    and the Unknown count (5.1), never 0."""
    if t.component_count == 0:
        return "Unknown – nothing to total"
    if t.complete:
        return tracked_text(t.as_tracked().rounded(PLACES))
    known = f"{t.known_subtotal.quantize(PLACES, ROUND_HALF_UP).normalize():f}"
    text = f"Unknown – {known} known + {t.unknown_count} Unknown"
    if t.not_verified_count:
        text += f" ({t.not_verified_count} Not verified)"
    return text


def _decision_text(found: list[WageDecision], text: str) -> str:
    if not text.strip():
        return UNKNOWN
    d = wagedecisions.resolve(found, text)
    if d is None:
        return f"{text.strip()} (as recorded; names no wage decision of this bid)"
    return f"{wagedecisions.label(d)} ({d.status})"


def _sums(lines: Iterable[EstimateLine]) -> tuple[str, str, str]:
    group = list(lines)
    hours = total(tracked(x, "labor_hours") for x in group)
    cost = total(tracked(x, "labor_cost") for x in group)
    return str(len(group)), hours_text(hours), total_text(cost)


def _grouped(
    lines: list[EstimateLine], key: Callable[[EstimateLine], tuple[str, ...]]
) -> list[tuple[tuple[str, ...], list[EstimateLine]]]:
    groups: dict[tuple[str, ...], list[EstimateLine]] = {}
    for line in lines:
        groups.setdefault(key(line), []).append(line)
    return sorted(groups.items())


def labor_hours(user: User, bid: Bid, filters: Mapping[str, str]) -> ReportTable:
    """B5: hours and labor cost by trade, classification and wage decision; cost by
    classification; the schedule's activities; crew loading by week (AT-RP12)."""
    lines = list(EstimateLine.objects.filter(bid=bid).order_by("item_id"))
    found = wagedecisions.decisions(bid)
    rows: list[tuple[str, ...]] = []

    def by_trade(x: EstimateLine) -> tuple[str, ...]:
        return (_text(x.work_package), _text(x.wage_class), _decision_text(found, x.wage_decision))

    for (trade, cls, wd), group in _grouped(lines, by_trade):
        rows.append(("Hours by trade", trade, cls, wd, *_sums(group), ""))
    for (cls,), group in _grouped(lines, lambda x: (_text(x.wage_class),)):
        rows.append(("By classification", "", cls, "", *_sums(group), ""))
    version = latest_version(bid)
    for a in Activity.objects.filter(bid=bid, version=version).order_by("activity_id"):
        detail = (
            f"crew {tracked_text(tracked(a, 'crew_size'))}; start offset "
            f"{tracked_text(tracked(a, 'start_offset'))} days; duration "
            f"{tracked_text(tracked(a, 'duration'))} days"
        )
        rows.append((f"Schedule activity (version {version.seq})", _text(a.work_package), "",
                     "", a.activity_id, "", "", detail))  # fmt: skip
    rows.append(("Crew loading by week", "", "", "", "", UNKNOWN, "", NO_DATES))
    all_hours = total(tracked(x, "labor_hours") for x in lines)
    totals = (
        ("Labor hours, all T5 lines (estimate)", hours_text(all_hours)),
        ("Labor cost, all T5 lines", total_text(total(tracked(x, "labor_cost") for x in lines))),
    )
    notes = (
        "Trade is the T5 Work Package. Hours and costs are T5 values with their markers; the "
        "classification subtotals add up to the estimate's labor hours.",
        "Crew loading by week is Unknown: the schedule holds day offsets, not dates.",
    )
    return ReportTable("B5", "Labor hours", f"{bid.bid_no} all T5 lines", LABOR_HEADERS,
                       tuple(rows), totals, notes=notes)  # fmt: skip


def _schedule(activity: Activity | None) -> str:
    if activity is None:
        return "No schedule activity is driven by this item"
    offset = tracked_text(tracked(activity, "start_offset"))
    return f"Activity {activity.activity_id} starts at day offset {offset}"


def long_lead(user: User, bid: Bid, filters: Mapping[str, str]) -> ReportTable:
    """B6: owner-furnished items and items with a quoted lead time; need-by date and gap stay
    Unknown where the bid holds no date (AT-RP12)."""
    version = latest_version(bid)
    names = dict(Item.objects.filter(bid=bid).values_list("item_id", "description"))
    driving = {
        a.driving_item_id: a
        for a in Activity.objects.filter(bid=bid, version=version).order_by("-activity_id")
        if a.driving_item_id
    }
    rows: list[tuple[str, ...]] = []
    owner = ScopeAssignment.objects.filter(bid=bid, version=version, performer="Owner-furnished")
    for s in owner.order_by("item_id"):
        mark = f"Owner-furnished; {LONG_LEAD_UNKNOWN}"
        rows.append((s.item_id, _text(names.get(s.item_id)), mark, "", "", UNKNOWN, NO_DATES,
                     UNKNOWN, _schedule(driving.get(s.item_id))))  # fmt: skip
    quoted = [
        q for q in QuoteLevel.objects.filter(bid=bid).order_by("level_id") if q.lead_time.strip()
    ]
    for q in quoted:
        item = q.item_id or ""
        mark = f"Quoted lead time; {LONG_LEAD_UNKNOWN}"
        plan = _schedule(driving.get(item))
        rows.append((_text(item), _text(names.get(item)), mark, q.level_id, _text(q.bidder),
                     q.lead_time.strip(), NO_DATES, UNKNOWN, plan))  # fmt: skip
    totals = (
        ("Owner-furnished items", str(owner.count())),
        ("Quotes with a lead time", str(len(quoted))),
        ("Gaps known", f"None of {len(rows)}: need-by dates are Unknown"),
    )
    notes = (
        "Lead times are shown as quoted on T7. The schedule holds day offsets, not dates, so "
        "need-by dates and gaps are Unknown.",
        "No bid-time record marks an item long lead.",
    )
    title = "Long-lead and owner-furnished items"
    return ReportTable("B6", title, f"{bid.bid_no} version {version.seq}", LEAD_HEADERS,
                       tuple(rows), totals, notes=notes)  # fmt: skip


register_bid(BidReport("B5", "Labor hours", labor_hours, ()))
register_bid(BidReport("B6", "Long-lead and owner-furnished items", long_lead, ()))
