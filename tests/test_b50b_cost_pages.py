"""B50b: cost-proposal entry pages (design 7.5b, 4D.5 G-16, 11.2a). SAMPLE data only.

Each action saves only through app.estimating.costproposal (B50); refusals are listed in
id="errors" with status 400; the certificate is the bid's Authorized Official's alone.
"""

from decimal import Decimal

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b50_cost_proposal import AT_CP3, _check, _cost_bid
from test_b57d_entry_pages import _errors

from app.estimating import costproposal
from app.estimating.acceptance import Outcome
from app.estimating.models import BidAction, BidApproval, CostElement, CostIndirectRate
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _urls(bid_id: object) -> tuple[str, str]:
    return reverse("bid_cost_proposal", args=[bid_id]), reverse("bid_cost_data", args=[bid_id])


def _est(team: Team) -> Client:
    return _client(team.estimator, team.estimator_secret)


def _official(team: Team) -> Client:
    """B17b discards the official's TOTP secret: give the SAMPLE account a new one."""
    Authenticator.objects.filter(user=team.official, type=Authenticator.Type.TOTP).delete()
    secret = generate_totp_secret()
    TOTP.activate(team.official, secret)
    return _client(team.official, secret)


ELEMENTS = (
    ("Direct labor", "SAMPLE Pipefitter 100 h × 50", "5000", "SAMPLE company rate card"),
    ("Direct material", "SAMPLE pipe", "2000", None),
    ("Subcontracts", "SAMPLE insulation", "1000", None),
    ("Other direct costs", "SAMPLE travel", "300", None),
    ("Profit or fee", "SAMPLE profit", "800", None),
)


def test_b50b_cost_proposal_page(team: Team) -> None:
    bid = _cost_bid(team, "SAMPLE-B50B-CP")
    url, data_url = _urls(bid.bid_id)
    est = _est(team)
    page = est.get(url).content.decode()
    assert "Start the cost proposal" in page and "Cost proposal not started" in page
    early = est.post(url, {"action": "element", "element": "Direct material"})
    assert early.status_code == 400 and "Start the cost proposal for the latest" in _errors(
        early.content.decode()
    )

    assert est.post(url, {"action": "start", "cost_type_work": "1"}).status_code == 302
    header = costproposal.proposal(bid)
    assert header is not None and (header.cost_type_work, header.fccm_claimed) == (True, False)

    refused = est.post(url, {"element": "Indirect costs", "description": " ", "amount": "1"})
    errors = _errors(refused.content.decode())
    assert refused.status_code == 400 and "element: one of: Direct labor" in errors
    assert "description: required" in errors
    bad = est.post(url, {"element": "Direct material", "description": "X", "amount": "lots"})
    assert "Amount: enter a number, &quot;Unknown&quot;" in _errors(bad.content.decode())
    assert "lots" in bad.content.decode()  # typed values kept
    assert not CostElement.objects.filter(bid=bid).exists()

    for element, description, amount, source in ELEMENTS:
        post = {
            "element": element,
            "description": description,
            "amount": amount,
            "amount_source": "SAMPLE takeoff",
            "allowability": "Allowable",
            "basis": "SAMPLE",
        }
        if source is not None:
            post |= {"uses_rate": "1", "rate_source": source}
        assert est.post(url, post).status_code == 302
    labor = CostElement.objects.get(bid=bid, element="Direct labor")
    assert labor.rate_source == "SAMPLE company rate card"
    assert CostElement.objects.get(bid=bid, element="Subcontracts").rate_source is None
    amount = getattr(labor, "amount")  # noqa: B009
    assert (amount.value, amount.source_ref) == (Decimal(5000), "SAMPLE takeoff")

    unknown = est.post(
        url,
        {
            "action": "rate",
            "name": "SAMPLE Overhead",
            "rate": "Unknown",
            "base": "5000",
            "base_source": "SAMPLE labor",
        },
    )
    assert unknown.status_code == 302
    page = est.get(url).content.decode()
    assert "Rate Unknown: indirect SAMPLE Overhead" in page.split('id="hold-reasons"')[1]
    assert (
        est.post(url, {"action": "rate", "name": " ", "rate": "15", "base": "1"}).status_code == 400
    )
    est.post(
        url,
        {
            "action": "rate",
            "name": "SAMPLE G&A",
            "rate": "15",
            "base": "5000",
            "rate_source": "SAMPLE forward-pricing basis",
        },
    )
    ga = CostIndirectRate.objects.get(bid=bid, name="SAMPLE G&A")
    assert getattr(ga, "rate").value == Decimal("0.15")  # noqa: B009 (typed as a percent)
    page = est.get(url).content.decode()
    assert "15 %" in page and "SAMPLE forward-pricing basis" in page
    assert 'href="' + data_url + '"' in page

    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(url).status_code == 403 and outsider.get(data_url).status_code == 403


def test_b50b_data_page_and_certificate(team: Team) -> None:
    bid = _cost_bid(team, "SAMPLE-B50B-DATA")
    _, url = _urls(bid.bid_id)
    est = _est(team)
    costproposal.start(bid, by=team.estimator)
    for element, description, amount, source in ELEMENTS:
        costproposal.add_element(
            bid,
            element=element,
            description=description,
            by=team.estimator,
            amount=Tracked(Decimal(amount), Marker.NONE),
            rate_source=source,
        )
    rate = Tracked(Decimal("0.15"), Marker.NONE, source_ref="SAMPLE basis")
    costproposal.add_indirect_rate(
        bid,
        name="SAMPLE Overhead",
        rate=rate,
        base=Tracked(Decimal(5000), Marker.NONE),
        by=team.estimator,
    )
    no, yes = _check(bid, team, "No"), _check(bid, team, "Yes")
    evidence = _file(bid, "SAMPLE certificate.pdf", team.official)

    page = est.get(url).content.decode()
    assert "Data requirement (certified, other or none) not decided" in page
    assert 'id="date-blocked"' in page and 'id="official-blocked"' in page
    refused = est.post(url, {"data_requirement": "Certified", "data_check": str(no.check_id)})
    assert refused.status_code == 400
    assert "does not say certified data applies" in _errors(refused.content.decode())
    missing = est.post(url, {"data_requirement": "Other data", "data_check": ""})
    assert "a regulatory_check of this bid is required" in _errors(missing.content.decode())
    early = est.post(url, {"action": "date", "data_currency_date": "2026-11-01"})
    assert "recorded only when certified data is required" in _errors(early.content.decode())

    saved = est.post(url, {"data_requirement": "Certified", "data_check": str(yes.check_id)})
    assert saved.status_code == 302
    assert costproposal.input_problems(bid) == ["Data-currency date not recorded"]
    future = est.post(url, {"action": "date", "data_currency_date": "2999-01-01"})
    assert "cannot be in the future" in _errors(future.content.decode())
    today = timezone.localdate().isoformat()
    assert est.post(url, {"action": "date", "data_currency_date": today}).status_code == 302
    assert costproposal.input_problems(bid) == []

    # The certificate: disabled for others, refused on POST, recorded by the official.
    page = est.get(url).content.decode()
    assert "Only the bid&#x27;s Authorized Official records the certificate" in page
    assert "Certificate of current cost or pricing data not recorded" in page
    lead = _client(team.lead, team.lead_secret)
    refused = lead.post(url, {"action": "certificate", "file_id": str(evidence.pk)})
    assert refused.status_code == 400
    assert "Authorized Official records the certificate" in _errors(refused.content.decode())
    assert not BidApproval.objects.filter(bid=bid).exists()

    official = _official(team)
    page = official.get(url).content.decode()
    assert 'id="official-blocked"' not in page
    nofile = official.post(url, {"action": "certificate", "file_id": ""})
    assert "evidence file" in _errors(nofile.content.decode())
    signed = official.post(url, {"action": "certificate", "file_id": str(evidence.pk)})
    assert signed.status_code == 302
    record = BidApproval.objects.get(bid=bid)
    assert (record.action, record.evidence_id) == (BidAction.COST_DATA_CERTIFICATE, evidence.pk)
    page = official.get(url).content.decode()
    assert 'id="hold-reasons"' not in page and "SAMPLE certificate.pdf" in page
    assert (
        'id="hold-reasons"'
        not in est.get(reverse("bid_cost_proposal", args=[bid.bid_id])).content.decode()
    )
    done = costproposal.gate(bid)
    assert (done.outcome, done.reasons) == (Outcome.NOT_VERIFIED, (AT_CP3,))


def test_b50b_off_path_disabled_and_links(team: Team) -> None:
    plain = _bid(team, "SAMPLE-B50B-LUMP")
    url, data_url = _urls(plain.bid_id)
    est = _est(team)
    for page_url in (url, data_url):
        page = est.get(page_url).content.decode()
        assert "Only bids whose payment type (Q4) is &quot;Cost proposal&quot;" in page
        assert "<fieldset disabled>" in page
    refused = est.post(url, {"action": "start"})
    assert refused.status_code == 400 and "Cost proposal" in _errors(refused.content.decode())
    assert costproposal.proposal(plain) is None

    bid = _cost_bid(team, "SAMPLE-B50B-LINKS")
    cost_url, cost_data = _urls(bid.bid_id)
    page = est.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    links = page.split('id="cost-links"', 1)[1].split("</p>", 1)[0]
    assert cost_url in links and cost_data in links
    pricing = est.get(reverse("bid_pricing_inputs", args=[bid.bid_id])).content.decode()
    assert "G-16" in pricing and cost_url in pricing.split('id="cost-links"', 1)[1]
