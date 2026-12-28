"""B148 (BS-058): labor with no wage decision is not usable for price approval until the
Contracts Lead records that none applies. SAMPLE data only."""

from __future__ import annotations

from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import _bid
from test_b20a_estimate import _calc, _item
from test_b24_reconcile import _line as _t10
from test_b59b_wage_decisions import _decision
from test_b59b_wage_decisions import team as team

from app.estimating import estimate, reconcile, steps
from app.estimating import wagedecisions as wd
from app.estimating.estimate import save_line
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, EstimateLine, WageNotApplicable
from app.rules.tracked import Marker

pytestmark = pytest.mark.django_db


def _priced(bid: Bid, team: Any, item_id: str, text: str) -> EstimateLine:
    """A T5 labor line and the T10 bid line it rolls up into."""
    _item(bid, team, item_id)
    calc = _calc(texts={"wage_decision": text, "bid_item": "0001"})
    line = save_line(bid, item_id, calc, by=team.estimator)
    reconcile.save_line(bid, "0001", _t10("7"), by=team.estimator)
    return line


def _marker(line: EstimateLine) -> Marker:
    line.refresh_from_db()
    return line.labor_cost.marker  # type: ignore[attr-defined,no-any-return]


@pytest.mark.parametrize("typed", ["", "SAMPLE any text"])
def test_typed_text_does_not_clear_the_mark(team: Any, typed: str) -> None:
    bid = _bid(team, "SAMPLE-B148-A")
    line = _priced(bid, team, "MP-EST-0001", typed)
    assert _marker(line) is Marker.NOT_VERIFIED
    assert steps._not_verified_lines(bid) == ["0001"]


def test_only_the_contracts_lead_records_and_the_record_clears_the_mark(team: Any) -> None:
    bid = _bid(team, "SAMPLE-B148-B")
    line = _priced(bid, team, "MP-EST-0001", "")

    with pytest.raises(GridInputError, match="Contracts Lead"):
        wd.record_not_applicable(bid, by=team.estimator, reason="SAMPLE")
    with pytest.raises(GridInputError, match="reason"):
        wd.record_not_applicable(bid, by=team.lead, reason=" ")
    url = reverse("bid_wage_decisions", args=[bid.bid_id])
    answer = _client(team.lead, team.lead_secret).post(
        url, {"action": "none-applies", "reason": "SAMPLE private commercial work"}
    )
    assert answer.status_code == 302
    row = WageNotApplicable.objects.get(bid=bid)
    assert (row.person, row.designation) == (team.lead, "Contracts Lead")
    assert row.on and row.reason == "SAMPLE private commercial work"
    assert _marker(line) is Marker.NONE and not steps._not_verified_lines(bid)
    assert (
        "No wage decision applies."
        in _client(team.lead, team.lead_secret).get(url).content.decode()
    )

    wd.withdraw_not_applicable(bid, by=team.lead, reason="SAMPLE funding changed")
    row.refresh_from_db()
    assert row.withdrawn_by == team.lead and row.withdrawn_on
    assert _marker(line) is Marker.NOT_VERIFIED


def test_a_wage_decision_ends_the_record(team: Any) -> None:
    bid = _bid(team, "SAMPLE-B148-C")
    line = _priced(bid, team, "MP-EST-0001", "SAMPLE any text")
    wd.record_not_applicable(bid, by=team.lead, reason="SAMPLE")
    _decision(bid, team)
    assert estimate.none_applies(bid) is None
    assert WageNotApplicable.objects.get(bid=bid).withdrawn_on
    assert _marker(line) is Marker.NOT_VERIFIED
    assert line.wage_decision == ""  # text naming no decision is cleared, then linked by hand
