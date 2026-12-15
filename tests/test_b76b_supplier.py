"""B76b: 9.10 supplier corrective action requests and the supplier rating at package close
(AT-SQA2). 4A: the Quality Reviewer approves supplier corrective actions. SAMPLE data only."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from test_b18a_steps import Team
from test_b20a_estimate import team  # noqa: F401
from test_b52a_award import PKG
from test_b53b_closeout import _evidence
from test_b76a_quality import _ncr, _received

from app.core import timing
from app.core.access import grant_designation
from app.core.companysettings import SettingRefused
from app.core.contracts import Designation
from app.core.models import TimingKey
from app.estimating.models import Bid
from app.purchasing import closeout, supplierquality
from app.purchasing.models import (
    CarOutcome,
    NeedKind,
    PurchasingItem,
    QuotePrice,
    RatingResult,
    ReceiptKind,
    SupplierRating,
)
from app.purchasing.supplierquality import SupplierQualityRefused
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

pytestmark = pytest.mark.django_db
RATING = TimingKey.SUPPLIER_RATING.value


def _promise(bid: Bid, item: str, days: int | None) -> None:
    """The Selected quote's promised delivery date: today + days, or Unknown (None)."""
    quote = PurchasingItem.objects.get(pk=(bid.bid_id, item)).selected_quote_id
    price = QuotePrice.objects.get(bid=bid, quote_id=quote)
    day = (
        TrackedDate.unknown("SAMPLE: not stated")
        if days is None
        else TrackedDate(timezone.localdate() + timedelta(days=days), Marker.NONE, "SAMPLE quote")
    )
    setattr(price, "quoted_delivery", day)  # noqa: B010 (TrackedDateField)
    price.save()


def _t(row: SupplierRating, name: str) -> Tracked:
    found: Tracked = getattr(row, name)
    return found


def _close(bid: Bid, people: Team, by: str, item: str) -> None:
    """Accept the line, settle both closeout needs as not required, then close (9.9)."""
    closeout.record_receipt(
        bid.bid_id, PKG, item, ReceiptKind.ACCEPTANCE, by=by,
        evidence_file_id=_evidence(bid, people, "SAMPLE-acceptance.pdf"),
    )  # fmt: skip
    for need in NeedKind:
        closeout.set_need(bid.bid_id, PKG, need, by=by, required=False, basis="SAMPLE none")
    closeout.close_package(bid.bid_id, PKG, by=by)


def test_at_sqa2_supplier_rating(team: Team) -> None:  # noqa: F811
    """AT-SQA2: closing a package calculates the supplier rating; a rating below the company
    threshold flags the vendor's qualification for review."""
    with pytest.raises(SettingRefused, match="0 to 100"):
        timing.save_setting(team.admin, RATING, "101", "SAMPLE")
    timing.save_setting(team.admin, RATING, "80", "SAMPLE supplier policy")
    assert timing.setting(RATING).describe() == "80 percent"

    bid, by, item, receipt = _received(team, "SAMPLE-B76B-SQA2")
    _promise(bid, item, 5)  # received before the promised date: on time
    _ncr(bid, team, by, item, receipt)  # the only received line has an NCR
    assert not SupplierRating.objects.filter(bid=bid).exists()
    _close(bid, team, by, item)

    (rating,) = SupplierRating.objects.filter(bid=bid)
    assert (rating.rating_id, rating.package_id) == ("RAT-0001", PKG)
    assert _t(rating, "quality").value == Decimal(0)
    assert _t(rating, "delivery").value == Decimal(100)
    assert _t(rating, "documentation").marker is Marker.NOT_APPLICABLE
    assert (_t(rating, "overall").value, _t(rating, "threshold").value) == (Decimal(0), Decimal(80))
    assert rating.result == RatingResult.BELOW.value
    assert "1 received; 1 with an NCR" in rating.basis
    assert supplierquality.under_review(bid.bid_id) == [rating.vendor_id]
    assert supplierquality.ratings(bid.bid_id, rating.vendor_id) == [rating]

    # the database refuses "below" without both values (an Unknown is never below)
    with pytest.raises(IntegrityError), transaction.atomic():
        SupplierRating.objects.filter(pk=rating.pk).update(
            threshold_value=None, threshold_m="Unknown"
        )


def test_b76b_unknown_rating_or_threshold_is_never_below(team: Team) -> None:  # noqa: F811
    bid, by, item, _receipt = _received(team, "SAMPLE-B76B-UNSET")
    _promise(bid, item, 5)
    _close(bid, team, by, item)  # no threshold set: Unknown until set, never zero
    (rating,) = SupplierRating.objects.filter(bid=bid)
    assert _t(rating, "overall").value == Decimal(100)
    assert _t(rating, "threshold").marker is Marker.UNKNOWN
    assert rating.result == RatingResult.UNKNOWN.value
    assert supplierquality.under_review(bid.bid_id) == []

    timing.save_setting(team.admin, RATING, "90", "SAMPLE supplier policy")
    other, by2, item2, _r = _received(team, "SAMPLE-B76B-NODATE")
    _promise(other, item2, None)  # promised date Unknown: delivery Unknown, never 0
    _close(other, team, by2, item2)
    (late,) = SupplierRating.objects.filter(bid=other)
    assert _t(late, "quality").value == Decimal(100)
    assert _t(late, "delivery").marker is Marker.UNKNOWN
    assert _t(late, "overall").marker is Marker.UNKNOWN
    assert late.result == RatingResult.UNKNOWN.value
    assert supplierquality.under_review(other.bid_id) == []


def test_b76b_late_receipt_meets_or_misses(team: Team) -> None:  # noqa: F811
    timing.save_setting(team.admin, RATING, "50", "SAMPLE supplier policy")
    bid, by, item, _receipt = _received(team, "SAMPLE-B76B-LATE")
    _promise(bid, item, -3)  # received three days after the promised date
    _close(bid, team, by, item)
    (rating,) = SupplierRating.objects.filter(bid=bid)
    assert (_t(rating, "quality").value, _t(rating, "delivery").value) == (Decimal(100), Decimal(0))
    assert rating.result == RatingResult.BELOW.value


def test_b76b_corrective_action_request(team: Team) -> None:  # noqa: F811
    bid, by, item, receipt = _received(team, "SAMPLE-B76B-CAR")
    ncr = _ncr(bid, team, by, item, receipt)
    today = timezone.localdate()
    with pytest.raises(SupplierQualityRefused, match="before today"):
        supplierquality.issue_car(bid.bid_id, ncr, by=by, request="SAMPLE fix",
                                  due=today - timedelta(days=1))  # fmt: skip
    with pytest.raises(SupplierQualityRefused, match="say what"):
        supplierquality.issue_car(bid.bid_id, ncr, by=by, request=" ", due=today)
    car = supplierquality.issue_car(
        bid.bid_id, ncr, by=by, request="SAMPLE root cause and packing fix", due=today
    )
    assert (car.car_id, car.ncr_id, car.due) == ("CAR-0001", ncr, today)
    assert supplierquality.car_state(bid.bid_id, car.car_id) == "Open"
    with pytest.raises(SupplierQualityRefused, match="still open"):
        supplierquality.issue_car(bid.bid_id, ncr, by=by, request="SAMPLE again", due=today)
    assert supplierquality.overdue(bid.bid_id, today) == []
    assert supplierquality.overdue(bid.bid_id, today + timedelta(days=1)) == [car]

    proof = _evidence(bid, team, "SAMPLE-verification.pdf")
    with pytest.raises(SupplierQualityRefused, match="only a Quality Reviewer"):
        supplierquality.verify(bid.bid_id, car.car_id, CarOutcome.EFFECTIVE, by=by,
                               reason="SAMPLE", evidence_file_id=proof)  # fmt: skip
    grant_designation(team.admin, team.manager, Designation.QUALITY_REVIEWER)
    with pytest.raises(SupplierQualityRefused, match="no supplier response"):
        supplierquality.verify(bid.bid_id, car.car_id, CarOutcome.EFFECTIVE, by=by,
                               reason="SAMPLE", evidence_file_id=proof)  # fmt: skip
    reply = _evidence(bid, team, "SAMPLE-supplier-8D.pdf")
    supplierquality.record_response(bid.bid_id, car.car_id, by=by, note="SAMPLE 8D report",
                                    evidence_file_id=reply)  # fmt: skip
    assert supplierquality.car_state(bid.bid_id, car.car_id) == "Response received"
    assert supplierquality.overdue(bid.bid_id, today + timedelta(days=1)) == []
    first = supplierquality.verify(
        bid.bid_id, car.car_id, CarOutcome.NOT_EFFECTIVE, by=by,
        reason="SAMPLE packing unchanged", evidence_file_id=proof,
    )  # fmt: skip
    assert (first.event_id, first.designation) == ("CAE-0002", "Quality Reviewer")
    assert supplierquality.car_state(bid.bid_id, car.car_id) == "Open"
    supplierquality.record_response(bid.bid_id, car.car_id, by=by, note="SAMPLE new crates",
                                    evidence_file_id=reply)  # fmt: skip
    supplierquality.verify(bid.bid_id, car.car_id, CarOutcome.EFFECTIVE, by=by,
                           reason="SAMPLE seen at receiving", evidence_file_id=proof)  # fmt: skip
    assert supplierquality.car_state(bid.bid_id, car.car_id) == "Closed"
    with pytest.raises(SupplierQualityRefused, match="is closed"):
        supplierquality.record_response(bid.bid_id, car.car_id, by=by, note="SAMPLE",
                                        evidence_file_id=reply)  # fmt: skip
    again = supplierquality.issue_car(bid.bid_id, ncr, by=by, request="SAMPLE", due=today)
    assert again.car_id == "CAR-0002"
