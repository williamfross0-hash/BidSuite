"""9.10 supplier corrective action requests and the supplier rating (B76b; AT-SQA2).
4A: "The Quality Reviewer designation approves NCR dispositions and supplier corrective
actions (9.10)."

- issue_car(): a supplier corrective action request (CAR-<NNNN>) issued from an NCR to the
  NCR's supplier, with what is asked and a due date.
- record_response(): the supplier's response, with its file.
- verify(): the verification record, a Quality Reviewer's approval: Effective closes the
  request; Not effective leaves it open for a new response.
- car_state(), overdue(): Open / Response received / Closed; open requests with no response
  after their due date.
- rate_package(): called by closeout.close_package(), one SupplierRating (RAT-<NNNN>) per
  supplier of the package: quality (NCRs against lines received), delivery (receipts against
  promised dates) and documentation (certificates and reports complete), each a Tracked
  percentage. Overall = the lowest part. Below the company threshold (timing setting
  "Supplier rating threshold", Unknown until set) flags the vendor's qualification (9.7).
- under_review(): the vendors whose newest rating on the bid is below the threshold.

TODO(design): 9.10 gives no rating scale, weighting or formula. Smallest option: each part is
a percentage of the supplier's lines (quality = received lines with no NCR; delivery =
received lines whose first receiving record is on or before the quote's promised delivery
date; documentation = lines whose current Certificate or test report submittals are approved
or closed) and the overall rating is the lowest part (no weights). A part that cannot be
worked out is Unknown (5.1): no line received, or a promised date Unknown. Documentation is
Not applicable when no certificate or test report covers the supplier's lines.
TODO(design): "promised dates" has no purchasing field of its own: the Selected quote's quoted
delivery date (9.2a Delivery and terms) is used; the receipt day is the day the first
Receiving record was entered (company time zone). 9.10 says "flags ... for review" only: the
flag is the newest rating below the threshold; what the review records, and whether it
blocks a release, are not stated (not built). A supplier not on the Vendors list (no vendor
ID) is not rated. The threshold is not an Appendix B row: a Setting with no second approval.
TODO(design): 9.10 gives no CAR ID form, no outcome list (Effective / Not effective) and does
not name who issues a request or records a response (any bid-team member); a due date before
today is refused; one open request per NCR.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from app.core import timing
from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import BidFile, User
from app.estimating.models import Bid
from app.estimating.transitions import file_of
from app.purchasing.closeout import _next_id
from app.purchasing.contracts import SubmittalNormalized
from app.purchasing.flowdowns import _open
from app.purchasing.models import (
    CarEvent,
    CarEventKind,
    CarOutcome,
    CorrectiveAction,
    DeliverableType,
    ItemSubmittal,
    LineReceipt,
    Ncr,
    PurchasingItem,
    Quote,
    QuotePrice,
    RatingResult,
    ReceiptKind,
    Submittal,
    SupplierRating,
    Vendor,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

SOURCE = "Supplier quality"  # change_log source (6.1)
HUNDRED = Tracked(Decimal(100), Marker.NONE)
COMPLETE = frozenset({SubmittalNormalized.APPROVED.value, SubmittalNormalized.CLOSED.value})
OPEN, RESPONDED, CLOSED = "Open", "Response received", "Closed"


class SupplierQualityRefused(ValueError):
    """A corrective action step was refused; the message says why."""


def _file(bid: Bid, file_id: str | None) -> BidFile:
    found = file_of(bid, file_id) if file_id else None
    if found is None:
        raise SupplierQualityRefused("the evidence must be a current file of this bid")
    return found


def _car(bid: Bid, car_id: str) -> CorrectiveAction:
    row = CorrectiveAction.objects.filter(bid=bid, car_id=car_id).first()
    if row is None:
        raise SupplierQualityRefused(f"{car_id} is not a corrective action request of this bid")
    return row


def _events(bid: Bid, car_id: str) -> list[CarEvent]:
    return list(CarEvent.objects.filter(bid=bid, car_id=car_id).order_by("created_at", "event_id"))


def car_state(bid_id: uuid.UUID, car_id: str) -> str:
    """Closed once a verification is Effective; Response received while the newest event is a
    response; otherwise Open."""
    bid = Bid.objects.get(pk=bid_id)
    events = _events(bid, _car(bid, car_id).car_id)
    if any(e.outcome == CarOutcome.EFFECTIVE.value for e in events):
        return CLOSED
    if events and events[-1].kind == CarEventKind.RESPONSE.value:
        return RESPONDED
    return OPEN


def issue_car(
    bid_id: uuid.UUID, ncr_id: str, *, by: str, request: str, due: date,
    today: date | None = None,
) -> CorrectiveAction:  # fmt: skip
    """A corrective action request to the NCR's supplier with a due date (9.10)."""
    bid, user = _open(bid_id, by)
    ncr = Ncr.objects.filter(bid=bid, ncr_id=ncr_id).first()
    if ncr is None:
        raise SupplierQualityRefused(f"{ncr_id} is not an NCR of this bid")
    if not request.strip():
        raise SupplierQualityRefused("say what the supplier is asked to correct")
    if due < (today or timezone.localdate()):
        raise SupplierQualityRefused("the due date is before today")
    for earlier in CorrectiveAction.objects.filter(bid=bid, ncr_id=ncr_id):
        if car_state(bid.bid_id, earlier.car_id) != CLOSED:
            raise SupplierQualityRefused(f"{earlier.car_id} on {ncr_id} is still open")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return CorrectiveAction.objects.create(
            bid=bid, car_id=_next_id(CorrectiveAction, "car_id", bid, "CAR-"), ncr_id=ncr_id,
            vendor_id=ncr.vendor_id, request=request.strip(), due=due, created_by=user,
        )  # fmt: skip


def _event(bid: Bid, user: User, car_id: str, kind: CarEventKind, note: str, file: BidFile,
           outcome: str = "", designation: str = "") -> CarEvent:  # fmt: skip
    with transaction.atomic(), audit_context(person=str(user.pk), source=SOURCE, reason=note):
        return CarEvent.objects.create(
            bid=bid, event_id=_next_id(CarEvent, "event_id", bid, "CAE-"), car_id=car_id,
            kind=kind.value, note=note, evidence=file, outcome=outcome,
            designation=designation, created_by=user,
        )  # fmt: skip


def record_response(
    bid_id: uuid.UUID, car_id: str, *, by: str, note: str, evidence_file_id: str
) -> CarEvent:
    """The supplier's response to an open request, with its file."""
    bid, user = _open(bid_id, by)
    _car(bid, car_id)
    if car_state(bid.bid_id, car_id) == CLOSED:
        raise SupplierQualityRefused(f"{car_id} is closed")
    if not note.strip():
        raise SupplierQualityRefused("summarize the supplier's response")
    return _event(
        bid, user, car_id, CarEventKind.RESPONSE, note.strip(), _file(bid, evidence_file_id)
    )


def verify(
    bid_id: uuid.UUID, car_id: str, outcome: CarOutcome, *, by: str, reason: str,
    evidence_file_id: str,
) -> CarEvent:  # fmt: skip
    """The verification record: a Quality Reviewer approves the corrective action (4A)."""
    bid, user = _open(bid_id, by)
    if not DbRoleTable().holds(str(user.pk), Designation.QUALITY_REVIEWER.value):
        raise SupplierQualityRefused("only a Quality Reviewer verifies a corrective action (4A)")
    _car(bid, car_id)
    if car_state(bid.bid_id, car_id) != RESPONDED:
        raise SupplierQualityRefused(f"{car_id} has no supplier response to verify")
    if not reason.strip():
        raise SupplierQualityRefused("give the verification's reason")
    return _event(
        bid, user, car_id, CarEventKind.VERIFICATION, reason.strip(),
        _file(bid, evidence_file_id), CarOutcome(outcome).value,
        Designation.QUALITY_REVIEWER.value,
    )  # fmt: skip


def overdue(bid_id: uuid.UUID, today: date | None = None) -> list[CorrectiveAction]:
    """Requests still Open (no response since the last verification) after their due date."""
    day = today or timezone.localdate()
    rows = CorrectiveAction.objects.filter(bid_id=bid_id, due__lt=day).order_by("car_id")
    return [r for r in rows if car_state(bid_id, r.car_id) == OPEN]


# ---- supplier rating (calculated in code when a package closes) ----


@dataclass(frozen=True)
class Parts:
    quality: Tracked
    delivery: Tracked
    documentation: Tracked
    basis: str


def _percent(part: int, whole: int, what: str) -> Tracked:
    if whole == 0:
        return Tracked.unknown(f"no {what}")
    value = Tracked(Decimal(part), Marker.NONE) / Tracked(Decimal(whole), Marker.NONE)
    return (value * HUNDRED).rounded()


def _promised(bid: Bid, quote_id: str | None) -> TrackedDate:
    price = QuotePrice.objects.filter(bid=bid, quote_id=quote_id).first() if quote_id else None
    if price is None:
        return TrackedDate.unknown("no promised delivery date")
    promised: TrackedDate = getattr(price, "quoted_delivery")  # noqa: B009 (TrackedDateField)
    return promised


def _delivery(bid: Bid, lines: list[PurchasingItem], first: dict[str, date]) -> Tracked:
    received = [line for line in lines if line.item_id in first]
    on_time, weak = 0, False
    for line in received:
        promised = _promised(bid, line.selected_quote_id)
        if promised.value is None or promised.marker is Marker.NOT_APPLICABLE:
            return Tracked.unknown(f"promised delivery date of {line.item_id} is Unknown")
        weak = weak or promised.marker is Marker.NOT_VERIFIED
        day = promised.value if isinstance(promised.value, date) else promised.value.date()
        on_time += first[line.item_id] <= day
    result = _percent(on_time, len(received), "line received")
    if weak and result.value is not None:
        return Tracked(result.value, Marker.NOT_VERIFIED, source_ref="calculated")
    return result


def _documentation(bid: Bid, items: list[str]) -> tuple[Tracked, int, int]:
    current = Submittal.objects.filter(
        bid=bid, is_current=True, deliverable_type=DeliverableType.CERTIFICATE.value
    )
    by_key = {(s.submittal_id, s.revision): s for s in current}
    needed: dict[str, bool] = {}
    for link in ItemSubmittal.objects.filter(bid=bid, item_id__in=items):
        sub = by_key.get((link.submittal_id, link.revision))
        if sub is not None:
            done = sub.normalized_status in COMPLETE or sub.status == "CLOSED"
            needed[link.item_id] = needed.get(link.item_id, True) and done
    if not needed:
        reason = "no certificate or test report covers the supplier's lines"
        return Tracked.not_applicable(reason), 0, 0
    complete = sum(needed.values())
    return _percent(complete, len(needed), "line needing a certificate"), complete, len(needed)


def parts(bid: Bid, package_id: str, vendor_id: str) -> Parts:
    """The three parts of one supplier's rating on one package, with the counts in words."""
    quotes = Quote.objects.filter(bid=bid, vendor_id=vendor_id).values_list("quote_id", flat=True)
    lines = list(
        PurchasingItem.objects.filter(
            bid=bid, package_id=package_id, selected_quote_id__in=list(quotes)
        ).order_by("item_id")
    )
    items = [line.item_id for line in lines]
    first: dict[str, date] = {}
    receipts = LineReceipt.objects.filter(
        bid=bid, package_id=package_id, item_id__in=items, kind=ReceiptKind.RECEIVING.value
    ).order_by("created_at")
    for receipt in receipts:
        first.setdefault(receipt.item_id, timezone.localdate(receipt.created_at))
    flagged = set(
        Ncr.objects.filter(
            bid=bid, package_id=package_id, vendor_id=vendor_id, item_id__in=list(first)
        ).values_list("item_id", flat=True)
    )
    quality = _percent(len(first) - len(flagged), len(first), "line received")
    documentation, complete, needing = _documentation(bid, items)
    basis = (
        f"{len(lines)} lines; {len(first)} received; {len(flagged)} with an NCR; "
        f"{complete} of {needing} certificate lines complete"
    )
    return Parts(quality, _delivery(bid, lines, first), documentation, basis)


def overall(found: Parts) -> Tracked:
    """The lowest part; Unknown if any part is Unknown; Not applicable parts are left out."""
    counted = [
        p
        for p in (found.quality, found.delivery, found.documentation)
        if p.marker is not Marker.NOT_APPLICABLE
    ]
    if not counted or any(p.value is None for p in counted):
        return Tracked.unknown("a part of the rating is Unknown")
    low = min(p.value for p in counted if p.value is not None)
    weak = any(p.marker is Marker.NOT_VERIFIED for p in counted)
    return Tracked(low, Marker.NOT_VERIFIED if weak else Marker.NONE, source_ref="calculated")


def _result(rating: Tracked, threshold: Tracked) -> RatingResult:
    if rating.value is None or threshold.value is None:
        return RatingResult.UNKNOWN  # Unknown is never "below the threshold"
    return RatingResult.BELOW if rating.value < threshold.value else RatingResult.MEETS


def rate_package(bid: Bid, package_id: str, user: User) -> list[SupplierRating]:
    """One rating per supplier of the package (closeout.close_package calls it, 9.10)."""
    chosen = PurchasingItem.objects.filter(
        bid=bid, package_id=package_id, selected_quote_id__isnull=False
    ).values_list("selected_quote_id", flat=True)
    quotes = Quote.objects.filter(bid=bid, quote_id__in=list(chosen))
    vendors = sorted({q.vendor_id for q in quotes if q.vendor_id})
    threshold = timing.supplier_rating_threshold()
    made = []
    for vendor_id in vendors:
        found = parts(bid, package_id, vendor_id)
        rating = overall(found)
        row = SupplierRating(
            bid=bid, rating_id=_next_id(SupplierRating, "rating_id", bid, "RAT-"),
            package_id=package_id, vendor_id=vendor_id, result=_result(rating, threshold).value,
            basis=found.basis, created_by=user,
        )  # fmt: skip
        for name, value in (
            ("quality", found.quality), ("delivery", found.delivery),
            ("documentation", found.documentation), ("overall", rating),
            ("threshold", threshold),
        ):  # fmt: skip
            setattr(row, name, value)
        row.save()
        made.append(row)
    return made


def under_review(bid_id: uuid.UUID) -> list[str]:
    """Vendor IDs whose qualification (9.7) is flagged: newest rating below the threshold."""
    newest: dict[str, SupplierRating] = {}
    for row in SupplierRating.objects.filter(bid_id=bid_id).order_by("created_at", "rating_id"):
        newest[row.vendor_id] = row
    return sorted(v for v, r in newest.items() if r.result == RatingResult.BELOW.value)


def ratings(bid_id: uuid.UUID, vendor_id: str) -> list[SupplierRating]:
    vendor = Vendor.objects.filter(bid_id=bid_id, vendor_id=vendor_id).first()
    if vendor is None:
        raise SupplierQualityRefused(f"{vendor_id} is not a supplier of this bid")
    return list(
        SupplierRating.objects.filter(bid_id=bid_id, vendor_id=vendor_id).order_by("rating_id")
    )
