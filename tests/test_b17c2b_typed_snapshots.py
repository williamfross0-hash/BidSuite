"""B17c2b: typed bid-start snapshots: bid_threshold_tier, the bid rate table and the size
standard's regulatory_check (design 4D.6 versioning rule, 4D.3 "Bid labor rates", 4D.4 A).
SAMPLE data only."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from test_b11a_signin import _account
from test_b17b_wizard import People, _client
from test_b17c1_parties import _start

from app.core import ratecards, sizestatus, thresholds
from app.core.contracts import Designation, Role
from app.core.models import ThresholdTierSet, User
from app.estimating.contracts import BidRole
from app.estimating.models import (
    Bid,
    BidCaptureValue,
    BidDeleteRefused,
    BidRate,
    BidThresholdTier,
    RegulatoryCheck,
)
from app.estimating.parties import start_parties
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db

UNIT = "SAMPLE-MECH"
NAICS = "SAMPLE-238220"
STANDARD = "SAMPLE size standard text (not a real SBA value)"
CITE = "SAMPLE citation"
BM, PA, AO = (
    Designation.BID_MANAGER.value,
    Designation.PRICING_APPROVER.value,
    Designation.AUTHORIZED_OFFICIAL.value,
)


@pytest.fixture
def people() -> People:
    return People()


def _bid(people: People, bid_no: str, naics: str = NAICS) -> Bid:
    start = _start(people, BidRole.PRIME, bid_no)
    start = replace(start, routing=replace(start.routing, naics_code=naics))
    return Bid.objects.get(pk=start_parties(start, by=str(people.estimator.pk)))


def _tiers(admin: User, approver: User, rows: list[tuple[str, str, str]]) -> None:
    data: dict[str, str] = {}
    for n, (lower, upper, who) in enumerate(rows, start=1):
        data |= {f"lower_{n}": lower, f"upper_{n}": upper, f"approver_{n}": who}
    thresholds.request_tiers(admin, UNIT, thresholds.tiers_from_form(data), "SAMPLE limits")
    pending = ThresholdTierSet.objects.get(unit_id=UNIT, status="Pending")
    thresholds.approve(approver, pending.pk)


def _card(admin: User, day: date, rows: list[tuple[str, str, str, str]], name: str) -> None:
    data: dict[str, str] = {}
    for n, (key, base, fringe, burden) in enumerate(rows, start=1):
        data |= {f"key_{n}": key, f"base_{n}": base, f"fringe_{n}": fringe, f"burden_{n}": burden}
    lines = ratecards.lines_from_form("Labor", data, "SAMPLE rates")
    ratecards.save_card(admin, "Labor", UNIT, name, day, None, lines, "SAMPLE rates")


def _size(admin: User, day: date, status: str, standard: str) -> None:
    sizestatus.save_size_status(
        admin, NAICS, day, status, "", standard, CITE, "SAMPLE setup", section="SAMPLE §1"
    )


def _second_admin() -> User:
    return _account("b17c2b-admin2", role=Role.ADMINISTRATOR, totp=False)[0]


def _company(people: People, day: date) -> None:
    _tiers(people.admin, _second_admin(), [("0", "250000", BM), ("250000", "", AO)])
    _card(people.admin, day, [("SAMPLE Pipefitter", "40", "", "30")], "SAMPLE card 1")
    _size(people.admin, day, "Small", STANDARD)


def _snapshot(bid: Bid) -> tuple[list[Any], list[Any], list[Any]]:
    tiers = [
        (t.tier_no, getattr(t, "lower_amount"), getattr(t, "upper_amount"), t.approver_designation)  # noqa: B009
        for t in BidThresholdTier.objects.filter(bid=bid).order_by("tier_no")
    ]
    rates = [
        (r.key, getattr(r, "base_rate"), getattr(r, "fringe"), getattr(r, "burden_pct"))  # noqa: B009
        for r in BidRate.objects.filter(bid=bid)
    ]
    check = RegulatoryCheck.objects.filter(bid=bid).values_list(
        "subject_type", "verified_value", "citation", "applies"
    )
    return tiers, rates, list(check)


# --- Done when ---------------------------------------------------------------------


def test_b17c2b_started_bid_holds_tiers_rates_and_size_standard_unchanged_later(
    people: People,
) -> None:
    earlier = timezone.localdate() - timedelta(days=10)
    _company(people, earlier)
    bid = _bid(people, "SAMPLE-B17C2B-1")
    version = bid.versions.get()

    tiers, rates, check = _snapshot(bid)
    assert [(n, lo.value, up.value, up.marker, who) for n, lo, up, who in tiers] == [
        (1, Decimal("0"), Decimal("250000"), Marker.NONE, BM),
        (2, Decimal("250000"), None, Marker.NOT_APPLICABLE, AO),
    ]
    assert {t.version_id for t in BidThresholdTier.objects.filter(bid=bid)} == {version.pk}
    assert {t.provenance for t in BidThresholdTier.objects.filter(bid=bid)} == {"CompanyDefault"}
    ((key, base, fringe, burden),) = rates
    assert (key, base.value, burden.value) == ("SAMPLE Pipefitter", Decimal("40"), Decimal("0.3"))
    assert (base.source_ref, base.as_of) == ("Company rate card", earlier)
    rate = BidRate.objects.get(bid=bid)
    assert getattr(rate, "company_base_rate") == base  # noqa: B009 (kept beside a bid change)
    assert (rate.card_name, rate.version_id, rate.kind) == ("SAMPLE card 1", version.pk, "Labor")
    assert check == [("Size standard", STANDARD, CITE, "Not verified")]
    size = BidCaptureValue.objects.get(bid=bid, field_id="company_size_status")
    assert (size.value_json["status"], size.marker, size.as_of) == ("Small", "", earlier)
    before = _snapshot(bid), size.value_json

    # Later company changes: new tiers, a new rate card, a new size status.
    _tiers(people.admin, _second_admin_again(), [("0", "1000", PA), ("1000", "", AO)])
    _card(people.admin, timezone.localdate(), [("SAMPLE Pipefitter", "99", "9", "50")], "SAMPLE 2")
    _size(people.admin, timezone.localdate(), "Other than small", "SAMPLE other text")
    assert ratecards.rates_in_effect(UNIT, timezone.localdate(), "Labor")[0].card_name == "SAMPLE 2"
    after = BidCaptureValue.objects.get(bid=bid, field_id="company_size_status").value_json
    assert (_snapshot(bid), after) == before

    # A bid started now gets the new values.
    newer = _snapshot(_bid(people, "SAMPLE-B17C2B-2"))
    assert newer[0][0][3] == PA and newer[1][0][1].value == Decimal("99")
    assert newer[2] == [("Size standard", "SAMPLE other text", CITE, "Not verified")]


def _second_admin_again() -> User:
    return User.objects.get(username__endswith="b17c2b-admin2")


def test_b17c2b_unknown_company_values_stay_unknown_never_zero(people: People) -> None:
    bid = _bid(people, "SAMPLE-B17C2B-3")  # no tiers, no rate card, no size status
    assert not BidThresholdTier.objects.filter(bid=bid).exists()  # materiality Unknown
    assert not BidRate.objects.filter(bid=bid).exists()  # rates Unknown
    assert not RegulatoryCheck.objects.filter(bid=bid).exists()  # size standard Unknown
    size = BidCaptureValue.objects.get(bid=bid, field_id="company_size_status")
    assert (size.value_json["status"], size.marker, size.as_of) == ("Unknown", "Unknown", None)

    blank = _bid(people, "SAMPLE-B17C2B-4", naics="")
    row = BidCaptureValue.objects.get(bid=blank, field_id="company_size_status")
    assert (row.value_json["status"], row.marker) == ("Unknown", "Unknown")

    # A blank company fringe is Unknown on the card and stays Unknown on the bid, not 0.
    _card(people.admin, timezone.localdate(), [("SAMPLE Helper", "25", "", "")], "SAMPLE card")
    _size(people.admin, timezone.localdate(), "", "")  # status Unknown, no size standard
    later = _bid(people, "SAMPLE-B17C2B-5")
    rate = BidRate.objects.get(bid=later)
    fringe: Tracked = getattr(rate, "fringe")  # noqa: B009
    burden: Tracked = getattr(rate, "burden_pct")  # noqa: B009
    assert (fringe.value, fringe.marker) == (None, Marker.UNKNOWN)
    assert (burden.value, burden.marker) == (None, Marker.UNKNOWN)
    assert not RegulatoryCheck.objects.filter(bid=later).exists()
    status = BidCaptureValue.objects.get(bid=later, field_id="company_size_status")
    assert (status.value_json["status"], status.marker) == ("Unknown", "Unknown")


def test_b17c2b_bid_page_shows_tiers_rates_and_size_standard_with_source_and_as_of(
    people: People,
) -> None:
    unknown = _bid(people, "SAMPLE-B17C2B-6")
    earlier = timezone.localdate() - timedelta(days=3)
    _company(people, earlier)
    bid = _bid(people, "SAMPLE-B17C2B-7")
    client = _client(people.estimator, people.estimator_secret)

    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    for text in (
        "Approval threshold tiers",
        "250000",
        "no upper limit",
        "Company threshold tiers",
        timezone.localdate().isoformat(),  # tiers took effect when approved
        "Bid labor rates",
        "SAMPLE Pipefitter",
        "40",
        "30 %",
        "Company rate card – SAMPLE card 1",
        earlier.isoformat(),
        STANDARD,
        CITE,
        "SAMPLE §1",
        "Company size status",
        f"NAICS {NAICS}: Small",
    ):
        assert text in page, text
    assert "materiality Unknown" not in page and "rates Unknown" not in page

    page = client.get(reverse("bid_page", args=[unknown.bid_id])).content.decode()
    assert "materiality Unknown" in page and "rates Unknown" in page
    assert "no size standard recorded" in page


def test_b17c2b_rows_are_never_deleted_and_checks_hold(people: People) -> None:
    _company(people, timezone.localdate())
    bid = _bid(people, "SAMPLE-B17C2B-8")
    for row in (
        BidThresholdTier.objects.filter(bid=bid).first(),
        BidRate.objects.get(bid=bid),
        RegulatoryCheck.objects.get(bid=bid),
    ):
        assert row is not None
        with pytest.raises(BidDeleteRefused):
            row.delete()
    version = bid.versions.get()
    for bad in (
        {"citation": ""},
        {"citation": CITE, "applies": "Maybe"},
        {"citation": CITE, "material": "Perhaps"},
        {"citation": CITE},  # a second size standard row on the same version
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            RegulatoryCheck.objects.create(
                bid=bid,
                version=version,
                subject_type="Size standard",
                created_by=people.estimator,
                **bad,
            )
    rate = BidRate.objects.get(bid=bid)
    setattr(rate, "burden_pct", Tracked(Decimal("1.5"), Marker.NONE))  # noqa: B010
    with pytest.raises(IntegrityError), transaction.atomic():
        rate.save()
