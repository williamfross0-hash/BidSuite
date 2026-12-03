"""B59d1: entry pages for pricing inputs and a new bid version (design 4D.4 B, 7.5a,
4D.5 G-4 and G-11, 7.4 bid_version, 11.2a). SAMPLE data only.

Each page saves only through its service (pricingterms.record_term, versions.new_version);
refusals are listed in id="errors" with status 400; only the bid team may act.
"""

from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b21a_markups import _priced_bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b57d_entry_pages import _errors
from test_b59a_pricing_inputs import _payment, _record

from app.estimating import pricingterms, release
from app.estimating.models import BidVersion, PricingTerm
from app.rules.contracts import Marker

LUMP = "Lump sum / FFP"
TM = "T&M / labor-hour"


def _url(name: str, bid_id: object) -> str:
    return reverse(name, args=[bid_id])


@pytest.mark.django_db
def test_b59d_pricing_inputs_page_saves_through_record_term(team: Team) -> None:
    bid = _priced_bid(team, "SAMPLE-B59D-LUMP")
    _payment(bid, LUMP)
    url = _url("bid_pricing_inputs", bid.bid_id)
    estimator = _client(team.estimator, team.estimator_secret)
    page = estimator.get(url).content.decode()
    assert "Lump sum / FFP" in page and "Escalation bearer" in page and "escalation.basis" in page
    assert "Escalation bearer: Unknown" in page  # the missing reason beside the field
    assert "Save the pricing inputs" in page and 'id="blocked"' not in page
    assert any(r.startswith("Escalation bearer") for r in pricingterms.problems(bid))

    # Refusals: a bearer outside the 4D.4 B list (from record_term) and nothing is saved,
    # not even the valid basis posted with it (all or nothing).
    refused = estimator.post(url, {
        "text__escalation.bearer__0": "Buyer",
        "text__escalation.basis__0": "SAMPLE clause H.7",
        "source__escalation.basis__0": "SAMPLE RFP p. 4",
    })  # fmt: skip
    assert refused.status_code == 400
    assert "one of Company, Owner, Shared, Unknown" in _errors(refused.content.decode())
    assert "SAMPLE clause H.7" in refused.content.decode()  # typed values kept on the page
    assert not PricingTerm.objects.filter(bid=bid).exists()

    saved = estimator.post(url, {
        "text__escalation.bearer__0": "Owner",
        "source__escalation.bearer__0": "SAMPLE RFP p. 4",
        "text__escalation.basis__0": "SAMPLE clause H.7",
    })  # fmt: skip
    assert saved.status_code == 302
    rows = {r.field_key: r for r in pricingterms.terms(bid, LUMP)}
    assert rows["escalation.bearer"].text_value == "Owner"
    assert rows["escalation.bearer"].source_ref == "SAMPLE RFP p. 4"
    assert pricingterms.problems(bid) == []  # G-4 clears
    # A blank field keeps what is recorded; a new source updates only the source.
    estimator.post(url, {"source__escalation.basis__0": "SAMPLE RFP p. 5"})
    basis = {r.field_key: r for r in pricingterms.terms(bid, LUMP)}["escalation.basis"]
    assert (basis.text_value, basis.source_ref) == ("SAMPLE clause H.7", "SAMPLE RFP p. 5")

    # Only the bid team opens the page.
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(url).status_code == 403
    assert outsider.post(url, {"text__escalation.bearer__0": "Company"}).status_code == 403


@pytest.mark.django_db
def test_b59d_pricing_inputs_per_entry_rows_and_amounts(team: Team) -> None:
    bid = _priced_bid(team, "SAMPLE-B59D-TM")
    _payment(bid, TM)
    url = _url("bid_pricing_inputs", bid.bid_id)
    estimator = _client(team.estimator, team.estimator_secret)
    page = estimator.get(url).content.decode()
    assert "Loaded rate schedule: Unknown" in page
    assert 'name="entry__tm.rate_schedule__new0"' in page

    bad = estimator.post(url, {
        "entry__tm.rate_schedule__new0": "SAMPLE Pipefitter",
        "value__tm.rate_schedule__new0": "eighty",
        "value__tm.ceiling__0": "Known zero:",
    })  # fmt: skip
    assert bad.status_code == 400
    listed = _errors(bad.content.decode())
    assert "Loaded rate schedule – SAMPLE Pipefitter: enter a number" in listed
    assert "T&amp;M ceiling: a reason is required" in listed
    assert not PricingTerm.objects.filter(bid=bid).exists()

    ok = estimator.post(url, {
        "entry__tm.rate_schedule__new0": "SAMPLE Pipefitter",
        "value__tm.rate_schedule__new0": "80",
        "source__tm.rate_schedule__new0": "SAMPLE rate schedule B-1",
        "value__tm.material_handling_pct__0": "10",
        "source__tm.material_handling_pct__0": "SAMPLE clause B.3",
        "value__tm.ceiling__0": "Not applicable: SAMPLE contract states no ceiling",
    })  # fmt: skip
    assert ok.status_code == 302, _errors(ok.content.decode())
    rows = {r.field_key: r for r in pricingterms.terms(bid, TM)}
    rate = getattr(rows["tm.rate_schedule|SAMPLE Pipefitter"], "value")  # noqa: B009
    assert rate.value == Decimal(80) and rate.source_ref == "SAMPLE rate schedule B-1"
    assert getattr(rows["tm.material_handling_pct"], "value").value == Decimal("0.1")  # noqa: B009
    assert getattr(rows["tm.ceiling"], "value").marker is Marker.NOT_APPLICABLE  # noqa: B009
    assert pricingterms.missing_inputs(bid) == []
    page = estimator.get(url).content.decode()
    assert "<strong>SAMPLE Pipefitter</strong>" in page and "10 %" in page


@pytest.mark.django_db
def test_b59d_pricing_inputs_disabled_without_a_payment_type(team: Team) -> None:
    bid = _priced_bid(team, "SAMPLE-B59D-NOQ4")  # SAMPLE bids have no Q4
    url = _url("bid_pricing_inputs", bid.bid_id)
    estimator = _client(team.estimator, team.estimator_secret)
    page = estimator.get(url).content.decode()
    assert "<fieldset disabled>" in page and pricingterms.PAYMENT_UNKNOWN in page
    refused = estimator.post(url, {"text__escalation.bearer__0": "Owner"})
    assert refused.status_code == 400
    assert pricingterms.PAYMENT_UNKNOWN in _errors(refused.content.decode())


@pytest.mark.django_db
def test_b59d_new_version_page_copies_forward(team: Team) -> None:
    bid = _priced_bid(team, "SAMPLE-B59D-VER")
    _payment(bid, LUMP)
    _record(bid, team, LUMP, [("escalation.bearer", {"text": "Owner"}),
                              ("escalation.basis", {"text": "SAMPLE clause H.7"})])  # fmt: skip
    url = _url("bid_new_version", bid.bid_id)
    estimator = _client(team.estimator, team.estimator_secret)
    page = estimator.get(url).content.decode()
    assert "Current version: <strong>1</strong>" in page and "Best and final offer" in page
    assert 'value="Initial"' not in page

    refused = estimator.post(url, {"reason": "Initial", "detail": "SAMPLE"})
    assert refused.status_code == 400
    assert "other than Initial" in _errors(refused.content.decode())
    blank = estimator.post(url, {"reason": "BAFO", "detail": " "})
    assert "describe why" in _errors(blank.content.decode())
    assert BidVersion.objects.filter(bid=bid).count() == 1

    made = estimator.post(url, {"reason": "BAFO", "detail": "SAMPLE BAFO request"})
    assert made.status_code == 200
    body = made.content.decode()
    new = release.latest_version(bid)
    assert new is not None and (new.seq, new.reason) == (2, "BAFO")
    assert "Version 2 created" in body
    assert "<code>pricing_terms</code></td><td>2</td>" in body  # the copied rows per table
    assert 'id="reopened">Steps reopened: 6, 7' in body
    assert len(pricingterms.terms(bid, LUMP, new)) == 2 and pricingterms.problems(bid) == []

    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.post(url, {"reason": "BAFO", "detail": "SAMPLE"}).status_code == 403
    assert BidVersion.objects.filter(bid=bid).count() == 2


@pytest.mark.django_db
def test_b59d_bid_page_links(team: Team) -> None:
    bid = _priced_bid(team, "SAMPLE-B59D-LINK")
    page = (
        _client(team.estimator, team.estimator_secret)
        .get(reverse("bid_page", args=[bid.bid_id]))
        .content.decode()
    )
    assert _url("bid_pricing_inputs", bid.bid_id) in page
    assert _url("bid_new_version", bid.bid_id) in page
