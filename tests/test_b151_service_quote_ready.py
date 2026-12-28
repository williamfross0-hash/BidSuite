"""B151: a service quote's team and READY status (BS-074, BS-075)."""

import pytest
from django.urls import reverse
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b33c1_release import UNIT, _priced, _ready_but_review, _record, team  # noqa: F401

from app.core.access import grant_designation
from app.core.contracts import Designation
from app.estimating import evaluation
from app.estimating.models import Bid, BidTeamMember
from app.servicequote.models import RecordKind
from app.servicequote.pages import TEAM_FIELDS, StartForm

pytestmark = pytest.mark.django_db


def test_b151_start_form_offers_every_team_role() -> None:
    fields = StartForm().fields
    assert all(name in fields for name, _ in TEAM_FIELDS)
    assert {"contracts_lead", "authorized_official"} <= set(fields)


def test_b151_quote_holds_are_quote_checks_not_construction_steps(team: Team) -> None:  # noqa: F811
    bid = _priced(team, "SAMPLE-B151")
    evidence = _ready_but_review(bid, team)
    held = [h.text for h in evaluation.evaluate(bid).hold_reasons]
    assert any(t.startswith("Step 0") for t in held)
    assert not any(t.startswith(("Step 1", "Release check", "G-4")) for t in held)
    assert any("Second review" in t for t in held)
    _record(bid, RecordKind.SECOND_REVIEW, team.reviewer, evidence_file=evidence)
    assert not any("Second review" in h.text for h in evaluation.evaluate(bid).hold_reasons)


def test_b151_a_quote_starts_from_the_page_with_a_full_team(team: Team) -> None:  # noqa: F811
    lead, _ = _account("b151-contracts")
    official, _ = _account("b151-official")
    grant_designation(team.admin, lead, Designation.CONTRACTS_LEAD)
    grant_designation(team.admin, official, Designation.AUTHORIZED_OFFICIAL)
    client = _client(team.estimator, team.estimator_secret)
    form = {
        "bid_no": "SAMPLE-B151-PG", "name": "SAMPLE clean", "customer": "SAMPLE Customer",
        "business_unit": UNIT, "funding_source": "Private",
        "due": "2027-01-15 14:00", "due_tz": "America/New_York",
        "second_reviewer": str(team.reviewer.pk), "pricing_approver": str(team.pricing.pk),
        "contracts_lead": str(lead.pk), "authorized_official": str(official.pk),
        "compliance_officer": str(team.compliance.pk), "bid_manager": str(team.manager.pk),
    }  # fmt: skip
    response = client.post(reverse("service_quote_new"), form)
    assert response.status_code == 302, response.content.decode()[:800]
    bid = Bid.objects.get(bid_no="SAMPLE-B151-PG")
    assert BidTeamMember.objects.filter(bid=bid, user=lead).exists()
    holds = " ".join(h.text for h in evaluation.evaluate(bid).hold_reasons)
    assert "needs a Compliance Officer" not in holds and "needs a Bid Manager" not in holds
