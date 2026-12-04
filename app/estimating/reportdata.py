"""Management reports A1 Bid log and A3 Deadline and workload calendar (block B62c,
design 7.9b). Each builds a reports.ReportTable from data BidSuite holds; nothing is
estimated or filled in (an absent value is Unknown).

TODO(design): 7.9b A1 "in the chosen period": read as the bid's due date (in UTC) from the
From date to the To date, both required.
TODO(design): 7.9b A1 "owner": the bid has no owner column; the bid's creator is shown.
TODO(design): 7.9b A1 "price as submitted (Unknown before release)": Unknown until the latest
version is SUBMITTED, AWARDED or NOT AWARDED; then the total() of that version's T10 extended
amounts (7.7), each rounded to the cent, markers kept. One "Total price as submitted" line is
added (AT-RP3).
TODO(design): 7.9b A1 "result": AWARDED, NOT AWARDED or WITHDRAWN, else "No result yet".
TODO(design): 7.9b A3 "step 10 deadline": no step 10 deadline records exist yet (B62b), so
none are listed. A T3 event with no due date is listed with the date Unknown (not dropped).
A pending approval has no due date: it is listed with the date Unknown under each team member
who may act on it (steps._may_act, as the Approvals inbox, B62a). "Open bids" = HOLD, READY
or SUBMITTED (B62a).
"""

from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.models import User
from app.estimating import evaluation, home, missing
from app.estimating.contracts import BidRole, BidType
from app.estimating.grids import tracked_text
from app.estimating.models import (
    Bid,
    BidformLine,
    BidTeamMember,
    BidVersion,
    CalendarEvent,
    StepApproval,
)
from app.estimating.reconcile import tracked
from app.estimating.reports import (
    Report,
    ReportRefused,
    ReportTable,
    money_text,
    register,
    split_visible,
    total_text,
)
from app.rules.status import BidStatus
from app.rules.tracked import Tracked, total

PRICED = (BidStatus.SUBMITTED.value, BidStatus.AWARDED.value, BidStatus.NOT_AWARDED.value)
RESULTS = (BidStatus.AWARDED.value, BidStatus.NOT_AWARDED.value, BidStatus.WITHDRAWN.value)
WINDOWS = ("30", "60", "90")


def _person(user: User | None) -> str:
    if user is None:
        return "Unknown"
    return user.get_full_name() or user.get_username()


def _day(filters: Mapping[str, str], name: str, label: str) -> date:
    try:
        return date.fromisoformat(filters.get(name, "").strip())
    except ValueError:
        raise ReportRefused(f"{label} must be a date, for example 2027-01-31.") from None


def _latest(bid: Bid) -> BidVersion | None:
    return BidVersion.objects.filter(bid=bid).order_by("-seq").first()


def _decision(bid: Bid) -> str:
    row = StepApproval.objects.filter(bid=bid, step_id=1, action="Accept", cleared_at=None).exclude(
        decision=""
    )
    found = row.order_by("-created_at").first()
    return found.decision if found else "Unknown"


def _price(version: BidVersion | None) -> Tracked:
    if version is None or version.status not in PRICED:
        return Tracked.unknown("not submitted")
    lines = BidformLine.objects.filter(bid_id=version.bid_id, version=version)
    found = total(tracked(ln, "extended").to_cents() for ln in lines)
    if found.component_count == 0:
        return Tracked.unknown("no bid form lines")
    return found.as_tracked()


def bid_log(user: User, filters: Mapping[str, str], now: datetime) -> ReportTable:
    """A1 Bid log (AT-RP6): every bid in the period, status with HOLD reasons, result."""
    start, end = _day(filters, "from", "From"), _day(filters, "to", "To")
    if end < start:
        raise ReportRefused("To must be on or after From.")
    bids = Bid.objects.filter(due_utc__date__gte=start, due_utc__date__lte=end)
    shown, hidden = split_visible(user, list(bids.order_by("due_utc", "bid_no")))
    rows, prices = [], []
    for bid in shown:
        version = _latest(bid)
        ev = evaluation.evaluation_for(bid)
        words, status = home._status(bid, ev)
        holds = "; ".join(h.text for h in ev.hold_reasons) if status == BidStatus.HOLD else ""
        step = missing.current_step(bid)
        price = _price(version)
        prices.append(price)
        stored = version.status if version else bid.status
        rows.append(
            (
                bid.bid_no,
                bid.name,
                BidType(bid.bid_type).label(),
                bid.business_unit_id,
                bid.owner_agency or "Unknown",
                BidRole(bid.role).value,
                home.due_local(bid),
                f"{words} ({status})",
                holds,
                "Every step accepted" if step is None else f"Step {step}",
                _decision(bid),
                money_text(price),
                _person(bid.created_by),
                evaluation.STATUS_WORDS[BidStatus(stored)]
                if stored in RESULTS
                else "No result yet",
            )
        )
    headers = (
        "Bid number",
        "Bid name",
        "Bid type",
        "Business unit",
        "Customer or agency",
        "Our role",
        "Due date",
        "Status",
        "HOLD reasons",
        "Current step",
        "Bid / no-bid decision",
        "Price as submitted",
        "Owner",
        "Result",
    )
    return ReportTable(
        "A1",
        "Bid log",
        f"Due from {start} to {end}",
        headers,
        tuple(rows),
        (("Total price as submitted", total_text(total(prices))),),
        hidden,
        bids=tuple(shown),
    )


def _open_bids() -> list[Bid]:
    return list(Bid.objects.filter(status__in=home.OPEN).order_by("due_utc", "bid_no"))


def workload(user: User, filters: Mapping[str, str], now: datetime) -> ReportTable:
    """A3 Deadline and workload calendar (AT-RP6): T3 events and pending approvals on open
    bids in the next 30, 60 or 90 days, by owner and date, with each person's open count."""
    days = filters.get("window", "")
    if days not in WINDOWS:
        raise ReportRefused("Choose the next 30, 60 or 90 days.")
    shown, hidden = split_visible(user, _open_bids())
    lines: list[tuple[str, str, str, str, str, str]] = []
    for bid in shown:
        today = now.astimezone(ZoneInfo(bid.due_tz)).date()
        last = today + timedelta(days=int(days))
        events = CalendarEvent.objects.filter(bid=bid, completed_date=None)
        for ev in events.select_related("owner").order_by("due_date", "event_id"):
            if ev.due_date is not None and not today <= ev.due_date <= last:
                continue
            when = "Unknown" if ev.due_date is None else ev.due_date.isoformat()
            if ev.due_date is not None and ev.due_time is not None:
                when += f" {ev.due_time:%H:%M} {ev.due_tz}"
            lead = tracked_text(tracked(ev, "lead_days"))
            item = f"{ev.event} ({ev.event_id}) · lead days {lead}"
            lines.append((_person(ev.owner), when, bid.bid_no, "Calendar event (T3)", item, ""))
        members = User.objects.filter(
            pk__in=BidTeamMember.objects.filter(bid=bid).values("user")
        ).order_by("username")
        for member in members:
            for wait in home._waiting(bid, member):
                lines.append(
                    (_person(member), "Unknown", bid.bid_no, "Pending approval", wait.title, "")
                )
    lines.sort(key=lambda r: (r[0], r[1] == "Unknown", r[1], r[2]))
    counts = Counter(r[0] for r in lines)
    rows = tuple((*r[:5], str(counts[r[0]])) for r in lines)
    headers = ("Owner", "Date", "Bid number", "Kind", "Item", "Owner's open items")
    per_person = tuple((f"Open items: {p}", str(n)) for p, n in sorted(counts.items()))
    return ReportTable(
        "A3",
        "Deadline and workload calendar",
        f"Next {days} days",
        headers,
        rows,
        per_person,
        hidden,
        ("Step 10 deadlines: none recorded yet (no step 10 deadline records exist).",),
        tuple(b for b in shown if b.bid_no in {r[2] for r in rows}),
    )


register(Report("A1", "Bid log", bid_log, ("from", "to")))
register(Report("A3", "Deadline and workload calendar", workload, ("window",)))
