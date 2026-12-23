"""B97: step 7 price approval follows the bid's approval threshold tiers (design 5.4, 4D.2 3,
4D.3). SAMPLE data only."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_b18a_steps import Team, _bid, _ok, _through, scope_map, step6_stand_in, team  # noqa: F401

from app.core import thresholds
from app.core.access import grant_designation
from app.core.contracts import Designation
from app.estimating import markups, pricetier, steps
from app.estimating.steps import StepRefused
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
UNIT, PA, BM = "SAMPLE-MECH", "Pricing Approver", "Bid Manager"


def _company_tiers(team: Team, first: str, second: str) -> None:  # noqa: F811
    data = {"lower_1": "0", "upper_1": "1000", "approver_1": first,
            "lower_2": "1000", "upper_2": "", "approver_2": second}  # fmt: skip
    asked = thresholds.request_tiers(team.admin, UNIT, thresholds.tiers_from_form(data), "SAMPLE")
    thresholds.approve(team.compliance, asked.pk)


def _price(monkeypatch: pytest.MonkeyPatch, price: Tracked) -> None:
    """The SAMPLE bid's T6 price (markups.price_summary is B26's, tested there)."""
    monkeypatch.setattr(markups, "price_summary", lambda b: SimpleNamespace(price=price))


def _to_review(team: Team, bid_no: str) -> object:  # noqa: F811
    bid = _bid(team, bid_no)
    _through(team, bid, 6)
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    steps.record_review(bid.bid_id, _ok(team.reviewer, "Second Reviewer"))
    return bid


@pytest.mark.usefixtures("scope_map")
def test_price_approval_needs_the_tier_designation(
    team: Team,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _company_tiers(team, PA, BM)  # 0-1000 the Pricing Approver, 1000 and up the Bid Manager
    bid = _to_review(team, "SAMPLE-B97-1")
    _price(monkeypatch, Tracked(Decimal("999.99"), Marker.NONE))
    assert pricetier.required(bid) == (PA, "")  # type: ignore[arg-type]
    _price(monkeypatch, Tracked(Decimal("1000"), Marker.NONE))  # a bound is inside the tier
    assert pricetier.required(bid) == (BM, "")  # type: ignore[arg-type]
    # B120: without the tier's designation it is only the first of two approvals.
    assert steps.approve_price(bid.bid_id, _ok(team.pricing, PA)).ok  # type: ignore[attr-defined]
    assert steps.states(bid)[7] == "awaiting_approval"  # type: ignore[arg-type]
    grant_designation(team.admin, team.pricing, Designation.BID_MANAGER)
    assert steps.approve_price(bid.bid_id, _ok(team.pricing, PA)).ok  # type: ignore[attr-defined]
    assert steps.states(bid)[7] == "accepted"  # type: ignore[arg-type]


@pytest.mark.usefixtures("scope_map")
def test_no_tiers_and_unknown_price(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    bid = _to_review(team, "SAMPLE-B97-2")
    assert pricetier.required(bid) == (None, "")  # type: ignore[arg-type]
    _company_tiers(team, PA, PA)
    priced = _to_review(team, "SAMPLE-B97-3")
    with pytest.raises(StepRefused, match="waits for a known bid price"):  # nothing priced
        steps.approve_price(priced.bid_id, _ok(team.pricing, PA))  # type: ignore[attr-defined]
    _price(monkeypatch, Tracked(Decimal("250"), Marker.NONE))
    assert steps.approve_price(priced.bid_id, _ok(team.pricing, PA)).ok  # type: ignore[attr-defined]


@pytest.mark.usefixtures("scope_map")
def test_tier_follows_the_cent_rounded_price(
    team: Team,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AI second review of B97 (not a human review), low finding 4: 999.995 shows as
    $1,000.00, so it needs the $1,000 tier's approver."""
    _company_tiers(team, PA, BM)
    bid = _to_review(team, "SAMPLE-B97-4")
    _price(monkeypatch, Tracked(Decimal("999.995"), Marker.NONE))
    assert pricetier.required(bid) == (BM, "")  # type: ignore[arg-type]
