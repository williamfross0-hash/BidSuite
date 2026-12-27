"""B134: plain labels, readable money, a payment type that is chosen, and a warning on a percent
typed as a whole number (design 11.2a, 7.5; bsbugs BS-004, BS-008, BS-019, BS-026).
SAMPLE data only."""

import re
from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b24_reconcile import _bid_with_estimate

from app.core.templatetags.ui import dollars, money
from app.estimating import navigation, pricing, wizard
from app.estimating.models import BidRouting

pytestmark = pytest.mark.django_db


def test_b134_money_reads_as_money() -> None:
    """BS-004: "$250000.0000" and "$10000000" were hard to read."""
    assert dollars(Decimal("250000.0000")) == "$250,000.00"
    assert dollars(Decimal(10000000)) == "$10,000,000.00"
    assert money(None) == "Unknown"


def test_b134_the_wizard_says_no_codes(team: Team) -> None:
    """BS-019: every choice reads in plain words; the stored value is unchanged."""
    codes = re.compile(r"^[A-Z][a-z]+[A-Z0-9]\w*$")  # SealedBid, DirectFederal, Phase1
    for form in (wizard.BasicsForm(), wizard.RoutingForm()):
        for name, field in form.fields.items():
            if name == "business_unit":
                continue
            for _value, words in getattr(field, "choices", ()):
                assert not codes.match(str(words)), f"{name}: {words}"
        labels = [f.label for f in form.fields.values()]
        assert len(set(labels)) == len(labels)
    assert ("SealedBid", "Sealed bid (IFB)") in wizard.BasicsForm.base_fields[
        "procurement_phase"
    ].choices  # type: ignore[attr-defined]


def test_b134_every_release_input_has_its_own_name(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B134-REL")
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_release_inputs", args=[bid.bid_id])).content.decode()
    boxes = re.findall(r'<input name="\w+_source"[^>]*>', page)
    assert len(boxes) >= 6 and all('aria-label="Source of: ' in b for b in boxes)
    assert 'list="time-zones"' in page and '<datalist id="time-zones">' in page


def test_b134_the_payment_type_can_be_corrected_after_bid_start(team: Team) -> None:
    """BS-008: free text from an earlier version selects no price rule; the Contracts Lead
    picks a listed type on Bid facts, and G-4's link leads there until then."""
    bid = _bid(team, "SAMPLE-B134-PAY")
    BidRouting.objects.filter(bid=bid).update(q4_payment="SAMPLE firm price, monthly payments")
    assert navigation.payment_unknown(bid)
    url = reverse("bid_facts", args=[bid.bid_id])
    lead = _client(team.lead, team.lead_secret)
    data = {"action": "fact", "fact": "q4_payment", "source": "SAMPLE Section B, page 1"}
    assert lead.post(url, {**data, "value": "SAMPLE free text"}).status_code == 400
    choice = pricing.payment_types()[0]
    assert lead.post(url, {**data, "value": choice}).status_code == 302
    assert BidRouting.objects.get(bid=bid).q4_payment == choice
    assert not navigation.payment_unknown(bid)
    copied = wizard.RoutingForm(initial={"q4_payment": "SAMPLE firm price, monthly payments"})
    assert copied.initial["q4_payment"] == ""  # chosen again, not carried over as text


def test_b134_a_percent_typed_as_a_whole_number_is_flagged(team: Team) -> None:
    """BS-026: 12 for 12 % was taken as 1,200 % without a word."""
    bid = _bid_with_estimate(team, "SAMPLE-B134-PCT")
    client = _client(team.estimator, team.estimator_secret)
    new = reverse("bid_grid_new", args=[bid.bid_id, "markups"])
    assert "enter 12 % as 0.12" in client.get(new).content.decode()
    row = {"markup_id": "M-90", "category": "Fee", "basis": "% of Cost",
           "rate": "12", "base_amount": "1000"}  # fmt: skip
    assert client.post(new, row).status_code == 302
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "markups"])).content.decode()
    assert "means 1,200 %" in page and "enter 0.12" in page
    edit = reverse("bid_grid_row", args=[bid.bid_id, "markups", "M-90"])
    assert client.post(edit, row | {"rate": "0.12"}).status_code == 302
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "markups"])).content.decode()
    assert "means 1,200 %" not in page
