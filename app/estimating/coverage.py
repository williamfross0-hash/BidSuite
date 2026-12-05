"""Bid-team report B3 Quote coverage and outreach log (block B63d1; design 7.9b B3,
sub_invitation, 7.4b T7, 5.1, AT-RP11). Built for one bid from its sub_invitation rows and
T7 quotes; nothing is estimated or filled in, and every amount keeps its marker.

Every invitation appears with its response and any quote received; the outreach category is
shown exactly as recorded (never mapped). A blank field is Unknown; a blank response is
"Unknown (no response recorded)", which is not the recorded response "No response".

TODO(design): 7.9b B3 "for each package, every subcontractor and supplier invited": T7 quotes
that no invitation links to are also listed, under their work package, as "No invitation
recorded", so a coverage gap shows.
TODO(design): 7.9b B3 "small and disadvantaged business outreach": outreach category is free
text with no list (B22), so the totals count invitations per category as recorded.
TODO(design): 7.9c sending is not built: every invitation is entered by hand (B22 grid).
"""

from collections import Counter
from collections.abc import Mapping

from app.core.models import User
from app.estimating import quotes
from app.estimating.models import Bid, QuoteLevel, SubInvitation
from app.estimating.reconcile import tracked
from app.estimating.reports import BidReport, ReportTable, money_text, register_bid

UNKNOWN = "Unknown"
NO_RESPONSE_RECORDED = "Unknown (no response recorded)"
NO_INVITATION = "No invitation recorded"
HEADERS = (
    "Package",
    "Invitation ID",
    "Vendor",
    "Invited on",
    "Method",
    "Contact",
    "Outreach category",
    "Response",
    "Decline reason",
    "Quote ID",
    "Bidder",
    "Quote reference",
    "Original amount",
    "Leveled amount",
)


def _text(value: str) -> str:
    return value if value.strip() else UNKNOWN


def _quote_cells(q: QuoteLevel | None) -> tuple[str, ...]:
    if q is None:
        return ("", "", "", "", "")
    return (
        q.level_id,
        _text(q.bidder),
        _text(q.quote_ref),
        money_text(tracked(q, "original_amount")),
        money_text(quotes.leveled(q)),
    )


def _invitation_row(inv: SubInvitation) -> tuple[str, ...]:
    return (
        inv.package,
        inv.invitation_id,
        inv.vendor,
        inv.invited_on.isoformat(),
        _text(inv.method),
        _text(inv.contact),
        inv.outreach_category,  # AT-RP11: as recorded, blank stays blank
        inv.response or NO_RESPONSE_RECORDED,
        inv.decline_reason,
        *_quote_cells(inv.quote),
    )


def _quote_row(q: QuoteLevel) -> tuple[str, ...]:
    package = q.work_package or UNKNOWN
    return (package, "", NO_INVITATION, "", "", "", "", "", "", *_quote_cells(q))


def coverage(user: User, bid: Bid, filters: Mapping[str, str]) -> ReportTable:
    """B3: every invitation by package and Invitation ID, then T7 quotes with no invitation."""
    invitations = list(
        SubInvitation.objects.filter(bid=bid)
        .select_related("quote")
        .order_by("package", "invitation_id")
    )
    linked = {i.quote_id for i in invitations if i.quote_id}
    loose = [
        q
        for q in QuoteLevel.objects.filter(bid=bid).order_by("work_package", "level_id")
        if q.level_id not in linked
    ]
    rows = [_invitation_row(i) for i in invitations] + [_quote_row(q) for q in loose]
    per_package: dict[str, Counter[str]] = {}
    for inv in invitations:
        per_package.setdefault(inv.package, Counter())[inv.response or UNKNOWN] += 1
    totals: list[tuple[str, str]] = []
    for package, counts in sorted(per_package.items()):
        parts = [f"{sum(counts.values())} invited"]
        parts += [f"{counts[r]} {r}" for r in ("Quoted", "Declined", "No response", UNKNOWN)]
        totals.append((f"Package {package}", ", ".join(parts)))
    outreach = Counter(i.outreach_category for i in invitations)
    for category, count in sorted(outreach.items()):
        totals.append((f"Outreach category: {category or '(blank)'}", str(count)))
    totals.append(("Quotes with no invitation recorded", str(len(loose))))
    notes = (
        "Outreach categories are shown as recorded. A blank response is Unknown: no response "
        "has been recorded on the invitation.",
        "Invitations are entered by hand on the invitations grid (7.9c sending is not built).",
    )
    return ReportTable(
        "B3",
        "Quote coverage and outreach",
        f"{bid.bid_no} all packages",
        HEADERS,
        tuple(rows),
        tuple(totals),
        notes=notes,
    )


register_bid(BidReport("B3", "Quote coverage and outreach log", coverage, ()))
