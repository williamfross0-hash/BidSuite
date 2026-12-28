"""B146: fixes found by the validation harness (validation/, bsbugs BS-050 to BS-054; design
7.7 step 5, 7.4d rule 1, 9.4, 4D.4 F, 7.3 step 10). SAMPLE data only."""

from collections.abc import Callable
from typing import Any

import pytest
from django.urls import reverse
from test_b18a_steps import Team, _bid, _ok
from test_b19a_grids import _file
from test_b21a_markups import _row, _save
from test_b21a_markups import team as team  # noqa: PLC0414 (with the SAMPLE labor card)
from test_b21b_risks import _risk
from test_b24_reconcile import _bid_with_estimate, _line
from test_b55c2_plug_dialog import _signed
from test_b61b_phases import _submitted
from test_b63a_closeout import _dates

from app.estimating import closeout, home, reconcile, steps, transitions
from app.estimating.models import Bid, CloseoutRecord
from app.rules.status import BidStatus

pytestmark = pytest.mark.django_db
Commit = Callable[..., Any]


def test_bs050_the_pricing_approver_approves_a_rounding_difference_on_the_bid_form_page(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """7.7 step 5: before BS-050 no page called reconcile.approve_difference()."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid_with_estimate(team, "SAMPLE-B146-1")
    _risk(bid, team, "R-QTY-1", description="SAMPLE owner 7 EA vs takeoff 3 EA")
    # 7500 / 7 = 1071.43 (half up), extended 7500.01: a 0.01 rounding difference.
    reconcile.save_line(bid, "0001", _line("7", qty_variance_risk_id="R-QTY-1"), by=team.estimator)
    evidence = _file(bid, "SAMPLE-rounding.pdf", team.estimator)
    grid = reverse("bid_grid", args=[bid.bid_id, "bidform"])
    tools = reverse("bid_price_tools", args=[bid.bid_id])
    data = {"action": "difference", "bid_line": "0001", "category": "BuyerRounding",
            "explanation": "SAMPLE: unit price rounded to the cent",
            "evidence": str(evidence.file_id)}  # fmt: skip

    estimator = _signed(team.estimator)
    assert "Approve this difference" in estimator.get(grid).content.decode()
    estimator.post(tools, data)  # not the Pricing Approver: the service refuses
    assert reconcile.lines(bid)[0].explanation_approval is None

    pricing = _signed(team.pricing)
    pricing.post(tools, data | {"explanation": " "})  # no explanation: refused
    assert reconcile.lines(bid)[0].explanation_approval is None
    assert pricing.post(tools, data).status_code == 302
    line = reconcile.lines(bid)[0]
    assert line.difference_category == "BuyerRounding" and line.explanation_approval is not None
    assert "Approve this difference" not in pricing.get(grid).content.decode()


def test_bs053_bs054_result_after_the_status_page_and_step_10_after_the_result(
    team: Team,
) -> None:
    """The award recorded on the status page no longer blocks the Closeout page's result and
    deadlines (BS-053); step 10 starts and reaches the Bid Manager's inbox after it (BS-054)."""
    bid, notice = _submitted(team, "SAMPLE-B146-2")
    transitions.record_outcome(bid, awarded=True, notice_file_id=str(notice.file_id),
                               by=team.manager)  # fmt: skip
    bid.refresh_from_db()
    assert bid.status == BidStatus.AWARDED.value
    record = closeout.record_result(
        bid, "AWARDED", notice_file_id=str(notice.file_id), by=team.manager,
        dates=_dates(team.estimator),
    )  # fmt: skip
    assert record.result_doc_id == str(notice.file_id)
    assert CloseoutRecord.objects.filter(bid=bid).count() == 1

    assert steps.start_offers(Bid.objects.get(pk=bid.pk), str(team.estimator.pk))[10] == ""
    steps.start_step(bid.bid_id, 10, by=str(team.estimator.pk))
    waiting = [i for i in home.inbox(team.manager) if i.bid.pk == bid.pk]
    assert [i.ref for i in waiting] == ["10"]
    assert steps.try_accept(bid.bid_id, 10, _ok(team.manager, "Bid Manager")).ok
    assert not [i for i in home.inbox(team.manager) if i.bid.pk == bid.pk]


def test_bs054_a_bid_on_hold_still_cannot_start_step_10(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B146-3")
    assert "submitted" in steps.start_offers(bid, str(team.estimator.pk))[10]
    _save(bid, team, _row("M-01", "Fee", "Fixed", "1"))  # the bid is otherwise untouched
