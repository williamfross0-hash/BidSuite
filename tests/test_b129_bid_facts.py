"""B129: the Bid facts page (design 4D.4 A, 4D.2, 4D.5 G-17; bsbugs BS-042, BS-043).
SAMPLE data only."""

from datetime import UTC, datetime, timedelta

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _accept, _bid
from test_b18a_steps import team as team

from app.core.models import ChangeLog, User
from app.estimating import bidfacts, capture, guide, home, missing, navigation, setaside, steps
from app.estimating.models import Bid, BidRouting, ChangeEvent, StepApproval

pytestmark = pytest.mark.django_db


def _facts_bid(team: Team, bid_no: str) -> Bid:
    return _bid(team, bid_no, due_utc=datetime.now(UTC) + timedelta(days=30))


def _url(bid: Bid) -> str:
    return reverse("bid_facts", args=[bid.bid_id])


def _fact(name: str, value: str, source: str = "SAMPLE SF 1442, block 10") -> dict[str, str]:
    return {"action": "fact", "fact": name, "value": value, "source": source}


def _keys(bid: Bid) -> set[str]:
    return {m.field_key for m in missing.missing_inputs(bid)}


def _titles(user: User) -> str:
    return " / ".join(t.title for t in guide.guide(user, home.my_bids(user)).tasks)


def test_b129_the_contracts_lead_sets_the_set_aside_type(team: Team) -> None:
    """BS-043: G-17 holds on an Unknown set-aside type and its link leads to the form."""
    bid = _facts_bid(team, "SAMPLE-B129-SET")
    BidRouting.objects.filter(bid=bid).update(set_aside_type="Unknown")  # SAMPLE state
    assert setaside.fact_missing(bid)
    lead = _client(team.lead, team.lead_secret)
    assert "Set-aside type is Unknown" not in lead.get(_url(bid)).content.decode()
    assert "set-aside type is Unknown" in lead.get(_url(bid)).content.decode()
    saved = lead.post(_url(bid), _fact("set_aside_type", "None"))
    assert saved.status_code == 302 and saved["Location"] == _url(bid)
    assert setaside.problems(bid) == ([], []) and not setaside.fact_missing(bid)
    change = bidfacts.changes(bid)[0]
    assert (change.old, change.new, change.person) == ("Unknown", "None", team.lead.username)
    assert change.source == "SAMPLE SF 1442, block 10"
    assert "SAMPLE SF 1442, block 10" in lead.get(_url(bid)).content.decode()


def test_b129_a_missing_company_record_is_shown_but_not_a_task(team: Team) -> None:
    """BS-028: with the bid's own facts known, G-17 waits for company records."""
    bid = _facts_bid(team, "SAMPLE-B129-SIZE")
    BidRouting.objects.filter(bid=bid).update(
        set_aside_type="Total small business", naics_code="238220"
    )
    assert not setaside.fact_missing(bid) and setaside.problems(bid)[1]
    html = _client(team.lead, team.lead_secret).get(_url(bid)).content.decode()
    assert "company size status for NAICS 238220 is Unknown" in html
    assert "Ask an Administrator to update them" in html


def test_b129_only_the_contracts_lead_sets_routing_facts(team: Team) -> None:
    bid = _facts_bid(team, "SAMPLE-B129-ROLE")
    before = BidRouting.objects.get(bid=bid).set_aside_type
    member = _client(team.estimator, team.estimator_secret)
    refused = member.post(_url(bid), _fact("set_aside_type", "HUBZone"))
    assert refused.status_code == 400 and bidfacts.LEAD_ONLY in refused.content.decode()
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(_url(bid)).status_code == 403
    assert outsider.post(_url(bid), _fact("set_aside_type", "HUBZone")).status_code == 403
    assert BidRouting.objects.get(bid=bid).set_aside_type == before


def test_b129_refusals_save_nothing(team: Team) -> None:
    bid = _facts_bid(team, "SAMPLE-B129-NO")
    lead = _client(team.lead, team.lead_secret)
    logged = ChangeLog.objects.count()
    for data, words in (
        (_fact("set_aside_type", "HUBZone", " "), "give the source"),
        (_fact("set_aside_type", "Invented"), "Set-aside type:"),
        (_fact("naics_code", " "), "enter the NAICS code"),
        (_fact("funding_source", "Private"), "choose a fact"),
        ({"action": "approve"}, "choose an action"),
    ):
        refused = lead.post(_url(bid), data)
        assert refused.status_code == 400 and words in refused.content.decode(), data
    assert ChangeLog.objects.count() == logged
    bid.status = "SUBMITTED"  # not saved: the status rule alone
    assert "fixed once" in bidfacts.why_not_lead(bid, team.lead)
    assert "fixed once" in bidfacts.why_not_team(bid, team.estimator)


def test_b129_the_evaluated_price_rule_keeps_its_source(team: Team) -> None:
    bid = _facts_bid(team, "SAMPLE-B129-RULE")
    BidRouting.objects.filter(bid=bid).update(evaluated_price_rule="")
    entry = next(m for m in missing.missing_inputs(bid) if m.field_key == "evaluated_price_rule")
    assert entry.owner == "Contracts Lead"
    lead = _client(team.lead, team.lead_secret)
    data = _fact("evaluated_price_rule", "SAMPLE base plus options", "Section M, page 40")
    assert lead.post(_url(bid), data).status_code == 302
    rule = BidRouting.objects.get(bid=bid).evaluated_price_rule
    assert rule == "SAMPLE base plus options (source: Section M, page 40)"
    assert "evaluated_price_rule" not in _keys(bid)


def test_b129_work_in_the_united_states_needs_no_verifier(team: Team) -> None:
    """BS-042: the job can be said to be in the US, and My Bids offers the task until then."""
    bid = _facts_bid(team, "SAMPLE-B129-US")
    for number in (0, 1, 2):
        assert _accept(team, bid, number).ok
    assert {"host_country", "host_country_verifier"} <= _keys(bid)
    assert "Host country" in _titles(team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert f'href="{_url(bid)}#location"' in page
    data = {"action": "location", "where": "home", "source": "SAMPLE Section C, page 3"}
    assert client.post(_url(bid), data).status_code == 302
    assert not {"host_country", "host_country_verifier"} & _keys(bid)
    assert "Host country" not in _titles(team.estimator)


def test_b129_work_abroad_needs_the_country_and_the_verifier(team: Team) -> None:
    bid = _facts_bid(team, "SAMPLE-B129-ABROAD")
    client = _client(team.estimator, team.estimator_secret)
    data = {"action": "location", "where": "abroad", "country": "SAMPLE Country",
            "verifier": "SAMPLE Counsel", "source": "SAMPLE Section C"}  # fmt: skip
    for change, words in (
        ({"where": ""}, "choose where"),
        ({"country": "USA"}, "outside the United States"),
        ({"verifier": " "}, "name who verifies"),
    ):
        refused = client.post(_url(bid), {**data, **change})
        assert refused.status_code == 400 and words in refused.content.decode()
    assert not capture.resolve(bid, "host_country").known
    assert client.post(_url(bid), data).status_code == 302
    assert capture.resolve(bid, "host_country_verifier").value == "SAMPLE Counsel"
    assert not {"host_country", "host_country_verifier"} & _keys(bid)


def test_b129_each_criterion_has_its_source(team: Team) -> None:
    bid = _facts_bid(team, "SAMPLE-B129-CRIT")
    client = _client(team.estimator, team.estimator_secret)

    def post(action: str, text: str, source: str = "") -> int:
        data = {"action": action, "criterion": text, "source": source}
        return client.post(_url(bid), data).status_code

    assert post("criterion", "SAMPLE signed form") == 400
    assert post("criterion", "SAMPLE signed form", "Section L, page 2") == 302
    assert post("criterion", "sample SIGNED form", "Section L, page 2") == 400
    assert post("remove", "SAMPLE signed form") == 400  # never an empty list
    assert post("criterion", "SAMPLE bid (source: odd) bond", "Section L (page 4)") == 302
    assert bidfacts.criteria(bid) == [
        bidfacts.Criterion("SAMPLE signed form", "Section L, page 2"),
        bidfacts.Criterion("SAMPLE bid (source: odd) bond", "Section L (page 4)"),
    ]
    assert "responsiveness_criteria" not in _keys(bid)
    assert post("remove", "SAMPLE signed form") == 302
    assert [c.text for c in bidfacts.criteria(bid)] == ["SAMPLE bid (source: odd) bond"]


def test_b129_the_page_is_in_the_menu(team: Team) -> None:
    bid = _facts_bid(team, "SAMPLE-B129-MENU")
    html = _client(team.estimator, team.estimator_secret).get(_url(bid)).content.decode()
    assert f'<a href="{_url(bid)}" aria-current="page">' in html
    assert navigation.label("bid_facts") == "Bid facts"
    assert html.count('class="primary"') == 1  # 11.2a: one main action, the first missing fact
    assert bidfacts.main_action(bid, team.estimator) == "location"


def test_b129_correcting_eligibility_reopens_step_3(team: Team) -> None:
    """Owner decision 2026-12-26: a corrected set-aside type or NAICS code is checked again."""
    bid = _facts_bid(team, "SAMPLE-B129-REOPEN")
    BidRouting.objects.filter(bid=bid).update(set_aside_type="None", naics_code="238220")
    for number in (0, 1, 2, 3):
        assert _accept(team, bid, number).ok
    lead = _client(team.lead, team.lead_secret)
    assert lead.get(_url(bid)).content.decode().count("Changing this reopens step 3") == 2
    assert lead.post(_url(bid), _fact("subcontracting_plan_required", "No")).status_code == 302
    assert steps.states(bid)[3] == "accepted"  # the other facts reopen nothing
    assert lead.post(_url(bid), _fact("naics_code", "238210")).status_code == 302
    state = steps.states(bid)
    assert state[3] == "reopened" and state[2] == "accepted"
    change = ChangeEvent.objects.get(bid=bid)
    assert (change.trigger, change.steps_reopened) == ("Eligibility change", [3])
    assert change.detail == "NAICS code changed from 238220 to 238210"
    assert not StepApproval.objects.filter(bid=bid, step_id=3, cleared_at__isnull=True).exists()
    page = lead.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert "NAICS code changed from 238220 to 238210" in page  # people see why


def test_b129_entering_an_unknown_value_reopens_nothing(team: Team) -> None:
    bid = _facts_bid(team, "SAMPLE-B129-FIRST")
    BidRouting.objects.filter(bid=bid).update(set_aside_type="Unknown", naics_code="238220")
    lead = _client(team.lead, team.lead_secret)
    assert lead.post(_url(bid), _fact("naics_code", "238210")).status_code == 302
    assert not ChangeEvent.objects.filter(bid=bid).exists()  # step 3 has not started
    for number in (0, 1, 2, 3):
        assert _accept(team, bid, number).ok
    assert lead.post(_url(bid), _fact("set_aside_type", "None")).status_code == 302
    assert steps.states(bid)[3] == "accepted"
