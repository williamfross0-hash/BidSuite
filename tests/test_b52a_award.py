"""B52a: vendor qualification records (9.7) and the award record with approval authority and
separation of duties (9.8).

Done when (B52a part of Step 67 B52): AT-P16 passes (test_at_p16_authority_and_separation);
the record halves of AT-P14 (an expired insurance certificate makes the package's
qualification not current: test_b52a_expired_insurance_not_current) and AT-P15 (fewer valid
quotes than expected and no sole-source justification: test_b52a_award_record_needs_
justification). Release checks 2 and 4 and gate G-15 are B52b's. SAMPLE data only.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401
from test_b43_vendors_quotes import _started
from test_b45b_costrules import _d, _na

from app.core import thresholds
from app.estimating.models import Bid
from app.purchasing.awardrecord import (
    AwardRecordRefused,
    approve,
    package_value,
    prepare,
    problems,
    quote_count,
)
from app.purchasing.contracts import EvidenceType, FallbackReason
from app.purchasing.models import (
    AwardBasis,
    AwardRecord,
    PoPackage,
    PriceMethod,
    PurchasingItem,
    QualificationKind,
)
from app.purchasing.qualification import (
    QualificationRefused,
    QualState,
    add_qualification,
    current,
    expiring,
    need,
    package_state,
)
from app.purchasing.quoteprices import set_price
from app.purchasing.quotes import place_quote
from app.purchasing.selection import select_quote
from app.purchasing.vendors import add_vendor
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

pytestmark = pytest.mark.django_db
PKG = "PO-SAMPLE-52"
PA, AO = "Pricing Approver", "Authorized Official"


def _tiers(people: Team, bid: Bid) -> None:
    """SAMPLE tiers for the bid's unit: 0-1000 Pricing Approver, 1000 and up Authorized
    Official."""
    if thresholds.tiers_in_effect(bid.business_unit_id):
        return  # tiers are per business unit, set once
    data = {"lower_1": "0", "upper_1": "1000", "approver_1": PA,
            "lower_2": "1000", "upper_2": "", "approver_2": AO}  # fmt: skip
    asked = thresholds.request_tiers(
        people.admin, bid.business_unit_id, thresholds.tiers_from_form(data), "SAMPLE"
    )
    thresholds.approve(people.compliance, asked.pk)


def _formal(bid: Bid, item: str, by: str, slot: int, name: str, price: str,
            vendor_id: str | None = None) -> str:  # fmt: skip
    """A formal supplier quotation with every price component known."""
    q = place_quote(bid.bid_id, item, slot, supplier_name=name if vendor_id is None else "",
                    vendor_id=vendor_id, by=by, evidence_type=EvidenceType.FORMAL,
                    fallback_reason=None if vendor_id else FallbackReason.TOO_FEW)  # fmt: skip
    set_price(bid.bid_id, q.quote_id, by=by, unit_price=_d(price), conversion=_d("1"),
              minimum_order=_na(), discounts=_na(), freight=_d("0.00"), other_charges=_na(),
              tax=Tracked.known_zero("SAMPLE: resale certificate on file"))  # fmt: skip
    return q.quote_id


def _package(people: Team, no: str, price: str = "10.00", quotes: int = 3) -> tuple[Bid, str, str]:
    """A started SAMPLE bid with its item in PKG and `quotes` formal quotes, slot 1 Selected
    (a listed Use vendor); returns (bid, item, buyer)."""
    bid, item, by = _started(people, no)
    PoPackage.objects.create(
        bid=bid, package_id=PKG, kind="Subcontract", created_by=people.estimator
    )
    row = PurchasingItem.objects.get(pk=(bid.bid_id, item))
    row.package_id = PKG
    row.save()
    vendor = add_vendor(bid.bid_id, "SAMPLE Mech Sub LLC", use_flag="Use", by=by)
    first = _formal(bid, item, by, 1, "", price, vendor_id=vendor.vendor_id)
    for slot in range(2, quotes + 1):
        _formal(bid, item, by, slot, f"SAMPLE Bidder {slot}", price)
    select_quote(bid.bid_id, item, first, by=by)
    _tiers(people, bid)
    return bid, item, by


def _day(d: date) -> TrackedDate:
    return TrackedDate(d, Marker.NONE, source_ref="SAMPLE certificate")


def test_at_p16_authority_and_separation(team: Team) -> None:  # noqa: F811
    bid, _item, by = _package(team, "SAMPLE-B52A-P16", price="1000.00")
    value = package_value(bid.bid_id, PKG)
    assert value.value is not None and value.value > Decimal(1000)  # tier 2: Authorized Official
    prepare(bid.bid_id, PKG, by=by, basis=AwardBasis.LOWEST, price_method=PriceMethod.COMPETITION)

    with pytest.raises(AwardRecordRefused, match="prepared the award record cannot approve"):
        approve(bid.bid_id, PKG, by=by)  # the buyer approving their own award record
    with pytest.raises(AwardRecordRefused, match="needs the Authorized Official designation"):
        approve(bid.bid_id, PKG, by=str(team.pricing.pk))  # below the package's tier
    assert AwardRecord.objects.get(bid=bid, package_id=PKG).approved_by_id is None

    done = approve(bid.bid_id, PKG, by=str(team.official.pk))
    assert (done.approver_designation, done.approved_value) == (AO, value.value)
    assert problems(bid.bid_id, PKG) == []
    with pytest.raises(AwardRecordRefused, match="approved award record is not changed"):
        prepare(bid.bid_id, PKG, by=by, basis=AwardBasis.BEST_VALUE,
                price_method=PriceMethod.COMPETITION)  # fmt: skip

    # the database refuses the same person on both sides too (CHECK award_record_separation)
    with pytest.raises(IntegrityError), transaction.atomic():
        AwardRecord.objects.filter(bid=bid, package_id=PKG).update(approved_by=done.prepared_by)


def test_b52a_tier_1_approver_and_unknown_value(team: Team) -> None:  # noqa: F811
    bid, item, by = _package(team, "SAMPLE-B52A-T1", price="10.00")
    prepare(bid.bid_id, PKG, by=by, basis=AwardBasis.LOWEST, price_method=PriceMethod.COMPETITION)
    done = approve(bid.bid_id, PKG, by=str(team.pricing.pk))  # within tier 1
    assert done.approver_designation == PA

    other, item2, by2 = _package(team, "SAMPLE-B52A-T1U", price="10.00")
    row = PurchasingItem.objects.get(pk=(other.bid_id, item2))
    row.selected_quote_id = None
    row.save()
    prepare(other.bid_id, PKG, by=by2, basis=AwardBasis.LOWEST,
            price_method=PriceMethod.COMPETITION)  # fmt: skip
    with pytest.raises(AwardRecordRefused, match="package value is Unknown"):
        approve(other.bid_id, PKG, by=str(team.official.pk))


def test_b52a_award_record_needs_justification(team: Team) -> None:  # noqa: F811
    bid, _item, by = _package(team, "SAMPLE-B52A-P15", quotes=1)
    assert quote_count(bid.bid_id, PKG) == (1, 3)
    assert problems(bid.bid_id, PKG) == ["no award record"]
    rec = prepare(bid.bid_id, PKG, by=by, basis=AwardBasis.LOWEST,
                  price_method=PriceMethod.COMPETITION)  # fmt: skip
    assert len(rec.competing_quotes) == 1
    assert problems(bid.bid_id, PKG) == [
        "1 valid quote(s), 3 expected, and no sole-source justification",
        "award record not approved",
    ]
    with pytest.raises(AwardRecordRefused, match="no sole-source justification"):
        approve(bid.bid_id, PKG, by=str(team.pricing.pk))

    prepare(bid.bid_id, PKG, by=by, basis=AwardBasis.SOLE_SOURCE,
            price_method=PriceMethod.ESTIMATE,
            sole_source_justification="SAMPLE: only one licensed sub in the county")  # fmt: skip
    approve(bid.bid_id, PKG, by=str(team.pricing.pk))
    assert problems(bid.bid_id, PKG) == []


def test_b52a_expired_insurance_not_current(team: Team) -> None:  # noqa: F811
    bid, _item, by = _package(team, "SAMPLE-B52A-P14")
    today = date(2026, 12, 12)
    assert current(bid.bid_id, PKG, today) == (True, [])  # nothing needed yet
    need(bid.bid_id, PKG, QualificationKind.INSURANCE, by=by,
         basis="Company setting: SAMPLE subcontract requirements")  # fmt: skip
    ok, reasons = current(bid.bid_id, PKG, today)
    assert not ok and reasons == ["SAMPLE Mech Sub LLC: Insurance certificate or endorsement "
                                  "Not verified (no record)"]  # fmt: skip

    vendor = package_state(bid.bid_id, PKG, today)[0].vendor_id
    assert vendor is not None
    cert = _file(bid, "SAMPLE-COI.pdf", team.estimator)
    add_qualification(bid.bid_id, vendor, QualificationKind.INSURANCE, by=by,
                      issued=_day(date(2025, 12, 1)), expires=_day(today - timedelta(days=1)),
                      evidence_file_id=str(cert.file_id), checked=True)  # fmt: skip
    row = package_state(bid.bid_id, PKG, today)[0]
    assert (row.state, row.reason) == (QualState.EXPIRED, "expired 2026-12-11")
    assert current(bid.bid_id, PKG, today)[0] is False

    renewal = _file(bid, "SAMPLE-COI-2027.pdf", team.estimator)
    unchecked = add_qualification(
        bid.bid_id, vendor, QualificationKind.INSURANCE, by=by, issued=_day(today),
        expires=_day(today + timedelta(days=20)), evidence_file_id=str(renewal.file_id),
    )  # fmt: skip
    assert package_state(bid.bid_id, PKG, today)[0].reason == "not checked"
    checked = add_qualification(
        bid.bid_id, vendor, QualificationKind.INSURANCE, by=by, issued=_day(today),
        expires=_day(today + timedelta(days=20)), evidence_file_id=str(renewal.file_id),
        checked=True,
    )  # fmt: skip
    assert current(bid.bid_id, PKG, today) == (True, [])
    assert [r.qualification_id for r in expiring(bid.bid_id, 30, today)] == [
        checked.qualification_id
    ]
    assert unchecked.qualification_id < checked.qualification_id
    assert expiring(bid.bid_id, 10, today) == []

    with pytest.raises(QualificationRefused, match="checked against its evidence file"):
        add_qualification(bid.bid_id, vendor, QualificationKind.LICENCE, by=by,
                          issued=_day(today), expires=_day(today), checked=True)  # fmt: skip
    with pytest.raises(QualificationRefused, match="not a vendor of this bid"):
        add_qualification(bid.bid_id, "VEN-9999", QualificationKind.LICENCE, by=by,
                          issued=_day(today), expires=_day(today))  # fmt: skip
