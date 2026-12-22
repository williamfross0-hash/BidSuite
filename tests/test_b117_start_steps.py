"""B117: "Start this step" on the bid page (design 7.3b, 7.9, 11.2a; bsbugs BS-006).
SAMPLE data only."""

import re

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _accept, _bid
from test_b18a_steps import team as team  # noqa: F401  (pytest fixture)

from app.core.access import grant_designation
from app.core.contracts import Designation
from app.core.models import BidFile
from app.estimating import steps
from app.estimating.models import Bid, ChangeTrigger

pytestmark = pytest.mark.django_db


def _row(html: str, number: int) -> str:
    """The bid page's row for one step."""
    found = re.search(rf'<li id="step-{number}" .*?</li>', html, re.S)
    assert found is not None
    return found.group(0)


def _url(bid: Bid, number: int) -> str:
    return reverse("bid_start_step", args=[bid.bid_id, number])


def test_b117_start_accept_and_the_next_step_through_the_pages(team: Team) -> None:  # noqa: F811
    """Start on the bid page, accept in the Approvals inbox, then the next step opens."""
    bid = _bid(team, "SAMPLE-B117-A")
    page = reverse("bid_page", args=[bid.bid_id])
    estimator = _client(team.estimator, team.estimator_secret)
    html = estimator.get(page).content.decode()
    assert "Start this step" in _row(html, 0) and "disabled" not in _row(html, 0)
    assert "disabled" in _row(html, 1) and "Starts once step 0 is accepted." in _row(html, 1)
    assert "step 1 is accepted with the decision Bid" in _row(html, 2)
    assert "a scope assignment names who performs it" in _row(html, 5)

    started = estimator.post(_url(bid, 0))
    assert started.status_code == 302 and started["Location"] == f"{page}#step-0"
    row = _row(estimator.get(page).content.decode(), 0)
    assert "Start this step" not in row and "Approvals inbox of the Compliance Officer" in row

    evidence = BidFile.objects.create(
        bid_ref=str(bid.bid_id), name="SAMPLE-data-approval.pdf", revision=1,
        sha256="0" * 64, size=10, uploaded_by=str(team.lead.pk), path=f"{bid.bid_id}/x",
    )  # fmt: skip
    grant_designation(team.admin, team.lead, Designation.COMPLIANCE_OFFICER)
    officer = _client(team.lead, team.lead_secret)
    row = _row(officer.get(page).content.decode(), 0)
    assert "Accept it in your Approvals inbox" in row and reverse("approvals") in row
    item = {"item": f"{bid.bid_id}:step:0", "evidence": str(evidence.file_id)}
    assert officer.post(reverse("approvals"), item).status_code == 302
    assert steps.states(bid)[0] == "accepted"
    html = estimator.get(page).content.decode()
    assert "Start this step" not in _row(html, 0) and "disabled" not in _row(html, 1)


def test_b117_a_start_before_its_conditions_is_refused_with_the_reason(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B117-B")
    estimator = _client(team.estimator, team.estimator_secret)
    early = estimator.post(_url(bid, 1))
    text = early.content.decode()
    assert early.status_code == 400 and 'role="alert"' in text
    assert "Step 1 was not started. Starts once step 0 is accepted." in text
    assert steps.states(bid)[1] == "not_started"
    assert estimator.post(_url(bid, 0)).status_code == 302
    again = estimator.post(_url(bid, 0))
    assert again.status_code == 400 and b"already in progress" in again.content
    assert estimator.post(_url(bid, 99)).status_code == 400


def test_b117_only_the_bid_team_starts_steps(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B117-C")
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.post(_url(bid, 0)).status_code == 403
    admin = _client(team.admin, team.admin_secret)
    assert admin.post(_url(bid, 0)).status_code == 403
    estimator = _client(team.estimator, team.estimator_secret)
    assert estimator.get(_url(bid, 0)).status_code == 405  # a link never starts a step
    assert steps.states(bid)[0] == "not_started"
    assert steps.start_offers(bid, str(team.outsider.pk))[0] == "Only the bid team starts steps."


def test_b117_a_reopened_step_is_started_again(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B117-D")
    for number in (0, 1, 2):
        assert _accept(team, bid, number).ok
    me = str(team.estimator.pk)
    assert set(steps.start_offers(bid, me)) == set(range(3, 11))
    steps.record_change(bid.bid_id, ChangeTrigger.ADDENDUM, by=me, detail="SAMPLE addendum")
    estimator = _client(team.estimator, team.estimator_secret)
    html = estimator.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert 'data-state="reopened"' in _row(html, 2) and "disabled" not in _row(html, 2)
    assert estimator.post(_url(bid, 2)).status_code == 302
    assert steps.states(bid)[2] == "in_progress"


def test_b117_every_start_condition_has_plain_words() -> None:
    from app.estimating.models import StepDefinition

    entries = [e for d in StepDefinition.objects.all() for e in d.start_after]
    assert entries
    for entry in entries:
        words = steps._words(entry)
        assert ":" not in words and "_" not in words
