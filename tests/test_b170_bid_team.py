"""B170 (BS-103): the Bid Manager changes a bid's team after it starts. SAMPLE data only."""

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from test_b18a_steps import Team, _bid
from test_b21a_markups import team as team
from test_b55c2_plug_dialog import _signed

from app.core.contracts import Designation
from app.core.models import ChangeLog, User
from app.estimating import home, search
from app.estimating.bids import DbBidTeam
from app.estimating.models import Bid, BidTeamMember

pytestmark = pytest.mark.django_db
REVIEWER = Designation.SECOND_REVIEWER.value


def _url(bid: Bid) -> str:
    return reverse("bid_team", args=[bid.bid_id])


def _post(client: Client, bid: Bid, action: str, person: User, role: str = "",
          reason: str = "SAMPLE staffing change") -> tuple[int, str]:  # fmt: skip
    data = {"action": action, "person": str(person.pk), "role": role, "reason": reason}
    response = client.post(_url(bid), data)
    return response.status_code, response.content.decode()


def _on(bid: Bid, person: User) -> bool:
    return DbBidTeam().is_on_team(str(person.pk), str(bid.bid_id))


def test_b170_add_then_remove_opens_and_closes_the_bid(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B170-1")
    outsider, manager = _signed(team.outsider), _signed(team.manager)
    page = reverse("bid_page", args=[bid.bid_id])
    assert outsider.get(page).status_code == 403

    assert _post(manager, bid, "add", team.outsider)[0] == 302
    assert outsider.get(page).status_code == 200
    assert bid in home._bids_for(team.outsider) and bid in search.bids_for(team.outsider)

    assert _post(manager, bid, "remove", team.outsider)[0] == 302
    assert outsider.get(page).status_code == 403 and not _on(bid, team.outsider)
    assert bid not in home._bids_for(team.outsider)
    assert bid not in search.bids_for(team.outsider)
    row = BidTeamMember.everyone.get(bid=bid, user=team.outsider)  # kept, not deleted
    assert row.removed_by == team.manager and row.removed_reason == "SAMPLE staffing change"
    assert ChangeLog.objects.filter(reason="SAMPLE staffing change").exists()

    assert _post(manager, bid, "add", team.outsider)[0] == 302  # may come back
    assert _on(bid, team.outsider)


def test_b170_only_the_bid_manager_and_only_with_a_reason(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B170-2")
    for person in (team.estimator, team.lead, team.pricing):
        client = _signed(person)
        assert "<fieldset disabled>" in client.get(_url(bid)).content.decode()
        status, body = _post(client, bid, "add", team.outsider)
        assert status == 400 and "only the Bid Manager" in body
        assert _post(client, bid, "remove", team.reviewer)[0] == 400
    assert _signed(team.outsider).get(_url(bid)).status_code == 403
    manager = _signed(team.manager)
    status, body = _post(manager, bid, "add", team.outsider, reason="  ")
    assert status == 400 and "give the reason" in body
    assert not _on(bid, team.outsider) and _on(bid, team.reviewer)


def test_b170_the_bid_start_rules_still_hold(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B170-3")
    manager = _signed(team.manager)
    cases = (
        ("add", team.outsider, REVIEWER, "does not hold"),
        ("add", team.outsider, "Bid Manager", "choose a role"),
        ("add", team.reviewer, REVIEWER, "already on the team"),
        ("add", team.admin, "", "active User account"),
        ("remove", team.estimator, "", "started the bid"),
        ("remove", team.manager, "", "cannot remove yourself"),
        ("remove", team.outsider, "", "not on the team"),
    )
    for action, person, role, words in cases:
        status, body = _post(manager, bid, action, person, role)
        assert status == 400 and words in body, words


def test_b170_a_second_reviewer_may_not_be_the_starter(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B170-4")
    status, body = _post(_signed(team.manager), bid, "add", team.estimator, REVIEWER)
    assert status == 400 and "must differ" in body


def test_b170_the_database_refuses_a_removal_without_a_reason(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B170-5")
    row = BidTeamMember.objects.get(bid=bid, user=team.lead)
    row.removed_at = row.created_at
    with pytest.raises(IntegrityError), transaction.atomic():
        row.save()
