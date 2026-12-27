"""B139: wage decisions reach the estimate; the cap check asks for its source (bsbugs BS-011,
BS-030, BS-031, BS-032; design 7.4d, 4D.4 C and D, 7.4f). SAMPLE data only."""

from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b20a_estimate import WAGE, _calc, _na
from test_b20b_estimate_grid import _item
from test_b59b_wage_decisions import _decision, _labor, _line, _money
from test_b59b_wage_decisions import team as team

from app.estimating import estimate, regulatory
from app.estimating import wagedecisions as wd
from app.estimating.models import EstimateLine, LosRecord, WageDecision, WageRate
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
CARD_NAME = "SAMPLE Card class"


def test_b139_new_and_old_lines_follow_the_governing_decision(team: Team) -> None:
    """BS-011: lines were linked only when the decision's text was typed on each."""
    bid = _bid(team, "SAMPLE-B139-1")
    for n in ("1", "2", "3"):
        _item(bid, team, f"MP-EST-000{n}")
    _line(bid, team, "MP-EST-0001", "")
    supply = _calc(texts={}, mat_unit_cost=_money("5"), prod_rate=_na("SAMPLE supply"))
    estimate.save_line(bid, "MP-EST-0002", supply, by=team.estimator)
    assert wd.line_start(bid) == {}
    _decision(bid, team)
    label = "SAMPLE-WD-0001 / Mod 0"
    client = _client(team.estimator, team.estimator_secret)
    new = client.get(reverse("bid_grid_new", args=[bid.bid_id, "estimate"])).content.decode()
    assert f'value="{label}"' in new
    assert [x.item_id for x in wd.to_link(bid)] == ["MP-EST-0001"]  # no labor: not asked
    url = reverse("bid_wage_decisions", args=[bid.bid_id])
    assert "1 line with labor does not name it yet" in client.get(url).content.decode()
    said = client.post(url, {"action": "link"}, follow=True).content.decode()
    assert "1 lines updated: MP-EST-0001" in said and wd.to_link(bid) == []
    line = EstimateLine.objects.get(bid=bid, item_id="MP-EST-0001")
    assert line.wage_decision == label and _labor(line).value == Decimal("4134")


def test_b139_a_class_of_another_name_is_mapped_once(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B139-2")
    _item(bid, team, "MP-EST-0001")
    _decision(bid, team)
    line = _line(bid, team, "MP-EST-0001", "SAMPLE-WD-0001 / Mod 0", CARD_NAME)
    assert _labor(line).marker is Marker.UNKNOWN and wd.unmapped(bid) == [CARD_NAME]
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_wage_decisions", args=[bid.bid_id])
    assert f'"{CARD_NAME}" is not a name in the decision' in client.get(url).content.decode()
    wrong = {"action": "map", "wage_class": CARD_NAME, "classification": "SAMPLE no such"}
    assert client.post(url, wrong).status_code == 400
    assert client.post(url, wrong | {"classification": WAGE}).status_code == 302
    line.refresh_from_db()
    base = getattr(line, "base_rate")  # noqa: B009 (TrackedField property)
    assert base.value == Decimal("42") and wd.unmapped(bid) == []
    assert not any("classification" in r for r in wd.problems(bid))


def test_b139_a_modification_carries_the_rates_over(team: Team) -> None:
    """BS-032: all six rates had to be typed again though one had changed."""
    bid = _bid(team, "SAMPLE-B139-3")
    old = _decision(bid, team)
    wd.add_rate(old, "SAMPLE Other", by=team.estimator, base_rate=_money("30"),
                fringe=_money("8"))  # fmt: skip
    new = wd.receive_modification(old, by=team.estimator, modification_no="1")
    assert [r.classification for r in wd.carried(new)] == sorted([WAGE, "SAMPLE Other"])
    page = _client(team.estimator, team.estimator_secret).get(
        reverse("bid_wage_decision", args=[bid.bid_id, new.wd_id])
    )
    assert "2 rates carried over and not checked" in page.content.decode()
    wd.add_rate(new, WAGE, by=team.estimator, base_rate=_money("43"), fringe=_money("11"))
    assert [r.classification for r in wd.carried(new)] == ["SAMPLE Other"]
    wd.record_check(new, by=team.lead)
    row = WageRate.objects.get(decision=new, classification="SAMPLE Other")
    base = getattr(row, "base_rate")  # noqa: B009
    assert (base.value, base.marker) == (Decimal("30"), Marker.NONE) and wd.carried(new) == []
    # once it governs, the lines on the old one move with one button
    assert WageDecision.objects.get(pk=old.pk).status == "Governing"  # until it is determined
    assert _file(bid, "SAMPLE-x.pdf", team.lead).pk


def test_b139_the_cap_check_asks_for_its_source(team: Team) -> None:
    """BS-030 and BS-031."""
    from test_b26a_workbook import _req

    from app.estimating import los

    bid = _bid(team, "SAMPLE-B139-4")
    _req(bid, team, "R-001")
    client = _client(team.estimator, team.estimator_secret)
    los.record_los(bid, by=team.estimator, req_id="R-001",
                   los_category="Construction by special trade contractors")  # fmt: skip
    url = reverse("bid_subcontracting_limit", args=[bid.bid_id])
    page = client.get(url).content.decode()
    assert ">Construction by special trade contractors</option>" in page
    data = {"action": "cap", "cap": "0.75", "rationale": "SAMPLE clause",
            "official_source": "SAMPLE eCFR", "section": "SAMPLE 125.6"}  # fmt: skip
    assert client.post(url, data).status_code == 302
    page = client.get(url).content.decode()
    assert 'id="cap-waits"' in page and "url" in page.split('id="cap-waits"')[1][:200]
    check = LosRecord.objects.get(bid=bid).cap_check
    assert (check.official_source, check.section) == ("SAMPLE eCFR", "SAMPLE 125.6")
    assert "official source" not in regulatory.state(check)[1]
