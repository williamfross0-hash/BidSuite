"""B17b: bid-start wizard pages and the bid-type confirmation page (design 4B bid-start
rows, 4D.4 A, 1A, 11.2a; AT-G2, AT-E28). SAMPLE data only."""

import time
from datetime import date
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from test_b11a_signin import _account, _full_sign_in

from app.core.access import grant_designation
from app.core.companysettings import SettingRefused, add_unit, switch_work_type
from app.core.contracts import Designation, Role
from app.core.models import CompanyRole, User, WorkType
from app.core.roledefaults import save_role_default
from app.estimating.models import Bid

pytestmark = pytest.mark.django_db

BASICS = {
    "bid_no": "SAMPLE-B17B-001",
    "project_id": "SAMPLE-P7",
    "name": "SAMPLE boiler room piping",
    "location": "SAMPLE town",
    "owner_agency": "SAMPLE agency",
    "business_unit": "SAMPLE-MECH",
    "role": "Prime",
    "procurement_phase": "RFP",
    "price_required": "default",
    "due_date": "2027-04-01",
    "due_time": "14:00",
    "due_tz": "America/New_York",
}
ROUTING = {
    "funding_source": "DirectFederal",
    "defense_buyer": "on",
    "q1_buyer": "SAMPLE defense agency",
    "q4_payment": "Firm fixed price",
    "naics_code": "238220",
    "set_aside_type": "None",
    "subcontracting_plan_required": "No",
}


class People:
    """SAMPLE accounts, each with (user, authenticator secret)."""

    def __init__(self) -> None:
        self.admin, self.admin_secret = _account("b17b-admin", role=Role.ADMINISTRATOR)
        self.estimator, self.estimator_secret = _account("b17b-estimator")
        self.reviewer, _ = _account("b17b-reviewer")
        self.pricing, _ = _account("b17b-pricing")
        self.official, _ = _account("b17b-official")
        self.lead, self.lead_secret = _account("b17b-contracts")
        self.outsider, self.outsider_secret = _account("b17b-outsider")
        for user, designation in (
            (self.estimator, Designation.SECOND_REVIEWER),
            (self.reviewer, Designation.SECOND_REVIEWER),
            (self.pricing, Designation.PRICING_APPROVER),
            (self.official, Designation.AUTHORIZED_OFFICIAL),
            (self.lead, Designation.CONTRACTS_LEAD),
        ):
            grant_designation(self.admin, user, designation)
        add_unit(self.admin, "SAMPLE-MECH", "SAMPLE unit", "SAMPLE town", "SM", "SAMPLE setup")
        today = date.today()
        for role, users in (
            (CompanyRole.SECOND_REVIEWER, [self.estimator, self.reviewer]),
            (CompanyRole.AUTHORIZED_OFFICIAL, [self.official]),
            (CompanyRole.CONTRACTS_LEAD, [self.lead]),
        ):
            save_role_default(self.admin, role, None, today, [str(u.pk) for u in users], "SAMPLE")


@pytest.fixture
def people() -> People:
    return People()


def _client(user: User, secret: str | None) -> Client:
    """A fully signed-in client. Waits for a fresh 30-second step first, so the code is
    not checked in the next step (B17a handoff: TOTP test flake)."""
    if 30 - time.time() % 30 < 3:
        time.sleep(3)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return client


def _wizard_to_team(client: Client) -> None:
    assert client.post(reverse("bid_new"), {"path": "construction"})["Location"].endswith(
        "/bids/new/basics/"
    )
    assert client.post(reverse("bid_start_screen", args=["basics"]), BASICS).status_code == 302
    assert client.post(reverse("bid_start_screen", args=["routing"]), ROUTING).status_code == 302
    response = client.post(
        reverse("bid_start_screen", args=["categories"]), {"categories": ["FCI"]}
    )
    assert response["Location"].endswith("/bids/new/team/")


def _team(people: People, **changes: Any) -> dict[str, Any]:
    return {
        "second_reviewer": str(people.reviewer.pk),
        "pricing_approver": str(people.pricing.pk),
        "authorized_official": str(people.official.pk),
        "members": [str(people.lead.pk)],
    } | changes


def _start_through_pages(people: People) -> Bid:
    client = _client(people.estimator, people.estimator_secret)
    _wizard_to_team(client)
    response = client.post(reverse("bid_start_screen", args=["team"]), _team(people))
    assert response.status_code == 302
    return Bid.objects.get(bid_no=BASICS["bid_no"])


# --- Done when ---------------------------------------------------------------------


def test_b17b_new_bid_through_the_wizard_with_team_categories_and_confirmed_type(
    people: People,
) -> None:
    client = _client(people.estimator, people.estimator_secret)
    _wizard_to_team(client)
    team_page = client.get(reverse("bid_start_screen", args=["team"]))
    html = team_page.content.decode()
    assert "Defense" in html  # derived bid type shown (defense buyer)
    assert people.lead.get_username() in html  # Contracts Lead from the role default
    form = team_page.context["form"]
    assert form.initial["second_reviewer"] == str(people.reviewer.pk)  # not the preparer
    assert form.initial["authorized_official"] == str(people.official.pk)
    response = client.post(reverse("bid_start_screen", args=["team"]), _team(people))
    bid = Bid.objects.get(bid_no=BASICS["bid_no"])
    assert response["Location"] == reverse("bid_page", args=[bid.bid_id])
    assert bid.bid_type == "Defense" and bid.bid_type_confirmed_at is None
    assert bid.due_tz == "America/New_York" and bid.due_utc.hour == 18  # 14:00 EDT
    assert {(m.user_id, m.designation) for m in bid.team.all()} == {
        (people.estimator.pk, ""),
        (people.reviewer.pk, "Second Reviewer"),
        (people.pricing.pk, "Pricing Approver"),
        (people.official.pk, "Authorized Official"),
        (people.lead.pk, ""),
    }
    assert [c.category for c in bid.categories.all()] == ["FCI"]
    assert "proposed, not confirmed" in client.get(response["Location"]).content.decode()

    lead = _client(people.lead, people.lead_secret)
    confirmed = lead.post(reverse("bid_type", args=[bid.bid_id]), {"bid_type": "Defense"})
    assert confirmed.status_code == 302
    bid.refresh_from_db()
    assert bid.bid_type == "Defense" and bid.bid_type_confirmed_by_id == people.lead.pk


def test_at_e28_bid_type(people: People) -> None:
    """AT-E28 through the pages: confirmation by the Contracts Lead only; a change from the
    derived value needs a reason. (Reopening step 3 and the release checks: B18, T12.)"""
    bid = _start_through_pages(people)
    url = reverse("bid_type", args=[bid.bid_id])
    estimator = _client(people.estimator, people.estimator_secret)
    page = estimator.get(url).content.decode()
    assert "disabled" in page and "Only the Contracts Lead confirms the bid type." in page
    assert estimator.post(url, {"bid_type": "Defense"}).status_code == 403
    lead = _client(people.lead, people.lead_secret)
    refused = lead.post(url, {"bid_type": "Federal"})
    assert refused.status_code == 400 and "needs a reason" in refused.content.decode()
    bid.refresh_from_db()
    assert bid.bid_type == "Defense" and bid.bid_type_confirmed_at is None
    assert lead.post(url, {"bid_type": "Federal", "reason": "SAMPLE: no DFARS"}).status_code == 302
    bid.refresh_from_db()
    assert (bid.bid_type, bid.bid_type_reason) == ("Federal", "SAMPLE: no DFARS")
    assert (
        "Changed from Defense: SAMPLE: no DFARS"
        in lead.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    )


def test_at_g2_work_types(people: People) -> None:
    """AT-G2: with one work type on, the wizard offers only that path. TODO(design): the
    other path's templates, AI tasks and forms are hidden by their own later blocks."""
    client = _client(people.estimator, people.estimator_secret)
    both = client.get(reverse("bid_new")).content.decode()
    assert 'value="construction"' in both and 'value="service"' in both

    switch_work_type(people.admin, WorkType.SERVICE, False, "SAMPLE: construction only")
    only_construction = client.get(reverse("bid_new")).content.decode()
    assert (
        'value="construction"' in only_construction and 'value="service"' not in only_construction
    )
    assert "7.11" not in client.post(reverse("bid_new"), {"path": "service"}).content.decode()

    switch_work_type(people.admin, WorkType.SERVICE, True, "SAMPLE: both")
    switch_work_type(people.admin, WorkType.CONSTRUCTION, False, "SAMPLE: service only")
    only_service = client.get(reverse("bid_new")).content.decode()
    assert 'value="service"' in only_service and 'value="construction"' not in only_service
    assert client.post(reverse("bid_new"), {"path": "construction"}).status_code == 200
    assert client.get(reverse("bid_start_screen", args=["basics"]))["Location"] == reverse(
        "bid_new"
    )
    service = client.post(reverse("bid_new"), {"path": "service"})  # B33c2: the start page
    assert service.status_code == 302 and service["Location"] == reverse("service_quote_new")
    with pytest.raises(SettingRefused):  # turning it on needs an Administrator
        switch_work_type(people.estimator, WorkType.CONSTRUCTION, True, "SAMPLE")


# --- access and validation ---------------------------------------------------------


def test_bid_pages_need_sign_in_and_refuse_administrators_and_outsiders(people: People) -> None:
    bid = _start_through_pages(people)
    page = reverse("bid_page", args=[bid.bid_id])
    assert Client().get(reverse("bid_new"))["Location"].startswith(reverse("account_login"))
    assert Client().get(page)["Location"].startswith(reverse("account_login"))
    admin = _client(people.admin, people.admin_secret)
    assert admin.get(reverse("bid_new")).status_code == 403
    assert admin.get(page).status_code == 403
    outsider = _client(people.outsider, people.outsider_secret)
    assert outsider.get(page).status_code == 403
    assert outsider.get(reverse("bid_type", args=[bid.bid_id])).status_code == 403
    assert (
        outsider.get(reverse("bid_page", args=["00000000-0000-0000-0000-000000000000"])).status_code
        == 404
    )


def test_wizard_validation_and_order(people: People) -> None:
    client = _client(people.estimator, people.estimator_secret)
    client.post(reverse("bid_new"), {"path": "construction"})
    skipped = client.get(reverse("bid_start_screen", args=["team"]))
    assert skipped["Location"] == reverse("bid_start_screen", args=["basics"])
    bad = client.post(
        reverse("bid_start_screen", args=["basics"]), BASICS | {"due_tz": "Mars/Base"}
    )
    assert bad.status_code == 200 and "America/New_York or Europe/London" in bad.content.decode()
    unknown_unit = client.post(
        reverse("bid_start_screen", args=["basics"]), BASICS | {"business_unit": "NOT-A-UNIT"}
    )
    assert (
        unknown_unit.status_code == 200 and "business_unit" in unknown_unit.context["form"].errors
    )
    client.post(reverse("bid_start_screen", args=["basics"]), BASICS)
    client.post(reverse("bid_start_screen", args=["routing"]), ROUTING)
    neither = client.post(reverse("bid_start_screen", args=["categories"]), {})
    assert "None of these" in neither.content.decode() and neither.status_code == 200
    client.post(reverse("bid_start_screen", args=["categories"]), {"none_apply": "on"})
    me = client.post(
        reverse("bid_start_screen", args=["team"]),
        _team(people, second_reviewer=str(people.estimator.pk)),
    )
    assert me.status_code == 200 and "someone other than you" in me.content.decode()
    assert not Bid.objects.exists()
    client.post(reverse("bid_start_screen", args=["team"]), _team(people))
    bid = Bid.objects.get()
    assert not bid.categories.exists() and bid.bid_type == "Defense"
