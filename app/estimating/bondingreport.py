"""Management report A4 Bonding capacity use (block B70c; design 7.9b A4, 4D.3 bonding, 4D.4 E
bid security, 5.1, AT-RP8).

7.9b A4: "open bid bonds and bid guarantees, bonds required on bids awaiting award, and the
backlog figure, against the single and aggregate bonding capacity in company settings (4D.3).
A Bid Manager enters the backlog figure with an as-of date; with no capacity or backlog
entered, the remaining capacity is Unknown."

- Open bid bonds and guarantees: open live bids (HOLD, READY, SUBMITTED) whose latest
  release terms (4D.4 E) say security is required. The amount is the penal sum; with only a
  penal % it is that % of the price as submitted (Unknown before submission).
- Bonds required on bids awaiting award: SUBMITTED bids with an Applicable T1 row whose
  obligation names a bond and whose due phase is Before Award or Performance. No record holds
  such a bond's amount, so it is Unknown.
- Backlog: the backlog entry in effect (companyrecords.backlog()); none = Unknown.
- Remaining aggregate capacity = aggregate capacity − total(backlog, every bond above). Any
  Unknown gives Unknown (5.1). Each bond is also compared with the single capacity.

TODO(design): 7.9b A4 gives no formula: remaining = aggregate − (backlog + bonds listed) is
assumed. 4D.4 E holds bid security only; whether a bid "requires" a performance or payment
bond on award has no field (read from T1 text, as B70a reads T11) and its amount has no
record. A bid whose security requirement is Unknown is listed but not counted. Restricted
bids (7.9b) are left out, so with any restricted open bid the remaining capacity is Unknown.
"""

from collections.abc import Mapping
from datetime import datetime

from app.core.markupbonding import bonding_in_effect
from app.core.models import User
from app.estimating import home, releaseterms, reportdata
from app.estimating.companyrecords import backlog
from app.estimating.models import LIVE_BID, Bid, ComplianceReq
from app.estimating.reports import (
    Report,
    ReportTable,
    money_text,
    register,
    split_visible,
    total_text,
)
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked, total

HEADERS = (
    "Kind",
    "Bid number",
    "Status",
    "Bond or guarantee",
    "Amount",
    "Within single capacity",
    "Basis",
)
OPEN_BOND = "Open bid bond or guarantee"
AWAITING = "Bond required on bid awaiting award"
NOT_COUNTED = "Security requirement Unknown (not counted)"
AWARD_PHASES = ("Before Award", "Performance")


def _tracked(row: object, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _within(amount: Tracked, single: Tracked) -> str:
    fits = single.ge(amount)
    return "Unknown" if fits is None else ("Yes" if fits else "No – above single capacity")


def bid_security(bid: Bid) -> tuple[str, Tracked, str, str] | None:
    """(kind, amount, form, basis) of an open bid's bid security; None when not required."""
    row = releaseterms.terms(bid)
    required = row.security_required if row else "Unknown"
    if required == "No":
        return None
    if row is None or required != "Yes":
        return NOT_COUNTED, Tracked.unknown("security requirement Unknown"), "Unknown", ""
    form = row.bid_security_type or "Unknown"
    penal = _tracked(row, "penal_sum")
    if penal.value is not None:
        return OPEN_BOND, penal, form, "penal sum (4D.4 E)"
    pct = _tracked(row, "penal_pct")
    if pct.value is None or pct.marker is Marker.NOT_APPLICABLE:
        return OPEN_BOND, Tracked.unknown("no penal sum"), form, "penal sum Unknown"
    price = reportdata._price(reportdata._latest(bid))
    return OPEN_BOND, pct * price, form, f"{pct.value * 100:f} % of the price as submitted"


def award_bonds(bid: Bid) -> list[ComplianceReq]:
    """Applicable T1 rows of a SUBMITTED bid that name a bond due before award or in
    performance (TODO(design): no bond-requirement field)."""
    rows = ComplianceReq.objects.filter(
        bid=bid,
        applicability="Applicable",
        due_phase__in=AWARD_PHASES,
        obligation__icontains="bond",
    )
    return list(rows.order_by("req_id"))


def bonding_report(user: User, filters: Mapping[str, str], now: datetime) -> ReportTable:
    """A4 (AT-RP8): bonds and backlog against the company's bonding capacity."""
    day = now.date()
    capacity = bonding_in_effect(day)
    bids = Bid.objects.filter(status__in=home.OPEN, mode=LIVE_BID).order_by("due_utc", "bid_no")
    shown, hidden = split_visible(user, list(bids))
    rows: list[tuple[str, ...]] = []
    counted: list[Tracked] = []
    held: list[Bid] = []
    for bid in shown:
        found = bid_security(bid)
        if found is not None:
            kind, amount, form, basis = found
            if kind == OPEN_BOND:
                counted.append(amount)
            within = _within(amount, capacity.single_capacity) if kind == OPEN_BOND else ""
            rows.append((kind, bid.bid_no, bid.status, form, money_text(amount), within, basis))
            held.append(bid)
        if bid.status == BidStatus.SUBMITTED.value:
            for req in award_bonds(bid):
                amount = Tracked.unknown("no bond amount recorded")
                counted.append(amount)
                basis = f"T1 {req.req_id}: {req.obligation}"
                rows.append((AWAITING, bid.bid_no, bid.status, "Unknown", money_text(amount),
                             "Unknown", basis))  # fmt: skip
                held.append(bid)
    entry = backlog()
    if entry is None:
        work = Tracked.unknown("no backlog entered")
        as_of = "Unknown"
    else:
        work, as_of = _tracked(entry, "amount"), entry.as_of.isoformat()
    bonds = total(counted)
    used = total([work, *counted])
    remaining = capacity.aggregate_capacity - used.as_tracked()
    if hidden:
        remaining = Tracked.unknown("restricted bids are left out")
    return ReportTable(
        key="A4",
        title="Bonding capacity use",
        filters_text=f"Open bids on {day}",
        headers=HEADERS,
        rows=tuple(rows),
        totals=(
            ("Single bonding capacity", money_text(capacity.single_capacity)),
            ("Aggregate bonding capacity", money_text(capacity.aggregate_capacity)),
            (f"Backlog (as of {as_of})", money_text(work)),
            ("Bonds listed", total_text(bonds) if counted else "None listed"),
            ("Backlog and bonds", total_text(used)),
            ("Remaining aggregate capacity", money_text(remaining)),
        ),
        restricted=hidden,
        notes=(
            "Remaining aggregate capacity = aggregate capacity − (backlog + bonds listed); "
            "Unknown when capacity, backlog or any bond amount is Unknown.",
            "A bid whose security requirement is Unknown is listed and not counted.",
        ),
        bids=tuple(dict.fromkeys(held)),
    )


register(Report("A4", "Bonding capacity use", bonding_report, ()))
