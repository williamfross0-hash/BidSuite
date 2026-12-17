"""Block B70b: teaming and confidentiality agreements (design 7.14; AT-TM1). SAMPLE data only."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from test_b17b_wizard import _client
from test_b17c1_parties import _start
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401 (fixture)
from test_b43_vendors_quotes import _started

from app.core.contracts import Designation
from app.estimating import rawdata, teaming
from app.estimating.contracts import BidRole, TeamAssignment
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, BidDeleteRefused, BidPrime, TeamingAgreement
from app.estimating.parties import JvEntry, PartnerEntry, PrimeEntry, start_parties
from app.purchasing.vendors import add_vendor
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked, TrackedDate

pytestmark = pytest.mark.django_db


def today() -> date:
    """The date now, read per call (a run may cross midnight UTC)."""
    return timezone.localdate()


TA, NDA = "Teaming agreement", "NDA"


def _day(days: int) -> TrackedDate:
    return TrackedDate(today() + timedelta(days=days), Marker.NONE, source_ref="SAMPLE agreement")


def _pct(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE, source_ref="SAMPLE teaming agreement §3")


def _party_bid(team: Team, no: str, role: BidRole) -> Bid:  # noqa: F811
    """A Subcontractor bid (prime SAMPLE Prime Co) or a JV bid (partner SAMPLE JV Partner)
    with the B18a bid team."""
    members = (
        TeamAssignment(str(team.reviewer.pk), Designation.SECOND_REVIEWER),
        TeamAssignment(str(team.pricing.pk), Designation.PRICING_APPROVER),
        TeamAssignment(str(team.official.pk), Designation.AUTHORIZED_OFFICIAL),
        TeamAssignment(str(team.lead.pk)),
        TeamAssignment(str(team.manager.pk)),
    )
    base = replace(_start(team, role, no), team=members)
    primes = (PrimeEntry("SAMPLE Prime Co", "SAMPLE mechanical scope"),)
    jv = JvEntry("SAMPLE JV", "SAMPLE JV Partner", "SAMPLE JV Partner",
                 (PartnerEntry("SAMPLE JV Partner"),))  # fmt: skip
    bid_id = start_parties(
        base, by=str(team.estimator.pk),
        primes=primes if role is BidRole.SUBCONTRACTOR else (),
        jv=jv if role is BidRole.JV else None,
    )  # fmt: skip
    return Bid.objects.get(bid_id=bid_id)


def test_at_tm1_teaming_record(team: Team) -> None:  # noqa: F811
    """AT-TM1: a partner's workshare from its teaming record enters the LOS share (read with
    Unknown kept, for B71); an agreement that expires while the bid is open is flagged."""
    bid = _party_bid(team, "SAMPLE-B70B-001", BidRole.SUBCONTRACTOR)
    by = team.estimator
    prime = BidPrime.objects.get(bid=bid)
    signed = _file(bid, "SAMPLE signed teaming agreement.pdf", by)
    ta = teaming.record_agreement(
        bid, by=by, partner_name="SAMPLE Prime Co", partner_role="Prime", agreement_type=TA,
        exclusive="Yes", exclusivity_scope="SAMPLE mechanical scope only",
        workshare=_pct("0.40"), effective=_day(-30), expiry=_day(60),
        signatory="SAMPLE Signer", evidence_id=signed.pk, bid_prime_id=str(prime.pk),
    )  # fmt: skip
    nda = teaming.record_agreement(
        bid, by=by, partner_name="SAMPLE Supplier", partner_role="Supplier",
        agreement_type=NDA, effective=_day(-90), expiry=_day(-1),
    )  # fmt: skip

    shares = {w.partner_name: w for w in teaming.workshares(bid)}
    assert shares["SAMPLE Prime Co"].share.value == Decimal("0.40")
    assert shares["SAMPLE Prime Co"].share.source_ref == "SAMPLE teaming agreement §3"
    unknown = shares["SAMPLE Supplier"].share  # not entered: Unknown, never zero
    assert unknown.marker is Marker.UNKNOWN and unknown.value is None
    assert shares["SAMPLE Supplier"].agreement_type == NDA

    flags = teaming.expired(bid)
    assert [f.record_id for f in flags] == [nda.pk]
    assert flags[0].text == (
        f"NDA with SAMPLE Supplier expired on {(today() - timedelta(days=1)).isoformat()} "
        "while the bid is open"
    )
    page = _client(by, team.estimator_secret).get(f"/bids/{bid.bid_id}/").content.decode()
    assert "Teaming and confidentiality agreements" in page and "Expired:" in page
    assert "NDA with SAMPLE Supplier expired on" in page

    # Renewing the agreement clears the flag; an updated record keeps its ID.
    teaming.record_agreement(
        bid, by=by, record_id=nda.pk, partner_name="SAMPLE Supplier", partner_role="Supplier",
        agreement_type=NDA, effective=_day(-90), expiry=_day(365),
    )  # fmt: skip
    assert teaming.expired(bid) == ()
    # Unknown expiry is never treated as current or as expired: it is listed as Unknown.
    teaming.record_agreement(bid, by=by, record_id=nda.pk, partner_name="SAMPLE Supplier",
                             partner_role="Supplier", agreement_type=NDA)  # fmt: skip
    assert teaming.expired(bid) == ()
    assert teaming.expiry_unknown(bid) == ("NDA with SAMPLE Supplier",)

    # A closed bid shows no flag.
    teaming.record_agreement(bid, by=by, record_id=ta.pk, partner_name="SAMPLE Prime Co",
                             partner_role="Prime", agreement_type=TA, workshare=_pct("0.40"),
                             expiry=_day(-5), bid_prime_id=str(prime.pk))  # fmt: skip
    assert len(teaming.expired(bid)) == 1
    Bid.objects.filter(pk=bid.pk).update(status=BidStatus.NOT_AWARDED)
    bid.refresh_from_db()
    assert teaming.expired(bid) == ()

    # The 7.9a Bid Header teaming line carries the agreements.
    line = rawdata._teaming(bid)
    assert "Teaming agreement with SAMPLE Prime Co (Prime): workshare 40 %" in str(line)
    assert "NDA with SAMPLE Supplier (Supplier): workshare Unknown, expires Unknown" in str(line)


def test_b70b_links_to_jv_and_vendors(team: Team) -> None:  # noqa: F811
    jv_bid = _party_bid(team, "SAMPLE-B70B-002", BidRole.JV)
    by = team.estimator
    row = teaming.record_agreement(
        jv_bid, by=by, partner_name="SAMPLE JV Partner", partner_role="Prime",
        agreement_type=TA, jv_partner="SAMPLE JV Partner",
        workshare=Tracked.not_applicable("SAMPLE: NDA-only partner"),
    )  # fmt: skip
    assert row.jv_partner == "SAMPLE JV Partner"
    assert teaming.workshares(jv_bid)[0].share.marker is Marker.NOT_APPLICABLE
    with pytest.raises(GridInputError) as e:
        teaming.record_agreement(jv_bid, by=by, partner_name="SAMPLE X", partner_role="Prime",
                                 agreement_type=TA, jv_partner="SAMPLE Not A Partner")  # fmt: skip
    assert set(e.value.errors) == {"jv_partner"}

    bought, _item, by_id = _started(team, "SAMPLE-B70B-003")
    vendor = add_vendor(bought.bid_id, "SAMPLE Vendor LLC", by=by_id)
    linked = teaming.record_agreement(
        bought, by=by, partner_name="SAMPLE Vendor LLC", partner_role="Supplier",
        agreement_type="Exclusivity letter", vendor_id=vendor.vendor_id, exclusive="No",
    )  # fmt: skip
    assert linked.vendor_id == vendor.vendor_id
    with pytest.raises(GridInputError) as e:
        teaming.record_agreement(jv_bid, by=by, partner_name="SAMPLE Vendor LLC",
                                 partner_role="Supplier", agreement_type=NDA,
                                 vendor_id=vendor.vendor_id)  # fmt: skip
    assert set(e.value.errors) == {"vendor_id"}  # a vendor of another bid


def test_b70b_refusals(team: Team) -> None:  # noqa: F811
    bid = _party_bid(team, "SAMPLE-B70B-004", BidRole.SUBCONTRACTOR)
    other = _party_bid(team, "SAMPLE-B70B-005", BidRole.SUBCONTRACTOR)
    by = team.estimator
    foreign_file = _file(other, "SAMPLE other bid file.pdf", by)
    foreign_prime = BidPrime.objects.get(bid=other)
    with pytest.raises(GridInputError) as e:
        teaming.record_agreement(
            bid, by=by, partner_name=" ", partner_role="Partner", agreement_type="MOU",
            exclusive="Maybe", workshare=_pct("1.5"), effective=_day(10), expiry=_day(1),
            evidence_id=foreign_file.pk, bid_prime_id=str(foreign_prime.pk),
        )  # fmt: skip
    assert set(e.value.errors) == {
        "partner_name", "partner_role", "agreement_type", "exclusive", "workshare", "expiry",
        "evidence_id", "bid_prime_id",
    }  # fmt: skip
    with pytest.raises(GridInputError, match="Known zero"):
        teaming.record_agreement(bid, by=by, partner_name="SAMPLE A", partner_role="Prime",
                                 agreement_type=TA, workshare=_pct("0"))  # fmt: skip
    with pytest.raises(GridInputError, match="only the bid team"):
        teaming.record_agreement(bid, by=team.admin, partner_name="SAMPLE A",
                                 partner_role="Prime", agreement_type=TA)  # fmt: skip
    zero = teaming.record_agreement(
        bid, by=by, partner_name="SAMPLE A", partner_role="Prime", agreement_type=NDA,
        workshare=Tracked.known_zero("SAMPLE: confidentiality only, no work"),
    )  # fmt: skip
    assert teaming.workshares(bid)[0].share.marker is Marker.KNOWN_ZERO
    with pytest.raises(BidDeleteRefused):
        zero.delete()
    with pytest.raises(IntegrityError), transaction.atomic():
        TeamingAgreement.objects.filter(pk=zero.pk).update(agreement_type="MOU")
    with pytest.raises(IntegrityError), transaction.atomic():
        TeamingAgreement.objects.filter(pk=zero.pk).update(workshare_value=Decimal("2"))
