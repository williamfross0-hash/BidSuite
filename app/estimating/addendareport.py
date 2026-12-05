"""Bid-team report B4 Addenda impact (block B63d2; design 7.9b B4, 7.3 reopen rules and
late-addendum escalation, 7.4c T2 and T12, 5.1, AT-RP12). Read-only; nothing is estimated.

Each addendum or SF 30 amendment is a 7.3 change event with trigger "Addendum" (B18a), shown
with when and by whom it was recorded, its detail, the steps it reopened, the late-change
decision if it came inside the window (B57c), the bid version current when it was recorded,
and the changes in price, quantity and scope from that version to each later version (the B2
comparison rows: T10 lines, scope assignment, qualifications, change in the T10 total).

TODO(design): 7.9b B4 "with its acknowledgment": no record holds a per-addendum
acknowledgment (7.10 "each SF 30 creates ... an acknowledgment row on the bid form" is not
built), so it is Unknown; T12 release check 1 ("Every SF 30 amendment or addendum
acknowledged.") of the version current at the time is shown beside it.
TODO(design): 7.9b B4 "changes ... made after it, by bid version": changes are compared
version to version; edits made inside one version after the addendum are not split out by
time (the change log is not read). A change event names no T2 document, so T2 rows marked
"Changed by addendum" are listed separately.
"""

from collections.abc import Mapping

from django.utils import timezone

from app.core.models import User
from app.estimating import bidreports
from app.estimating.models import (
    Bid,
    BidVersion,
    ChangeEvent,
    ChangeTrigger,
    Document,
    LateChangeDecision,
    ReleaseCheck,
)
from app.estimating.reports import BidReport, ReportTable, register_bid

HEADERS = ("Addendum", "Section", "ID", "Detail", "Old", "New")
ACK_UNKNOWN = (
    "Unknown – no acknowledgment record for this addendum (7.10 SF 30 acknowledgment rows "
    "are not built)"
)
ACK_CHECK = "01"  # 7.4c T12 check 1: every SF 30 amendment or addendum acknowledged
NO_LATER = "No later version: changes inside one version are not split by time"


def _person(user: User | None) -> str:
    return (user.get_full_name() or user.username) if user is not None else "Unknown"


def version_at(bid: Bid, change: ChangeEvent) -> BidVersion | None:
    """The bid version current when the change was recorded (the latest created by then)."""
    return (
        BidVersion.objects.filter(bid=bid, created_at__lte=change.created_at)
        .order_by("-seq")
        .first()
    )


def _ack_check(bid: Bid, version: BidVersion) -> str:
    row = ReleaseCheck.objects.filter(bid=bid, version=version, check_id=ACK_CHECK).first()
    if row is None:
        return f"Unknown – no T12 check 1 on version {version.seq}"
    return f"Version {version.seq}: {row.result or 'not checked yet'}"


def _late(change: ChangeEvent) -> str:
    decision = LateChangeDecision.objects.filter(change=change).first()
    if decision is None:
        return "None (recorded outside the late-change window)"
    return decision.choice or "Waiting for the Bid Manager's decision"


def _later(user: User, bid: Bid, label: str, base: BidVersion) -> list[tuple[str, ...]]:
    """B2 differences from the addendum's version to each later version, with the change in
    the T10 total; Unknown is kept (5.1)."""
    later = BidVersion.objects.filter(bid=bid, seq__gt=base.seq).order_by("seq")
    rows: list[tuple[str, ...]] = []
    for version in later:
        compared = bidreports.comparison(user, bid, {"from": str(base.seq), "to": str(version.seq)})
        name = f"Version {version.seq} ({version.reason})"
        for section, rid, change, field, old, new in compared.rows:
            rows.append((label, f"{name}: {section}", rid, f"{change}: {field}", old, new))
        if not compared.rows:
            rows.append((label, name, "", "No change in price, quantity or scope", "", ""))
        change_total = dict(compared.totals).get("Change in total", "Unknown")
        rows.append((label, f"{name}: change in total (T10)", "", change_total, "", ""))
    if not rows:
        rows.append((label, "Later versions", "", NO_LATER, "", ""))
    return rows


def addenda_impact(user: User, bid: Bid, filters: Mapping[str, str]) -> ReportTable:
    """B4: each recorded addendum or SF 30 with acknowledgment, reopened steps and later
    changes by bid version (AT-RP12)."""
    changes = list(
        ChangeEvent.objects.filter(bid=bid, trigger=ChangeTrigger.ADDENDUM.value)
        .select_related("created_by")
        .order_by("created_at", "change_id")
    )
    rows: list[tuple[str, ...]] = []
    for n, change in enumerate(changes, start=1):
        label = f"Addendum {n}"
        when = timezone.localtime(change.created_at).strftime("%Y-%m-%d %H:%M %Z")
        steps = ", ".join(str(s) for s in change.steps_reopened) or "None"
        base = version_at(bid, change)
        rows.append((label, "Recorded", "", f"{when} by {_person(change.created_by)}", "", ""))
        rows.append((label, "Detail", "", change.detail, "", ""))
        rows.append((label, "Acknowledgment", "", ACK_UNKNOWN, "", ""))
        rows.append((label, "Steps reopened (7.3)", "", steps, "", ""))
        rows.append((label, "Late-change decision", "", _late(change), "", ""))
        if base is None:
            rows.append((label, "Version at the time", "", "Unknown – no version yet", "", ""))
            continue
        rows.append((label, "Version at the time", "", f"Version {base.seq}", "", ""))
        rows.append((label, "T12 check 1 (addenda acknowledged)", "", _ack_check(bid, base),
                     "", ""))  # fmt: skip
        rows += _later(user, bid, label, base)
    changed_docs = Document.objects.filter(bid=bid).exclude(changed_by_addendum__isnull=True)
    for doc in changed_docs.exclude(changed_by_addendum="").order_by("doc_id"):
        rows.append((f"Doc {doc.changed_by_addendum}", "T2 document changed by addendum",
                     doc.doc_id, doc.title or doc.file_name, "", ""))  # fmt: skip
    totals = (
        ("Addenda and SF 30 amendments recorded", str(len(changes))),
        ("With an acknowledgment record", "Unknown – not recorded per addendum"),
    )
    notes = (
        "An addendum is a 7.3 change event recorded on the bid's Record a change page.",
        "Changes are compared version to version (B2); edits made inside one version after "
        "an addendum are not separated by time.",
    )
    return ReportTable("B4", "Addenda impact", f"{bid.bid_no} all addenda", HEADERS,
                       tuple(rows), totals, notes=notes)  # fmt: skip


register_bid(BidReport("B4", "Addenda impact", addenda_impact, ()))
