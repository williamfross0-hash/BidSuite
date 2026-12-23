"""B125: the prime contract closeout page (design 7.12a, 11.6; bsbugs BS-040). SAMPLE data
only; the rules themselves are tested in B74a."""

import pytest
from django.test import Client
from django.urls import reverse
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: PLC0414
from test_b19a_grids import _file
from test_b26a_workbook import _req
from test_b55c2_plug_dialog import _signed
from test_b74a_contract_changes import _awarded, _check

from app.core.models import RetentionClock
from app.estimating.models import Bid, PrimeCloseout

pytestmark = pytest.mark.django_db


def _url(bid: Bid) -> str:
    return reverse("bid_contract_closeout", args=[bid.bid_id])


def _html(client: Client, bid: Bid) -> str:
    return client.get(_url(bid)).content.decode()


def test_b125_closeout_through_the_page(team: Team) -> None:
    """AT-A3 through the page: checklist, final payment with its period, approval."""
    bid = _awarded(team, "SAMPLE-B125-1")
    _req(bid, team, "R-001")
    check = _check(bid, team)
    lead, url = _signed(team.lead), _url(bid)
    assert f'href="{url}"' in lead.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert "the clock has not started" in _html(lead, bid)
    assert "Only the Contracts Lead" in _html(_signed(team.estimator), bid)

    assert lead.post(url, {"action": "open", "req_ids": ["R-001"]}).status_code == 302
    assert lead.post(url, {"action": "row", "label": "SAMPLE as-builts"}).status_code == 302
    html = _html(lead, bid)
    assert "row 2 is open: SAMPLE as-builts" in html and "R-001" in html
    assert lead.post(url, {"action": "approve"}).status_code == 400
    for number, result, reason in (("1", "Passed", ""), ("2", "Not applicable", "SAMPLE")):
        data = {"action": "mark", "row_no": number, "result": result, "reason": reason}
        assert lead.post(url, data).status_code == 302

    paid = str(_file(bid, "SAMPLE-final-payment.pdf", team.lead).file_id)
    data = {"action": "payment", "paid_on": "2027-06-30", "evidence": paid, "years": "3",
            "check": str(check.pk)}  # fmt: skip
    assert lead.post(url, data).status_code == 302
    assert RetentionClock.objects.get(bid_ref=str(bid.bid_id)).regulatory_years == 3
    assert "Records are kept until 2052-06-30" in _html(lead, bid)
    assert lead.post(url, {"action": "approve"}).status_code == 302
    assert "Closed out." in _html(lead, bid)


def test_b125_refusals_save_nothing(team: Team) -> None:
    bid = _awarded(team, "SAMPLE-B125-2")
    lead, url = _signed(team.lead), _url(bid)
    assert _signed(team.estimator).post(url, {"action": "open"}).status_code == 400
    assert not PrimeCloseout.objects.filter(bid=bid).exists()
    assert lead.post(url, {"action": "open"}).status_code == 302
    paid = str(_file(bid, "SAMPLE-final-payment.pdf", team.lead).file_id)
    pay = {"action": "payment", "paid_on": "2027-06-30", "evidence": paid}
    for data, words in (
        ({"action": "row", "label": " "}, "describe the checklist row"),
        ({"action": "mark", "row_no": "9", "result": "Passed"}, "choose a checklist row"),
        (pay | {"paid_on": ""}, "enter the final payment date"),
        (pay | {"evidence": ""}, "evidence file"),
        (pay | {"years": "3"}, "together with its verified regulatory check"),
        (pay | {"years": "three"}, "whole number of years"),
        ({"action": "SAMPLE"}, "choose an action"),
    ):
        refused = lead.post(url, data)
        assert refused.status_code == 400 and words in refused.content.decode(), data
    assert not RetentionClock.objects.exists()
    assert _signed(team.outsider).get(url).status_code == 403


def test_b125_only_an_awarded_contract(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B125-3")
    lead = _signed(team.lead)
    assert "Only an awarded contract is closed out" in _html(lead, bid)
    assert lead.post(_url(bid), {"action": "open"}).status_code == 400
