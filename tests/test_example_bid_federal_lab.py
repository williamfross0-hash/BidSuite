"""Example federal bid (docs/example-bid): automated part of the example-bid test suite.

The solicitation XX9999-27-B-0001 and everything in docs/example-bid is FICTITIOUS test data.
These tests check three things:

1. The package itself is consistent: the drawing quantities, the bid schedule, the wage
   determination and its modification and the quotes say what the tester script expects.
2. The bid starts through the wizard pages the way the tester script says (Federal bid type,
   total small business set-aside, sealed bid, due time stored in UTC).
3. Interface and functional bugs found on the live run (bsbugs.md) stay visible: each one is
   an xfail(strict=True) test that starts failing loudly once the bug is fixed, so whoever
   fixes it flips the marker and moves the bsbugs item to Fixed.

The full walk from solicitation to award is the manual TESTER_SCRIPT.md.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import People, _client, _team
from test_b17b_wizard import people as people  # noqa: F401  (pytest fixture)

from app.estimating.models import Bid
from app.estimating.steps import states

REPO = Path(__file__).resolve().parents[1]
EXAMPLE: dict[str, Any] = json.loads(
    (REPO / "docs" / "example-bid" / "example-bid.json").read_text(encoding="utf-8")
)

BASICS = {
    "bid_no": "SAMPLE-EXAMPLE-LAB-001",
    "project_id": EXAMPLE["solicitation"],
    "name": "SAMPLE FTRA Bldg 214 lab HVAC and utilities (example bid)",
    "location": "Building 214, FTRA Test Center, Example City, FL (fictitious)",
    "owner_agency": "Federal Test Research Agency (fictitious)",
    "business_unit": "SAMPLE-MECH",
    "role": "Prime",
    "procurement_phase": "SealedBid",
    "price_required": "default",
    "due_date": "2027-01-14",
    "due_time": "14:00",
    "due_tz": "America/New_York",
}
ROUTING = {
    "funding_source": "DirectFederal",
    "q1_buyer": "FTRA (fictitious civilian agency), FAR only, total small business set-aside",
    "q2_selection": "Sealed bid, lowest total evaluated price",
    "q3_delivery": "Single FFP construction contract",
    "q4_payment": "Lump sum / FFP",
    "evaluated_price_rule": "Sum of CLINs 0001-0006 (Section B)",
    "naics_code": "238220",
    "set_aside_type": "Total small business",
    "subcontracting_plan_required": "No",
}


# ---- 1. the package ---------------------------------------------------------------------
def _qty(section: str, item: str) -> int:
    return next(int(r["qty"]) for r in EXAMPLE["takeoff"][section] if r["item"].startswith(item))


def test_package_is_marked_fictitious_and_lists_every_document() -> None:
    assert "FICTITIOUS" in EXAMPLE["notice"]
    docs = set(EXAMPLE["documents"])
    for name in (
        "01_Solicitation_XX9999-27-B-0001.pdf",
        "02_Drawings_Rev0.pdf",
        "03_Specifications.pdf",
        "04_Amendment_0001.pdf",
        "05_Amendment_0002.pdf",
        "04a_Drawings_Amendment_0001_M-101_M-401_Rev1.pdf",
    ):
        assert name in docs
    assert sum(1 for d in docs if d.startswith("quotes/")) == 10
    for name in docs:
        assert (REPO / "docs" / "example-bid" / "package" / name).is_file()


def test_drawn_quantities_match_the_sheet_notes() -> None:
    # M-101: 6 branches x 15 LF, 6 risers x 14 LF; P-101: 6 x 18 LF; P-501: 120 + 6 x 12 per gas.
    assert _qty("base", "Supply branch duct") == 6 * 15
    assert _qty("base", "Fume hood exhaust duct") == 6 * 14
    assert _qty("base", "Acid waste, polypropylene, 2 in") == 6 * 18
    for gas in ("Nitrogen", "Compressed air", "Laboratory vacuum"):
        assert _qty("base", gas) == 120 + 6 * 12
    assert _qty("base", "Laboratory gas outlet") == 6 * 3
    assert {r["item"][:20] for r in EXAMPLE["takeoff"]["amend1"]} == {
        "Fume hood exhaust va",
        "Fume hood exhaust du",
        "Exhaust fan EF-3, de",
    }


def test_bid_schedule_has_base_unit_price_and_two_evaluated_options() -> None:
    lines = {b["clin"]: b for b in EXAMPLE["bid_schedule"]}
    assert list(lines) == ["0001", "0002", "0003", "0004", "0005", "0006"]
    assert lines["0004"]["type"] == "Unit price" and lines["0004"]["qty"] == 2
    assert {lines["0005"]["type"], lines["0006"]["type"]} == {"Option 1", "Option 2"}


def test_wage_modification_raises_the_pipefitter_rate_above_the_test_labor_card() -> None:
    mod0 = {r["class"]: r for r in EXAMPLE["wage_rates_mod0"]}
    mod1 = {r["class"]: r for r in EXAMPLE["wage_mod1_changes"]}
    pipefitter = "Pipefitter (incl. HVAC pipe)"
    pmi_card_base = 38.00  # PMI test labor card, Pipefitter - Journeyman (test-rig setup)
    assert float(mod0[pipefitter]["base"]) < pmi_card_base < float(mod1[pipefitter]["base"])


def test_quotes_carry_the_leveling_cases_the_script_uses() -> None:
    q = {x["id"]: x for x in EXAMPLE["quotes"]}
    assert "EXCLUDED" in q["Q-INS-2"]["excl"]  # exclusion gap against Q-INS-1
    assert q["Q-AHU-1R"].get("late") is True  # late revised quote after Amendment 0001
    assert "HEX-7" in q["Q-LAB-1"]["excl"]  # supplier misses the added valve
    assert "option" in q["Q-BAS-1"] and "option" in q["Q-BAS-2"]


# ---- 2. bid start -----------------------------------------------------------------------
def _start(people: People, routing: dict[str, str] | None = None) -> Bid:  # noqa: F811
    client = _client(people.estimator, people.estimator_secret)
    assert client.post(reverse("bid_new"), {"path": "construction"}).status_code == 302
    assert client.post(reverse("bid_start_screen", args=["basics"]), BASICS).status_code == 302
    assert (
        client.post(reverse("bid_start_screen", args=["routing"]), routing or ROUTING).status_code
        == 302
    )
    client.post(
        reverse("bid_start_screen", args=["categories"]), {"categories": ["Proprietary quotes"]}
    )
    assert client.post(reverse("bid_start_screen", args=["team"]), _team(people)).status_code == 302
    return Bid.objects.get(bid_no=BASICS["bid_no"])


@pytest.mark.django_db
def test_example_bid_starts_as_a_federal_small_business_sealed_bid(people: People) -> None:  # noqa: F811
    bid = _start(people)
    assert bid.bid_type == "Federal"
    assert bid.routing.set_aside_type == "Total small business"
    assert bid.routing.q4_payment == "Lump sum / FFP"
    assert bid.due_tz == "America/New_York" and bid.due_utc.hour == 19  # 14:00 EST in January


# ---- 3. bugs found on the live run (bsbugs.md) ------------------------------------------
@pytest.mark.django_db
def test_bs006_bid_page_offers_a_way_to_start_step_0(people: People) -> None:  # noqa: F811
    """Fixed by B117: the bid page starts a step (more cases: test_b117_start_steps.py)."""
    bid = _start(people)
    client = _client(people.estimator, people.estimator_secret)
    html = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    url = reverse("bid_start_step", args=[bid.bid_id, 0])
    assert "Start this step" in html and f'action="{url}"' in html
    assert client.post(url).status_code == 302
    assert states(bid)[0] == "in_progress"


@pytest.mark.django_db
@pytest.mark.xfail(
    strict=True, reason="BS-007: bid page shows the UTC due time with the local zone name"
)
def test_bs007_bid_page_shows_the_due_time_in_the_bid_time_zone(people: People) -> None:  # noqa: F811
    bid = _start(people)
    client = _client(people.estimator, people.estimator_secret)
    html = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert "2 p.m." in html and "7 p.m." not in html


@pytest.mark.django_db
@pytest.mark.xfail(
    strict=True, reason="BS-008: Q4 is free text; only an exact payment type selects a strategy"
)
def test_bs008_routing_offers_the_payment_types_as_choices(people: People) -> None:  # noqa: F811
    client = _client(people.estimator, people.estimator_secret)
    client.post(reverse("bid_new"), {"path": "construction"})
    client.post(reverse("bid_start_screen", args=["basics"]), BASICS)
    html = client.get(reverse("bid_start_screen", args=["routing"])).content.decode()
    assert '<select name="q4_payment"' in html
