"""B120: a price above the Pricing Approver's tier needs two approvals in turn (design 5.4,
4D.2 3, 7.3b; bsbugs BS-025, owner decision 2026-12-22). SAMPLE data only."""

from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _ok, scope_map, step6_stand_in, team  # noqa: F401
from test_b97_price_tier import BM, PA, _company_tiers, _to_review

from app.core.models import BidFile
from app.estimating import home, pricetier, steps
from app.estimating.models import Bid, ChangeTrigger, StepApproval
from app.estimating.steps import StepRefused
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("scope_map")]


def _at(monkeypatch: pytest.MonkeyPatch, price: str) -> None:
    """The SAMPLE bid's price; the bid page still works out its own T6 totals."""
    monkeypatch.setattr(pricetier, "_price", lambda b: Tracked(Decimal(price), Marker.NONE))


def _ready(team: Team, monkeypatch: pytest.MonkeyPatch, no: str) -> Bid:  # noqa: F811
    """A SAMPLE bid priced in the Bid Manager's tier, waiting for the price approval."""
    _company_tiers(team, PA, BM)
    bid = _to_review(team, no)
    assert isinstance(bid, Bid)
    _at(monkeypatch, "5000")
    return bid


def _actions(bid: Bid) -> list[tuple[str, str, Decimal | None]]:
    rows = StepApproval.objects.filter(bid=bid, step_id=7, cleared_at=None).order_by("created_at")
    return [(r.action, r.designation, r.price_seen) for r in rows if r.action != "Second review"]


def _manager(bid: Bid, team: Team) -> object:  # noqa: F811
    """The team member who holds Bid Manager on the bid and is not the Pricing Approver."""
    people = [getattr(team, n) for n in ("estimator", "lead", "reviewer", "manager", "coordinator")
              if hasattr(team, n)]  # fmt: skip
    return next(p for p in people if steps._may_act(bid, str(p.pk), BM))


def test_b120_both_approve_in_turn(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    bid = _ready(team, monkeypatch, "SAMPLE-B120-1")
    manager = _manager(bid, team)
    with pytest.raises(StepRefused, match="needs the Pricing Approver designation"):
        steps.approve_price(bid.bid_id, _ok(manager, BM))  # type: ignore[arg-type]

    assert steps.approve_price(bid.bid_id, _ok(team.pricing, PA)).ok
    assert steps.states(bid)[7] == "awaiting_approval"  # one approval is not price approval
    assert not steps._met(bid, steps.PRICE_APPROVED)
    assert home.waiting_steps(bid, team.pricing) == set()
    assert home.waiting_steps(bid, manager) == {7}  # type: ignore[arg-type]

    assert steps.approve_price(bid.bid_id, _ok(manager, BM)).ok  # type: ignore[arg-type]
    assert steps.states(bid)[7] == "accepted" and steps._met(bid, steps.PRICE_APPROVED)
    price = Decimal("5000.00")
    assert _actions(bid) == [
        ("Price approval, first of two", PA, price),
        ("Price approval", BM, price),
    ]


def test_b120_a_changed_price_goes_back_to_the_first_approver(
    team: Team,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bid = _ready(team, monkeypatch, "SAMPLE-B120-2")
    manager = _manager(bid, team)
    steps.approve_price(bid.bid_id, _ok(team.pricing, PA))
    _at(monkeypatch, "5000.01")
    assert steps.second_price_approver(bid) == ""
    with pytest.raises(StepRefused, match="needs the Pricing Approver designation"):
        steps.approve_price(bid.bid_id, _ok(manager, BM))  # type: ignore[arg-type]
    steps.approve_price(bid.bid_id, _ok(team.pricing, PA))
    assert steps.approve_price(bid.bid_id, _ok(manager, BM)).ok  # type: ignore[arg-type]
    # 7.3 "Any change to the approved price" clears both approvals.
    steps.record_change(
        bid.bid_id, ChangeTrigger.PRICE_CHANGE, by=str(team.estimator.pk), detail="SAMPLE"
    )
    assert _actions(bid) == [] and not steps._met(bid, steps.PRICE_APPROVED)


def test_b120_through_the_inbox_and_bid_page(
    team: Team,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bid = _ready(team, monkeypatch, "SAMPLE-B120-3")
    manager = _manager(bid, team)
    file = BidFile.objects.create(
        bid_ref=str(bid.bid_id), name="SAMPLE-approval.pdf", revision=1, sha256="0" * 64,
        size=10, uploaded_by=str(team.pricing.pk), path=f"{bid.bid_id}/x",
    )  # fmt: skip
    key = next(i.key for i in home.inbox(team.pricing) if i.bid == bid)
    home.approve(team.pricing, key, evidence=str(file.file_id))
    html = _client(team.estimator, team.estimator_secret).get(
        reverse("bid_page", args=[bid.bid_id])
    )
    if manager != team.estimator:
        assert "Approvals inbox of the Bid Manager" in html.content.decode()
    item = next(i for i in home.inbox(manager) if i.bid == bid)  # type: ignore[arg-type]
    assert item.title == "Approve the price (second of two approvals)" and item.designation == BM
    home.approve(manager, item.key, evidence=str(file.file_id))  # type: ignore[arg-type]
    assert steps.states(bid)[7] == "accepted"


def test_b120_refused_when_nobody_holds_the_tier(
    team: Team,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bid = _ready(team, monkeypatch, "SAMPLE-B120-4")
    monkeypatch.setattr(pricetier, "required", lambda b: ("Quality Reviewer", ""))
    with pytest.raises(StepRefused, match="nobody holds Quality Reviewer on this bid"):
        steps.approve_price(bid.bid_id, _ok(team.pricing, PA))
    assert _actions(bid) == []
