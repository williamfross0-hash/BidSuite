"""B124: the award setup page and "Start Purchasing" (design 7.12, 9.1, 4D.5 G-14; bsbugs
BS-040). SAMPLE data only; the rules themselves are tested in B49a."""

import pytest
from django.test import Client
from django.urls import reverse
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b42a_purchasing import _takeoff
from test_b49a_award import _award_doc, _awarded
from test_b55c2_plug_dialog import _signed

from app.estimating import award
from app.estimating.models import AwardDifference, Bid
from app.purchasing.models import PurchasingWorkbook

pytestmark = pytest.mark.django_db


def _post(client: Client, url: str, **data: str) -> int:
    return client.post(url, data).status_code


def test_b124_award_to_purchasing_through_the_pages(team: Team) -> None:
    """AT-A1 through the pages: document, contract, a price difference with both approvals,
    a bond, terms, acceptance, then Purchasing starts."""
    bid = _awarded(team, "SAMPLE-B124-1")
    _takeoff(bid, team)
    doc = _award_doc(bid, team)
    url = reverse("bid_award_setup", args=[bid.bid_id])
    packages = reverse("bid_packages", args=[bid.bid_id])
    estimator, manager = _signed(team.estimator), _signed(team.manager)
    lead, pricing = _signed(team.lead), _signed(team.pricing)
    assert f'href="{url}"' in estimator.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    html = estimator.get(packages).content.decode()
    assert "Purchasing waits for:" in html and "Award document not linked" in html
    assert _post(estimator, packages, action="start") == 400

    assert _post(estimator, url, action="document", doc_id=doc) == 302
    contract = {"contract_number": "SAMPLE-C-1", "contract_type": "SAMPLE firm fixed",
                "contract_start": "2027-02-01", "contract_start_source": "D-900 p.2",
                "contract_completion": "2027-09-30", "ld_rate": "250.00",
                "ld_rate_source": "D-900 p.7", "ld_rate_basis": "per calendar day"}  # fmt: skip
    assert _post(estimator, url, action="contract", **contract) == 302
    html = estimator.get(url).content.decode()
    assert "2027-02-01 – D-900 p.2" in html and "2027-09-30 (Not verified)" in html
    assert "250 per calendar day" in html and "Only the Contracts Lead" in html

    difference = {"area": "Price", "submitted": "SAMPLE 1,000.00", "awarded": "SAMPLE 950.00",
                  "owner": str(team.estimator.pk)}  # fmt: skip
    assert _post(estimator, url, action="difference", **difference) == 302
    bond = {"kind": "Performance bond", "form": "SF 25", "due": "2027-02-11"}
    assert _post(estimator, url, action="obligation", **bond) == 302
    assert "2027-02-11 (Not verified)" in estimator.get(url).content.decode()

    assert "Approve as" not in estimator.get(url).content.decode()
    assert _post(lead, url, action="terms") == 302
    assert "Differences not approved: 1" in manager.get(url).content.decode()
    assert _post(manager, url, action="accept") == 400
    for client, who in ((manager, "Bid Manager"), (pricing, "Pricing Approver")):
        assert f"Approve as {who}" in client.get(url).content.decode()
        assert _post(client, url, action="approve", diff_no="1", designation=who) == 302
    assert _post(manager, url, action="accept") == 302
    assert award.state(bid).accepted
    html = estimator.get(url).content.decode()
    assert "Purchasing can start." in html and "later changes are contract changes" in html

    assert "Purchasing waits for:" not in estimator.get(packages).content.decode()
    assert _post(estimator, packages, action="start") == 302
    assert PurchasingWorkbook.objects.filter(bid=bid).exists()
    assert "Purchasing has started" in estimator.get(packages).content.decode()


def test_b124_refusals_save_nothing(team: Team) -> None:
    bid = _awarded(team, "SAMPLE-B124-2")
    url = reverse("bid_award_setup", args=[bid.bid_id])
    client = _signed(team.estimator)
    for data, words in (
        ({"action": "document", "doc_id": "D-404"}, "document register"),
        ({"action": "contract", "contract_start": "SAMPLE"}, "enter a date"),
        ({"action": "contract", "ld_rate": "-5"}, "above 0"),
        ({"action": "difference", "area": "Scope", "submitted": "a", "awarded": "b"}, "owner"),
        ({"action": "approve", "diff_no": "x", "designation": "Bid Manager"}, "no difference 0"),
        ({"action": "terms"}, "Contracts Lead"),
        ({"action": "SAMPLE"}, "choose an action"),
    ):
        refused = client.post(url, data)
        text = refused.content.decode()
        assert refused.status_code == 400 and 'id="errors"' in text and words in text, data
    assert not AwardDifference.objects.filter(bid=bid).exists()
    setup = award.setup_of(bid)
    assert setup is not None and setup.contract_number == ""
    assert _signed(team.outsider).get(url).status_code == 403


def test_b124_before_the_award(team: Team) -> None:
    from test_b18a_steps import _bid  # noqa: PLC0415 (a plain SAMPLE bid)

    bid: Bid = _bid(team, "SAMPLE-B124-3")
    html = _signed(team.estimator).get(reverse("bid_award_setup", args=[bid.bid_id]))
    assert "Not awarded yet." in html.content.decode()
    packages = _signed(team.estimator).get(reverse("bid_packages", args=[bid.bid_id]))
    assert "The bid is not awarded yet" in packages.content.decode()
