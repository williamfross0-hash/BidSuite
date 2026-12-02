"""B17c2a: bid_version (Initial row) and the bid-start snapshots of company settings in
bid_capture_value (design 4D.6 versioning rule, 7.4 bid_version). SAMPLE data only."""

from datetime import date, timedelta
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from test_b17b_wizard import People, _client
from test_b17c1_parties import _start

from app.core import defaults, licences, markupbonding, timing
from app.core.models import TimingKey
from app.estimating.contracts import BidRole
from app.estimating.models import (
    Bid,
    BidCaptureValue,
    BidDeleteRefused,
    BidVersion,
    CaptureField,
)
from app.estimating.parties import start_parties
from app.estimating.snapshots import READERS

pytestmark = pytest.mark.django_db

UNIT = "SAMPLE-MECH"


@pytest.fixture
def people() -> People:
    return People()


def _bid(people: People, bid_no: str) -> Bid:
    bid_id = start_parties(_start(people, BidRole.PRIME, bid_no), by=str(people.estimator.pk))
    return Bid.objects.get(pk=bid_id)


def _values(bid: Bid) -> dict[str, Any]:
    return {
        r.field_id: (r.value_json, r.marker, r.source_ref, r.as_of)
        for r in BidCaptureValue.objects.filter(bid=bid)
    }


def _company_values(people: People, day: date) -> None:
    admin = people.admin
    markupbonding.save_bonding(admin, day, "5000000", "", "SAMPLE surety", "SAMPLE")
    markupbonding.save_markup(admin, "Overhead", UNIT, day, "% of Cost", "10", "SAMPLE")
    licences.save_licence(
        admin,
        None,
        day,
        "SAMPLE state",
        "SAMPLE mechanical",
        "SAMPLE-123",
        "SAMPLE holder",
        "2027-12-31",
        "SAMPLE",
    )


# --- Done when ---------------------------------------------------------------------


def test_b17c2a_started_bid_holds_snapshots_unchanged_by_later_company_changes(
    people: People,
) -> None:
    earlier = date.today() - timedelta(days=10)
    _company_values(people, earlier)
    bid = _bid(people, "SAMPLE-B17C2-1")

    version = BidVersion.objects.get(bid=bid)
    assert (version.seq, version.reason, version.status) == (1, "Initial", "HOLD")
    assert version.parent_version is None and version.bid_prime is None
    rows = BidCaptureValue.objects.filter(bid=bid, version=version)
    assert {r.field_id for r in rows} == set(READERS)
    assert {r.provenance for r in rows} == {"CompanyDefault"}
    before = _values(bid)

    bonding, _, source, as_of = before["company_bonding"]
    assert bonding["single_capacity"]["value"] == "5000000.0000"
    assert bonding["aggregate_capacity"] == {
        "value": None,
        "marker": "Unknown",
        "source": markupbonding.BONDING_SOURCE,
        "as_of": earlier.isoformat(),
        "reason": bonding["aggregate_capacity"]["reason"],
    }
    assert (source, as_of) == (markupbonding.BONDING_SOURCE, earlier)
    markup = before["company_markup_bases"][0]
    assert markup["Overhead"]["basis"] == "% of Cost"
    assert markup["Overhead"]["rate"]["value"] == "0.1000"
    assert markup["Fee"]["rate"]["marker"] == "Unknown" and markup["Fee"]["rate"]["value"] is None
    window = before["company_late_change_window"][0]
    assert (window["value"], window["marker"]) == ("72.0000", "")
    assert before["company_licences"][0]["licences"][0]["number"] == "SAMPLE-123"
    assert before["company_defaults"][0]["values"] == defaults.snapshot()

    # Later company changes: a new bonding version, markup, timing and a default.
    _company_values_changed = date.today()
    admin = people.admin
    markupbonding.save_bonding(admin, _company_values_changed, "9000000", "9", "", "SAMPLE")
    markupbonding.save_markup(admin, "Overhead", UNIT, _company_values_changed, "Fixed", "5", "S")
    timing.save_setting(admin, TimingKey.LATE_CHANGE, "24", "SAMPLE")
    defaults.change(admin, "Q3", "SAMPLE changed text", "SAMPLE reason")

    assert _values(bid) == before  # the started bid keeps its snapshot (4D.6)
    later = _values(_bid(people, "SAMPLE-B17C2-2"))  # a new bid takes the new values
    assert later["company_bonding"][0]["single_capacity"]["value"] == "9000000.0000"
    assert later["company_late_change_window"][0]["value"] == "24.0000"
    assert later["company_defaults"][0]["values"]["Q3"] == "SAMPLE changed text"
    assert before["company_defaults"][0]["values"]["Q3"] != "SAMPLE changed text"


def test_b17c2a_unknown_company_values_stay_unknown_never_zero(people: People) -> None:
    values = _values(_bid(people, "SAMPLE-B17C2-U"))
    for key in (
        "company_rom_settings",
        "company_markup_bases",
        "company_bonding",
        "company_licences",
        "company_registration",
        "company_certifications",
        "company_cmmc",
    ):
        value, marker, _, as_of = values[key]
        assert (marker, as_of) == ("Unknown", None), key
        assert "0.0000" not in str(value) and "'0'" not in str(value), key
    bonding = values["company_bonding"][0]
    assert bonding["single_capacity"]["value"] is None
    assert bonding["single_capacity"]["marker"] == "Unknown"
    assert values["company_licences"][0]["licences"] == []
    assert values["company_registration"][0]["uei"] is None
    assert values["company_registration"][0]["sam_expires"]["marker"] == "Unknown"
    assert values["company_cmmc"][0]["expires"]["marker"] == "Unknown"
    band = values["company_rom_settings"][0]["bands"]["R1 Quantity-based"]
    assert band["low"]["value"] is None and band["low"]["marker"] == "Unknown"


def test_b17c2a_bid_page_shows_snapshot_values_with_source_and_as_of(people: People) -> None:
    earlier = date.today() - timedelta(days=3)
    _company_values(people, earlier)
    bid = _bid(people, "SAMPLE-B17C2-P")
    client = _client(people.estimator, people.estimator_secret)
    html = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert "Company settings at bid start" in html
    for field in CaptureField.objects.filter(field_key__in=READERS):  # B57a adds 4D.4 rows
        assert field.label in html
    assert markupbonding.BONDING_SOURCE in html and "SAMPLE surety" in html
    assert earlier.isoformat() in html
    assert "Unknown – no certification recorded" in html
    assert "72 hours before the deadline" in html


# --- Records -------------------------------------------------------------------------


def test_b17c2a_capture_fields_seeded_and_rows_refused_when_bad(people: People) -> None:
    company = CaptureField.objects.filter(asked_at="CompanySettings")  # B57a adds 4D.4 rows
    assert set(company.values_list("field_key", flat=True)) == set(READERS)
    assert set(company.values_list("scope", flat=True)) == {"BidVersion"}
    bid = _bid(people, "SAMPLE-B17C2-DB")
    version = BidVersion.objects.get(bid=bid)
    me = people.estimator
    with pytest.raises(IntegrityError), transaction.atomic():
        BidVersion.objects.create(bid=bid, seq=1, reason="Initial", created_by=me)
    with pytest.raises(IntegrityError), transaction.atomic():
        BidVersion.objects.create(bid=bid, seq=2, reason="SAMPLE", created_by=me)
    with pytest.raises(IntegrityError), transaction.atomic():
        BidVersion.objects.create(bid=bid, seq=3, reason="BAFO", status="SAMPLE", created_by=me)
    row = BidCaptureValue.objects.filter(bid=bid).first()
    assert row is not None
    with pytest.raises(IntegrityError), transaction.atomic():
        BidCaptureValue.objects.create(
            bid=bid,
            version=version,
            field_id="company_bonding",
            value_json={},
            provenance="CompanyDefault",
            created_by=me,
        )  # one row per field and version
    with pytest.raises(IntegrityError), transaction.atomic():
        BidCaptureValue.objects.filter(pk=row.pk).update(provenance="SAMPLE")
    with pytest.raises(IntegrityError), transaction.atomic():
        BidCaptureValue.objects.filter(pk=row.pk).update(marker="SAMPLE")
    with pytest.raises(BidDeleteRefused):
        version.delete()
    with pytest.raises(BidDeleteRefused):
        row.delete()
