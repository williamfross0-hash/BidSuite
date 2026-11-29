"""B17c1: subcontract and JV bid basics – bid_prime, jv_detail, jv_partner – and their
wizard screen (design 4B bid basics row, 7.4). SAMPLE data only."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import BASICS, ROUTING, People, _client, _start_through_pages, _team

from app.estimating.contracts import (
    BidRole,
    BidStart,
    BidStartRefused,
    FundingSource,
    ProcurementPhase,
    RoutingAnswers,
)
from app.estimating.models import Bid, BidDeleteRefused, BidPrime, JvDetail, JvPartner
from app.estimating.parties import JvEntry, PartnerEntry, PrimeEntry, record_jv, record_primes
from app.estimating.parties import start_parties as start_parties_
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


@pytest.fixture
def people() -> People:
    return People()


def _rows(prefix: str, rows: list[dict[str, str]], total: int | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        f"{prefix}-TOTAL_FORMS": str(total if total is not None else len(rows)),
        f"{prefix}-INITIAL_FORMS": "0",
        f"{prefix}-MIN_NUM_FORMS": "0",
        f"{prefix}-MAX_NUM_FORMS": "1000",
    }
    for i, row in enumerate(rows):
        data |= {f"{prefix}-{i}-{k}": v for k, v in row.items()}
    return data


def _share(row: JvPartner) -> Tracked:
    share: Tracked = getattr(row, "share")  # noqa: B009 (mypy does not see the property)
    return share


def _screen(client: Client, screen: str, data: dict[str, Any]) -> Any:
    return client.post(reverse("bid_start_screen", args=[screen]), data)


def _basics(client: Client, role: str, bid_no: str) -> Any:
    assert client.post(reverse("bid_new"), {"path": "construction"}).status_code == 302
    return _screen(client, "basics", BASICS | {"role": role, "bid_no": bid_no})


def _finish(client: Client, people: People) -> Any:
    assert _screen(client, "routing", ROUTING).status_code == 302
    assert _screen(client, "categories", {"categories": ["FCI"]}).status_code == 302
    return _screen(client, "team", _team(people))


PRIMES = [
    {"prime_name": "SAMPLE Prime One", "scope_offered": "SAMPLE chilled water piping"},
    {"prime_name": "SAMPLE Prime Two", "scope_offered": "SAMPLE chilled water and controls"},
]
JV = {
    "jv_legal_name": "SAMPLE Joint Venture LLC",
    "jv_registration": "",
    "managing_partner": "SAMPLE Partner A",
    "signing_partner": "SAMPLE Partner A",
}
PARTNERS = [
    {"partner": "SAMPLE Partner A", "share": "60", "work_split": "SAMPLE piping"},
    {"partner": "SAMPLE Partner B", "share": "", "risk_split": "SAMPLE pro rata"},
]


# --- Done when ---------------------------------------------------------------------


def test_b17c1_subcontract_and_jv_bids_started_through_the_wizard(people: People) -> None:
    client = _client(people.estimator, people.estimator_secret)

    # Subcontract bid: the Primes screen follows Bid basics; "Add a row" adds one row.
    response = _basics(client, "Subcontractor", "SAMPLE-B17C-SUB")
    assert response["Location"].endswith("/bids/new/parties/")
    page = client.get(reverse("bid_start_screen", args=["parties"]))
    assert "Primes" in page.content.decode() and "Scope offered" in page.content.decode()
    added = _screen(client, "parties", _rows("row", PRIMES[:1]) | {"add_row": "1"})
    assert added["Location"].endswith("/bids/new/parties/")
    assert client.get(added["Location"]).context["form"].rows.total_form_count() == 2
    assert _screen(client, "parties", _rows("row", PRIMES))["Location"].endswith("/routing/")
    response = _finish(client, people)
    sub = Bid.objects.get(bid_no="SAMPLE-B17C-SUB")
    assert response["Location"] == reverse("bid_page", args=[sub.bid_id])
    assert {(p.prime_name, p.scope_offered) for p in sub.primes.all()} == {
        (r["prime_name"], r["scope_offered"]) for r in PRIMES
    }
    assert not JvDetail.objects.filter(bid=sub).exists()
    html = client.get(reverse("bid_page", args=[sub.bid_id])).content.decode()
    assert "SAMPLE Prime Two" in html and "SAMPLE chilled water and controls" in html

    # JV bid: the JV partners screen with the JV detail; a blank share stays Unknown.
    response = _basics(client, "JV", "SAMPLE-B17C-JV")
    assert response["Location"].endswith("/bids/new/parties/")
    assert "JV partners" in client.get(response["Location"]).content.decode()
    assert _screen(client, "parties", JV | _rows("row", PARTNERS)).status_code == 302
    assert _finish(client, people).status_code == 302
    jv_bid = Bid.objects.get(bid_no="SAMPLE-B17C-JV")
    detail = JvDetail.objects.get(bid=jv_bid)
    assert detail.jv_legal_name == JV["jv_legal_name"] and detail.jv_registration == ""
    assert (detail.managing_partner, detail.signing_partner) == ("SAMPLE Partner A",) * 2
    a = JvPartner.objects.get(jv=detail, partner="SAMPLE Partner A")
    b = JvPartner.objects.get(jv=detail, partner="SAMPLE Partner B")
    assert _share(a) == Tracked(Decimal("0.6"), Marker.NONE, source_ref="Bid start")
    assert a.work_split == "SAMPLE piping"
    assert _share(b).marker is Marker.UNKNOWN and _share(b).value is None  # never zero
    assert not jv_bid.primes.exists()
    html = client.get(reverse("bid_page", args=[jv_bid.bid_id])).content.decode()
    assert "60 %" in html and "share Unknown" in html and "registration Unknown" in html


# --- the screen only for Subcontractor and JV bids, and its checks -----------------


def test_prime_bid_has_no_parties_screen(people: People) -> None:
    client = _client(people.estimator, people.estimator_secret)
    assert _basics(client, "Prime", "SAMPLE-B17C-PRIME")["Location"].endswith("/routing/")
    page = client.get(reverse("bid_start_screen", args=["routing"]))
    assert "parties" not in [key for key, _ in page.context["screens"]]
    skipped = client.get(reverse("bid_start_screen", args=["parties"]))
    assert skipped["Location"].endswith("/bids/new/routing/")
    assert _finish(client, people).status_code == 302
    bid = Bid.objects.get(bid_no="SAMPLE-B17C-PRIME")
    assert not bid.primes.exists() and not JvDetail.objects.filter(bid=bid).exists()


def test_parties_screen_refuses_incomplete_rows(people: People) -> None:
    client = _client(people.estimator, people.estimator_secret)
    _basics(client, "Subcontractor", "SAMPLE-B17C-BAD")
    for rows, text in (
        ([], "Enter at least one prime"),
        ([{"prime_name": "SAMPLE Prime", "scope_offered": ""}], "Enter both the prime"),
        ([PRIMES[0], PRIMES[0]], "Enter each prime once"),
    ):
        response = _screen(client, "parties", _rows("row", rows, total=max(len(rows), 1)))
        assert response.status_code == 200 and text in response.content.decode()
    # skipping ahead returns to the unanswered parties screen
    assert client.get(reverse("bid_start_screen", args=["team"]))["Location"].endswith("/parties/")
    _basics(client, "JV", "SAMPLE-B17C-BADJV")
    for data, text in (
        (JV | _rows("row", [PARTNERS[0] | {"share": "0"}]), "more than 0 %"),
        (JV | _rows("row", [PARTNERS[0] | {"share": "101"}]), "at most 100 %"),
        (JV | _rows("row", [{"partner": "", "work_split": "SAMPLE"}]), "partner&#x27;s name"),
        (JV | _rows("row", [PARTNERS[0], PARTNERS[0]]), "Enter each partner once"),
        (JV | {"managing_partner": ""} | _rows("row", PARTNERS), "This field is required"),
    ):
        response = _screen(client, "parties", data)
        assert response.status_code == 200 and text in response.content.decode(), text


# --- service rules -----------------------------------------------------------------


def _start(people: People, role: BidRole, bid_no: str) -> BidStart:
    return BidStart(
        bid_no=bid_no,
        project_id="SAMPLE-P",
        name="SAMPLE bid",
        location="SAMPLE town",
        owner_agency="SAMPLE agency",
        business_unit="SAMPLE-MECH",
        role=role,
        procurement_phase=ProcurementPhase.RFP,
        due_utc=datetime(2027, 4, 1, 18, tzinfo=UTC),
        due_tz="America/New_York",
        routing=RoutingAnswers(FundingSource.PRIVATE, defense_buyer=False, dfars_clauses=False),
    )


def test_rows_only_for_their_role_and_a_refusal_rolls_the_bid_back(people: People) -> None:
    me = str(people.estimator.pk)
    with pytest.raises(BidStartRefused, match="each prime"):
        start_parties_(_start(people, BidRole.SUBCONTRACTOR, "SAMPLE-B17C-R1"), by=me)
    with pytest.raises(BidStartRefused, match="JV detail"):
        start_parties_(_start(people, BidRole.JV, "SAMPLE-B17C-R2"), by=me)
    assert not Bid.objects.filter(bid_no__startswith="SAMPLE-B17C-R").exists()

    prime_bid = _start_through_pages(people)  # a Prime bid from B17b's flow
    with pytest.raises(BidStartRefused, match="Prime bid"):
        record_primes(prime_bid.bid_id, [PrimeEntry(**PRIMES[0])], by=me)
    entry = JvEntry("SAMPLE JV", "SAMPLE A", "SAMPLE A", (PartnerEntry("SAMPLE A"),))
    with pytest.raises(BidStartRefused, match="Prime bid"):
        record_jv(prime_bid.bid_id, entry, by=me)

    bid_id = start_parties_(
        _start(people, BidRole.JV, "SAMPLE-B17C-R3"), by=me, jv=entry, primes=()
    )
    partner = JvPartner.objects.get(jv_id=bid_id)
    assert _share(partner).marker is Marker.UNKNOWN
    with pytest.raises(BidDeleteRefused):
        partner.delete()


def test_database_refuses_bad_rows(people: People) -> None:
    me = str(people.estimator.pk)
    entry = JvEntry("SAMPLE JV", "SAMPLE A", "SAMPLE A", (PartnerEntry("SAMPLE A"),))
    bid_id = start_parties_(_start(people, BidRole.JV, "SAMPLE-B17C-DB"), by=me, jv=entry)
    detail = JvDetail.objects.get(bid_id=bid_id)
    for share in (Tracked(Decimal("1.5"), Marker.NONE), Tracked.known_zero("SAMPLE")):
        row = JvPartner(jv=detail, partner=f"SAMPLE {share.value}", created_by=people.estimator)
        row.share = share  # type: ignore[assignment]
        with pytest.raises(IntegrityError), transaction.atomic():
            row.save(force_insert=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        BidPrime.objects.create(
            bid_id=bid_id, prime_name="", scope_offered="", created_by=people.estimator
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        JvDetail.objects.filter(bid_id=bid_id).update(managing_partner="")
