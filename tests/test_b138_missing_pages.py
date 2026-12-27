"""B138: pages for rules that had none (bsbugs BS-012, BS-023, BS-041; design 6.2, 7.3b, 7.13).
SAMPLE data only."""

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid, _through
from test_b18a_steps import scope_map as scope_map
from test_b18a_steps import step6_stand_in as step6_stand_in
from test_b18a_steps import team as team
from test_b55c2_plug_dialog import _signed
from test_b58a_regulatory import _baseline, _verify
from test_b74a_contract_changes import _awarded

from app.core.items import next_suffixed_id
from app.core.models import Item, ItemOrigin, LegalHold
from app.estimating import home, regulatory, steps
from app.estimating.models import ChangeEvent, ContractChange, EstimateLine

pytestmark = pytest.mark.django_db


def test_b138_an_item_that_is_not_on_the_takeoff(team: Team) -> None:
    """BS-012: options and allowances had to be added as takeoff lines to be estimated."""
    bid = _bid(team, "SAMPLE-B138-1")
    client = _client(team.estimator, team.estimator_secret)
    grid = reverse("bid_grid", args=[bid.bid_id, "estimate"])
    assert "Add an item that is not on the takeoff" in client.get(grid).content.decode()
    post = reverse("bid_price_tools", args=[bid.bid_id])
    data = {"action": "item", "prefix": "ctrl", "description": "SAMPLE option: graphics"}
    form = client.post(post, data, follow=True).content.decode()
    item = Item.objects.get(bid_id=bid.bid_id)
    assert (item.item_id, item.origin) == ("CTRL-0001-EST", ItemOrigin.EST)
    assert 'value="CTRL-0001-EST"' in form and "SAMPLE option: graphics" in form
    row = {"item_id": item.item_id, "quantity_source": "Calculated", "calc_qty": "1",
           "calc_unit": "EA", "calc_basis": "SAMPLE count"}  # fmt: skip
    assert client.post(reverse("bid_grid_new", args=[bid.bid_id, "estimate"]), row).status_code in (
        302,
    )
    assert EstimateLine.objects.get(bid=bid).item_id == item.item_id
    # the number is never given twice, whatever the suffix
    assert next_suffixed_id(bid.bid_id, "CTRL", "-PUR") == "CTRL-0002-PUR"
    said = client.post(post, data | {"prefix": "A-B"}, follow=True).content.decode()
    assert "letters and digits only" in said


def test_b138_step_7_goes_back_from_the_inbox(team: Team, scope_map: None) -> None:
    """BS-023 (AT-E7): the reviewer who disagrees with the price has a button for it."""
    bid = _bid(team, "SAMPLE-B138-2")
    _through(team, bid, 6)
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    client = _signed(team.reviewer)
    url = reverse("approvals")
    assert "Return to steps 4–6" in client.get(url).content.decode()
    key = next(i.key for i in home.inbox(team.reviewer) if i.bid == bid)
    refused = client.post(url, {"item": key, "action": "return", "return_reason": " "})
    assert refused.status_code == 400 and "give the reason" in refused.content.decode()
    data = {"item": key, "action": "return", "return_reason": "SAMPLE variance not explained"}
    assert client.post(url, data).status_code == 302
    state = steps.states(bid)
    assert state[7] == "failed" and [state[n] for n in (4, 5, 6)] == ["reopened"] * 3
    assert ChangeEvent.objects.get(bid=bid).detail == "SAMPLE variance not explained"
    with pytest.raises(home.InboxRefused, match="not waiting"):
        home.send_back(team.reviewer, key, reason="again")


def test_b138_contract_changes_page(team: Team) -> None:
    """BS-041 (7.13, AT-CC1 rules): record a change, its deadline and its status."""
    open_bid = _bid(team, "SAMPLE-B138-3")
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_contract_changes", args=[open_bid.bid_id])).content.decode()
    assert "Opens when the award is recorded" in page and "<fieldset disabled>" in page

    bid = _awarded(team, "SAMPLE-B138-4")
    _baseline(bid, team)
    check = _verify(regulatory.add_check(bid, "Clause", "SAMPLE 52.000-9", by=team.lead), team)
    url = reverse("bid_contract_changes", args=[bid.bid_id])
    data = {"action": "record", "source": "Modification", "owner": str(team.estimator.pk),
            "description": "SAMPLE adds scope", "due": "2027-03-01T15:00"}  # fmt: skip
    refused = client.post(url, data)
    assert refused.status_code == 400 and "regulatory_check" in refused.content.decode()
    assert "SAMPLE adds scope" in refused.content.decode()  # what was typed is kept
    assert client.post(url, data | {"check": str(check.pk)}).status_code == 302
    change = ContractChange.objects.get(bid=bid)
    assert change.notice_due is not None
    assert "2027-03-01" in client.get(url).content.decode()

    status = {"action": "status", "change": change.change_no, "status": "Disputed or claim",
              "reason": "SAMPLE claim"}  # fmt: skip
    assert client.post(url, status).status_code == 400  # Contracts Lead only
    lead = _client(team.lead, team.lead_secret)
    assert lead.post(url, status).status_code == 302
    assert LegalHold.objects.filter(bid_ref=str(bid.bid_id)).exists()
    assert 'id="legal-hold"' in client.get(url).content.decode()
