"""Management report A2 Win/loss and hit rate, and competitor results (block B63c; design
7.9b A2 and bid_result_competitor, 7.4e closeout_record and lesson, 5.1, AT-RP7).

record_competitor() saves one competitor result (name, price as published, rank) only with a
public award document attached: a file of this bid, and only once the bid's result record
(closeout_record, step 10) exists. Names taken from that document are not run through the
5.6 competitor-name rule, which still applies to leveling notes.

win_loss() lists every released bid with its result, debrief notes, lessons and competitor
results; the hit rate counts awarded bids against released bids with a recorded result in
each group, and bids with no recorded result are listed and left out of the rate.

TODO(design): 7.9b A2 "released bids": read as a live bid whose status is SUBMITTED,
AWARDED, NOT AWARDED or WITHDRAWN, or that has a result record. A WITHDRAWN result is a
recorded result, so it counts in the rate's base (not awarded).
TODO(design): 7.9b A2 "result reason" and "service line": no table holds either
(closeout_record has no reason column; 7.4 has no service line), so both are Unknown and
service line is one Unknown group. 7.9b names no period for A2: every released bid is used.
TODO(design): 7.9b "attached to the bid's result record": read as any file of the bid chosen
when the competitor result is recorded, after the result record exists (it need not be the
result notice file itself). Who records: the bid team (as closeout).
"""

from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal

from django.db import transaction
from django.db.models import Q

from app.core.audit import audit_context
from app.core.models import BidFile, User
from app.estimating.contracts import BidType
from app.estimating.models import (
    LIVE_BID,
    Bid,
    BidResultCompetitor,
    BidRouting,
    BidTeamMember,
    CloseoutRecord,
    Lesson,
)
from app.estimating.reconcile import tracked
from app.estimating.reports import Report, ReportTable, money_text, register, split_visible
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

RELEASED = (
    BidStatus.SUBMITTED.value,
    BidStatus.AWARDED.value,
    BidStatus.NOT_AWARDED.value,
    BidStatus.WITHDRAWN.value,
)
RESULTS = (BidStatus.AWARDED.value, BidStatus.NOT_AWARDED.value, BidStatus.WITHDRAWN.value)
UNKNOWN = "Unknown"
GROUPS = ("Bid type", "Customer or agency", "Business unit", "NAICS code", "Service line")


class CompetitorRefused(ValueError):
    """A competitor result was refused; the message says what to fix."""


def record_competitor(
    bid: Bid, *, document_file_id: str, name: str, price: Tracked, rank: int | None, by: User
) -> BidResultCompetitor:
    """Save one competitor result from a public award document (7.9b A2, AT-RP7)."""
    if not BidTeamMember.objects.filter(bid=bid, user=by).exists():
        raise CompetitorRefused("only the bid team records competitor results")
    errors = []
    if not CloseoutRecord.objects.filter(bid=bid).exists():
        errors.append("record the bid's result first (step 10)")
    doc = None
    if document_file_id.strip().isdigit():
        doc = BidFile.objects.filter(file_id=int(document_file_id), bid_ref=str(bid.bid_id)).first()
    if doc is None:
        errors.append("attach the public award document (a file of this bid)")
    if not name.strip():
        errors.append("a competitor result needs the competitor name")
    if rank is not None and rank < 1:
        errors.append("rank must be 1 or more, or left blank for Unknown")
    if errors or doc is None:
        raise CompetitorRefused("; ".join(errors))
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = BidResultCompetitor(
            bid=bid, document=doc, name=name.strip(), rank=rank, created_by=by
        )
        setattr(row, "price", price)  # noqa: B010 (TrackedField property)
        row.save()
        return row


def result_of(bid: Bid, record: CloseoutRecord | None) -> str | None:
    """The recorded result (closeout_record, else a result status), or None."""
    if record is not None:
        return record.result
    return bid.status if bid.status in RESULTS else None


def hit_rate(awarded: int, with_result: int, no_result: int) -> str:
    """Awarded against released bids with a result; division by zero is Unknown (5.1)."""
    rate = Tracked(Decimal(awarded), Marker.NONE) / Tracked(Decimal(with_result), Marker.NONE)
    tail = f"; {no_result} with no result yet (left out)"
    if rate.value is None:
        return f"Unknown – no released bid with a recorded result{tail}"
    pct = (rate * Tracked(Decimal(100), Marker.NONE)).to_cents().value
    return f"{awarded} awarded of {with_result} with a result ({pct:.2f} %){tail}"


def _competitors(rows: list[BidResultCompetitor]) -> str:
    return "; ".join(
        f"{c.name}: {money_text(tracked(c, 'price'))}, rank "
        f"{c.rank if c.rank is not None else UNKNOWN} (document {c.document.name})"
        for c in rows
    )


def win_loss(user: User, filters: Mapping[str, str], now: datetime) -> ReportTable:
    """A2 Win/loss and hit rate (AT-RP7)."""
    released = Bid.objects.filter(mode=LIVE_BID).filter(
        Q(status__in=RELEASED) | Q(bid_id__in=CloseoutRecord.objects.values("bid_id"))
    )
    shown, hidden = split_visible(user, list(released.order_by("due_utc", "bid_no")))
    ids = [b.bid_id for b in shown]
    records = {r.bid_id: r for r in CloseoutRecord.objects.filter(bid_id__in=ids)}
    naics = dict(BidRouting.objects.filter(bid_id__in=ids).values_list("bid_id", "naics_code"))
    lessons: dict[object, list[str]] = defaultdict(list)
    for les in Lesson.objects.filter(bid_id__in=ids).select_related("owner").order_by("lesson_id"):
        who = les.owner.get_full_name() or les.owner.get_username()
        lessons[les.bid_id].append(f"{les.lesson_id}: {les.lesson} (owner {who})")
    comps: dict[object, list[BidResultCompetitor]] = defaultdict(list)
    found = BidResultCompetitor.objects.filter(bid_id__in=ids).select_related("document")
    for c in found.order_by("rank", "name"):
        comps[c.bid_id].append(c)
    rows = []
    counts: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    for bid in shown:
        record = records.get(bid.bid_id)
        result = result_of(bid, record)
        keys = (
            BidType(bid.bid_type).label(),
            bid.owner_agency or UNKNOWN,
            str(bid.business_unit_id),
            naics.get(bid.bid_id) or UNKNOWN,
            UNKNOWN,
        )
        for group in (("All released bids", ""), *zip(GROUPS, keys, strict=True)):
            n = counts[group]
            if result is None:
                n[2] += 1
            else:
                n[0] += result == BidStatus.AWARDED.value
                n[1] += 1
        rows.append(
            (
                bid.bid_no,
                bid.name,
                *keys,
                result or "No result recorded",
                UNKNOWN,
                (record.debrief_notes if record else "") or UNKNOWN,
                "; ".join(lessons[bid.bid_id]) or "None recorded",
                _competitors(comps[bid.bid_id]) or "None recorded",
            )
        )
    totals = tuple(
        (f"Hit rate – {g}{': ' + v if v else ''}", hit_rate(*counts[(g, v)]))
        for g, v in sorted(counts, key=lambda k: (k != ("All released bids", ""), k))
    )
    headers = (
        "Bid number",
        "Bid name",
        *GROUPS,
        "Result",
        "Result reason",
        "Debrief notes",
        "Lessons",
        "Competitor results (public award document)",
    )
    notes = (
        "Hit rate = awarded ÷ released bids with a recorded result; WITHDRAWN counts as a "
        "result. Bids with no result are listed and left out of the rate.",
        "Result reason and service line are not held by BidSuite: Unknown.",
    )
    return ReportTable(
        "A2",
        "Win/loss and hit rate",
        "Every released bid",
        headers,
        tuple(rows),
        totals,
        hidden,
        notes,
        bids=tuple(shown),
    )


register(Report("A2", "Win/loss and hit rate", win_loss, ()))
