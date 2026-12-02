"""B57d: entry pages for bid rates, refresh, threshold override and recorded changes
(design 4D.2 2–3, 4D.3, 4D.4 A, 7.3, 11.2a). SAMPLE data only."""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from django.urls import reverse
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b55c2_plug_dialog import _signed
from test_b57b_refresh import PIPE, _base, _cards, _company_tiers, _new_card, _rate
from test_b57c_missing_late import _due_in

from app.estimating import acceptance, reconcile, steps
from app.estimating.models import BidTierOverride, ChangeEvent, ChangeTrigger, LateChangeDecision
from app.estimating.typedsnapshots import bid_tiers

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def step6_stand_in() -> Iterator[None]:
    """As B18a: walk step 6 without T10 lines (AT-S6 Not built yet stand-in)."""
    acceptance.unregister(reconcile.TEST_ID)
    yield
    reconcile.load()


@pytest.fixture
def team() -> Team:
    return Team()


def _errors(body: str) -> str:
    return body.split('id="errors"', 1)[1].split("</ul>", 1)[0]


def test_b57d_rate_change_and_reset_pages(team: Team) -> None:
    _cards(team)
    bid = _due_in(team, "SAMPLE-B57D-RATE", 24 * 30)
    url = reverse("bid_rate", args=[bid.bid_id, PIPE])
    estimator = _signed(team.estimator)
    assert "Change</a>" in estimator.get(reverse("bid_page", args=[bid.bid_id])).content.decode()

    refused = estimator.post(url, {"base_rate": "48", "reason": " "})
    assert refused.status_code == 400 and "reason or source" in _errors(refused.content.decode())
    bad = estimator.post(url, {"burden_pct": "150", "reason": "SAMPLE"})
    assert bad.status_code == 400 and "percent from 0 to 100" in _errors(bad.content.decode())
    assert _rate(bid).source == "Company rate card"  # nothing saved

    why = "SAMPLE project labor agreement"
    done = estimator.post(url, {"base_rate": "48", "burden_pct": "35", "reason": why})
    assert done.status_code == 302
    row = _rate(bid)
    assert (_base(row).value, row.source) == (Decimal("48"), "Bid rate")
    assert _base(row, "burden_pct").value == Decimal("0.35")
    assert _base(row).source_ref == f"Bid rate: {why}"
    shown = estimator.get(url).content.decode()
    assert "Reset to the company value" in shown and "40" in shown.split('id="rate"', 1)[1]
    page = estimator.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    review = page.split('id="review-list"', 1)[1].split("</section>", 1)[0]
    assert PIPE in review and "Company: " in review  # listed for the second review (4D.3)

    assert estimator.post(url, {"action": "reset"}).status_code == 302
    assert (_base(_rate(bid)).value, _rate(bid).source) == (Decimal("40"), "Company rate card")
    assert _signed(team.outsider).get(url).status_code == 403  # bid team only


def test_b57d_refresh_page(team: Team) -> None:
    _cards(team)
    bid = _due_in(team, "SAMPLE-B57D-REFRESH", 24 * 30)
    _new_card(team, [(PIPE, "45", "10", "30")])
    url = reverse("bid_refresh", args=[bid.bid_id])

    estimator = _signed(team.estimator)
    shown = estimator.get(url).content.decode()
    assert "<fieldset disabled>" in shown and "Only the Bid Manager" in shown
    assert PIPE in shown.split('id="pending"', 1)[1]  # pending company change listed
    assert estimator.post(url).status_code == 400
    assert _base(_rate(bid)).value == Decimal("40")

    manager = _signed(team.manager)
    assert "<fieldset>" in manager.get(url).content.decode()
    done = manager.post(url)
    body = done.content.decode()
    assert done.status_code == 200 and PIPE in body.split('id="updated"', 1)[1]
    reopened = body.split('id="reopened"', 1)[1].split("</p>", 1)[0]
    assert "Steps reopened: 6, 7" in reopened
    assert _base(_rate(bid)).value == Decimal("45")
    assert ChangeEvent.objects.filter(bid=bid, trigger=ChangeTrigger.PRICE_CHANGE).exists()


def test_b57d_threshold_override_page(team: Team) -> None:
    _company_tiers(team)
    bid = _due_in(team, "SAMPLE-B57D-OVERRIDE", 24 * 30)
    evidence = str(_file(bid, "SAMPLE-override-approval.pdf", team.manager).pk)
    url = reverse("bid_threshold_override", args=[bid.bid_id])
    stricter = {"lower_1": "0", "upper_1": "5000", "approver_1": "Pricing Approver",
                "lower_2": "5000", "upper_2": "", "approver_2": "Authorized Official",
                "reason": "SAMPLE owner asks for earlier sign-off", "file": evidence}  # fmt: skip

    estimator = _signed(team.estimator)
    assert "<fieldset disabled>" in estimator.get(url).content.decode()
    assert estimator.post(url, stricter).status_code == 400

    manager = _signed(team.manager)
    shown = manager.get(url).content.decode()
    assert "SAMPLE-override-approval.pdf" in shown and 'id="company"' in shown
    lower = stricter | {"upper_1": "20000", "lower_2": "20000"}
    refused = manager.post(url, lower)
    assert refused.status_code == 400 and "never below the company table" in _errors(
        refused.content.decode()
    )
    gap = stricter | {"lower_2": "6000"}
    assert manager.post(url, gap).status_code == 400  # B15c1 validation shown on the page
    assert not BidTierOverride.objects.filter(bid=bid).exists()

    assert manager.post(url, stricter).status_code == 302
    assert [t.provenance for t in bid_tiers(bid)] == ["UserEntered", "UserEntered"]
    in_effect = manager.get(url).content.decode().split('id="in-effect"', 1)[1]
    assert "Bid threshold override" in in_effect.split("</section>", 1)[0]


def test_b57d_record_change_page(team: Team) -> None:
    late = _due_in(team, "SAMPLE-B57D-LATE", 24)
    early = _due_in(team, "SAMPLE-B57D-EARLY", 24 * 30)
    estimator = _signed(team.estimator)
    url = reverse("bid_record_change", args=[late.bid_id])

    missing = estimator.post(url, {"detail": "SAMPLE A0005"})
    assert missing.status_code == 400 and "what kind of change" in _errors(missing.content.decode())
    blank = estimator.post(url, {"trigger": ChangeTrigger.ADDENDUM, "detail": " "})
    assert blank.status_code == 400 and "describe the change" in _errors(blank.content.decode())
    other = estimator.post(url, {"trigger": ChangeTrigger.STEP7_FAILURE, "detail": "SAMPLE"})
    assert other.status_code == 400  # recorded by its own control

    rows = "T5 MP-EST-0001\n\nT1 R-001\n"
    done = estimator.post(
        url, {"trigger": ChangeTrigger.ADDENDUM, "detail": "SAMPLE SF 30 A0005", "rows": rows}
    )
    decision = LateChangeDecision.objects.get(bid=late)
    assert decision.rows == ["T5 MP-EST-0001", "T1 R-001"]
    assert done.status_code == 302
    assert done["Location"] == reverse("bid_late_change", args=[late.bid_id, decision.change_id])

    quiet = estimator.post(
        reverse("bid_record_change", args=[early.bid_id]),
        {"trigger": ChangeTrigger.REVISED_DRAWING, "detail": "SAMPLE drawing M-101 rev B"},
    )
    assert quiet["Location"] == reverse("bid_page", args=[early.bid_id])
    change = ChangeEvent.objects.get(bid=early)
    assert change.steps_reopened == list(steps.steps_for(early, ChangeTrigger.REVISED_DRAWING))
    assert not LateChangeDecision.objects.filter(bid=early).exists()
    assert _signed(team.outsider).post(url, {"trigger": "Addendum"}).status_code == 403
