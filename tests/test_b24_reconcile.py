"""B24a: T10 bid-form reconciliation (design 7.7, 7.4 bidform_line) and AT-S6 (11.3).
SAMPLE data only; no real bids, quantities or prices.

Done when: test_at_s6_bid_form_reconciliation, with the line, CHECK and approval tests
after it.

The SAMPLE bid (as B21a's _priced_bid, with bid item 0001 on its T5 line): T5 direct 5500,
T6 GC Fixed 500 (indirect), Fee 25 % of 6000 (markup 1500) → 7.6 cost 6000, price 7500.
"""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team, _bid, no_g4_guard
from test_b20a_estimate import _calc, _item, _na, _no_wage_decision
from test_b21a_markups import _row, _save
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b21b_risks import _risk

from app.core.contracts import Designation
from app.core.models import ChangeLog, User
from app.estimating import acceptance, reconcile, scope, steps
from app.estimating.acceptance import Outcome
from app.estimating.estimate import save_line as save_estimate_line
from app.estimating.grids import GridInputError
from app.estimating.models import (
    ApprovalAction,
    Bid,
    BidformLine,
    ChangeTrigger,
    StepApproval,
    StepDefinition,
)
from app.estimating.reconcile import LineInputs, save_line, tracked
from app.rules.approvals import ApprovalRecord
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]
ROUNDING = "BuyerRounding"


@pytest.fixture(autouse=True)
def no_g12_guard() -> Iterator[None]:
    """AT-S6 alone: since B54a, gate G-12 also holds step 6 (its SAMPLE item has no scope
    assignment); B54a's tests cover that hold."""
    acceptance.register_guard(6, scope.GATE_ID, None)
    with no_g4_guard():  # B59a: the SAMPLE bid has no Q4 payment type
        yield
    acceptance.register_guard(6, scope.GATE_ID, scope.problems)


def _t(v: str) -> Tracked:
    return Tracked(Decimal(v), Marker.NONE, source_ref="SAMPLE")


def _bid_with_estimate(team: Team, bid_no: str) -> Bid:
    bid = _bid(team, bid_no)
    _no_wage_decision(bid, team)
    _item(bid, team, "MP-EST-0001")
    inputs = _calc(equip_hours=_na("SAMPLE no equipment"))
    inputs = replace(inputs, texts={**inputs.texts, "bid_item": "0001"})
    save_estimate_line(bid, "MP-EST-0001", inputs, by=team.estimator)
    _save(bid, team, _row("MK-001", "GC Fixed", "Fixed", "500", applies_to="SAMPLE trailer"))
    _save(bid, team, _row("MK-002", "Fee", "% of Cost", "0.25", base_amount="6000"))
    return bid


def _line(owner: str = "3", internal: str = "3", **kw: Any) -> LineInputs:
    base: dict[str, Any] = {
        "bid_item": "0001",
        "unit_rate_basis": "SellingPriceOverOwnerQty",
        "line_type": "Base",
        "in_evaluated_total": True,
        "owner_qty": _t(owner),
        "internal_qty": _t(internal),
        "alloc_indirects": _t("500"),
        "alloc_markup": _t("1500"),
        "rounding_rule": "0.01",
        "description": "SAMPLE piping, lump of 3 EA",
        "unit": "EA",
    }
    return LineInputs(**(base | kw))


def _approval(user: User, designation: str = Designation.PRICING_APPROVER.value) -> ApprovalRecord:
    return ApprovalRecord(
        action="Approve bid-form difference",
        person=str(user.pk),
        official_name=f"SAMPLE {user.username}",
        designation=designation,
        on=date.today(),
        evidence_file="SAMPLE-reconciliation.pdf",
    )


def _at_s6(bid: Bid) -> acceptance.TestResult:
    return acceptance.run(bid, StepDefinition.objects.get(number=6))


def test_at_s6_bid_form_reconciliation(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """AT-S6 (11.3, 7.3, 7.7): zero difference passes; an allowed-category difference with
    explanation and Pricing Approver approval passes; an unexplained, unapproved or Unknown
    difference fails."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid_with_estimate(team, "SAMPLE-B24-1")
    assert isinstance(acceptance.test_for(StepDefinition.objects.get(number=6)), reconcile.AtS6)
    assert _at_s6(bid).reasons == ("No bid-form lines (T10)",)

    # Zero difference: 7500 / 3 = 2500.00, extended 3 x 2500.00 = 7500 = selling price.
    line = save_line(bid, "0001", _line(), by=team.estimator)
    assert (tracked(line, "cost_rollup").value, tracked(line, "selling_price").value) == (
        Decimal(5500),
        Decimal(7500),
    )
    assert (tracked(line, "unit_price").value, tracked(line, "extended").value) == (
        Decimal(2500),
        Decimal(7500),
    )
    assert tracked(line, "difference").value == 0 and tracked(line, "qty_variance").value == 0
    found = reconcile.reconcile(bid)
    assert found.internal_estimate.value == Decimal(6000)
    assert found.approved_price.value == Decimal(7500)
    assert (found.bid_lines.value, found.evaluated.value) == (Decimal(7500), Decimal(7500))
    assert _at_s6(bid).outcome is Outcome.PASSED

    # Buyer rounding: 7500 / 7 = 1071.43 (half up), extended 7500.01 → difference 0.01.
    _risk(bid, team, "R-QTY-1", description="SAMPLE owner 7 EA vs takeoff 3 EA")
    save_line(bid, "0001", _line("7", qty_variance_risk_id="R-QTY-1"), by=team.estimator)
    failed = _at_s6(bid)
    assert failed.outcome is Outcome.FAILED
    assert failed.reasons == ("Line 0001: difference 0.0100 has no allowed category",)

    # Unexplained or unapproved: refused; an approval by anyone but the Pricing Approver too.
    with pytest.raises(steps.StepRefused, match="explanation"):
        reconcile.approve_difference(bid.bid_id, "0001", ROUNDING, " ", _approval(team.pricing))
    with pytest.raises(steps.StepRefused, match="Pricing Approver"):
        reconcile.approve_difference(
            bid.bid_id, "0001", ROUNDING, "SAMPLE", _approval(team.reviewer)
        )
    with pytest.raises(steps.StepRefused, match="designation"):
        reconcile.approve_difference(
            bid.bid_id, "0001", ROUNDING, "SAMPLE",
            _approval(team.reviewer, Designation.SECOND_REVIEWER.value),
        )  # fmt: skip
    assert _at_s6(bid).outcome is Outcome.FAILED

    # Allowed category + written explanation + Pricing Approver approval: passes.
    approved = reconcile.approve_difference(
        bid.bid_id, "0001", ROUNDING, "SAMPLE: buyer rounds unit prices to the cent",
        _approval(team.pricing),
    )  # fmt: skip
    record = approved.explanation_approval
    assert record is not None and record.action == ApprovalAction.RECONCILIATION_DIFFERENCE
    assert (record.step_id, record.designation) == (6, "Pricing Approver")
    assert _at_s6(bid).outcome is Outcome.PASSED

    # A changed line needs a new approval (the save clears it).
    save_line(bid, "0001", _line("7", qty_variance_risk_id="R-QTY-1"), by=team.estimator)
    line = BidformLine.objects.get(bid=bid, bid_line="0001")
    assert line.difference_category is None and line.explanation_approval is None
    assert _at_s6(bid).outcome is Outcome.FAILED

    # Unknown difference (no rounding rule): fails, and cannot be approved.
    save_line(bid, "0001", _line(rounding_rule=""), by=team.estimator)
    assert _at_s6(bid).reasons[0].startswith("Line 0001: difference Unknown")
    with pytest.raises(steps.StepRefused, match="Unknown"):
        reconcile.approve_difference(
            bid.bid_id, "0001", ROUNDING, "SAMPLE", _approval(team.pricing)
        )


def test_b24_bid_level_totals_and_quantity_variance(team: Team) -> None:
    """7.7 step 5 totals: the lines must carry the whole 7.6 cost and price; a quantity
    variance must be in the T9 risk log (7.7 step 3); Unknown never passes."""
    bid = _bid_with_estimate(team, "SAMPLE-B24-2")
    save_line(bid, "0001", _line(alloc_markup=_t("1000")), by=team.estimator)
    reasons = _at_s6(bid).reasons
    assert reasons == (
        "Approved selling price vs bid lines: difference 500.0000",
        "Line 0001: difference -0.0100 has no allowed category",  # 7000 / 3 = 2333.33
    )
    assert not any(r.startswith("Internal estimate total") for r in reasons)

    save_line(bid, "0001", _line("4"), by=team.estimator)  # 7500 / 4 = 1875.00, variance 1
    assert _at_s6(bid).reasons == ("Line 0001: quantity variance not in the risk log (T9)",)

    save_line(bid, "0001", _line(alloc_indirects=Tracked.unknown("SAMPLE")), by=team.estimator)
    reasons = _at_s6(bid).reasons
    assert "Internal estimate total vs bid lines: difference Unknown" in reasons
    assert any(r.startswith("Line 0001: difference Unknown") for r in reasons)

    with pytest.raises(GridInputError):
        save_line(bid, "0001", _line(qty_variance_risk_id="R-NONE"), by=team.estimator)


def test_b24_evaluated_total_and_line_bases(team: Team) -> None:
    """7.7 steps 3–4: a line outside the evaluated total is a difference that needs an
    allowed category; the internal-quantity and lump-sum bases."""
    bid = _bid_with_estimate(team, "SAMPLE-B24-3")
    line = save_line(
        bid, "0001", _line(line_type="Option", in_evaluated_total=False), by=team.estimator
    )
    assert tracked(line, "evaluated_amount").marker is Marker.NOT_APPLICABLE
    found = reconcile.reconcile(bid)
    assert found.bid_lines.value == 7500 and found.evaluated.marker is Marker.NOT_APPLICABLE
    assert _at_s6(bid).reasons == ("Line 0001: difference 0.0000 has no allowed category",)
    reconcile.approve_difference(
        bid.bid_id, "0001", "BaseVsEvaluated", "SAMPLE option not evaluated",
        _approval(team.pricing),
    )  # fmt: skip
    assert _at_s6(bid).outcome is Outcome.PASSED

    no_qty = Tracked.not_applicable("SAMPLE buyer gives no quantity")
    line = save_line(
        bid, "0001",
        _line(owner_qty=no_qty, unit_rate_basis="SellingPriceOverInternalQty"),
        by=team.estimator,
    )  # fmt: skip
    assert (tracked(line, "unit_price").value, tracked(line, "extended").value) == (
        Decimal(2500),
        Decimal(7500),
    )
    assert tracked(line, "qty_variance").marker is Marker.NOT_APPLICABLE
    line = save_line(bid, "0001", _line(unit_rate_basis="LumpSumLine"), by=team.estimator)
    assert (tracked(line, "unit_price").value, tracked(line, "extended").value) == (
        Decimal(7500),
        Decimal(7500),
    )
    assert _at_s6(bid).outcome is Outcome.PASSED


def test_b24_allowed_categories_from_q4_snapshot(team: Team) -> None:
    """Appendix B Q4 (protected setting), read from the bid's start snapshot (4D.6)."""
    bid = _bid_with_estimate(team, "SAMPLE-B24-4")
    assert reconcile.allowed_categories(bid) == frozenset(reconcile.Q4_PHRASES)
    row = bid.capture_values.get(field_id="company_defaults")
    row.value_json["values"]["Q4"] = "SAMPLE: buyer rounding only"
    row.save()
    assert reconcile.allowed_categories(bid) == frozenset({ROUNDING})
    save_line(bid, "0001", _line("7", internal="7"), by=team.estimator)
    with pytest.raises(steps.StepRefused, match="not an allowed"):
        reconcile.approve_difference(
            bid.bid_id, "0001", "OwnerVsInternalQuantity", "SAMPLE", _approval(team.pricing)
        )


def test_b24_reopen_clears_the_approval(team: Team) -> None:
    """A 7.3 reopen of step 6 clears its approvals, so the line's approval no longer counts."""
    bid = _bid_with_estimate(team, "SAMPLE-B24-5")
    save_line(bid, "0001", _line("7", internal="7"), by=team.estimator)
    reconcile.approve_difference(bid.bid_id, "0001", ROUNDING, "SAMPLE", _approval(team.pricing))
    assert _at_s6(bid).outcome is Outcome.PASSED
    steps.record_change(
        bid.bid_id, ChangeTrigger.ADDENDUM, by=str(team.lead.pk), detail="SAMPLE addendum 1"
    )
    assert StepApproval.objects.filter(bid=bid, step_id=6, cleared_at__isnull=False).exists()
    assert _at_s6(bid).reasons == ("Line 0001: difference 0.0100 not explained and approved",)


def test_b24_bidform_line_checks_and_access(team: Team) -> None:
    """7.4 CHECKs: lists, and a category needs an explanation and an approval; only the
    bid team edits; every write is change-logged with the bid."""
    bid = _bid_with_estimate(team, "SAMPLE-B24-6")
    line = save_line(bid, "0001", _line(), by=team.estimator)
    assert ChangeLog.objects.filter(bid_id=bid.bid_id, record_type="estimating.BidformLine")
    line.difference_category = ROUNDING
    with pytest.raises(IntegrityError), transaction.atomic():
        line.save()
    for bad in ({"unit_rate_basis": "PerUnit"}, {"line_type": "Bonus"}):
        with pytest.raises(GridInputError):
            save_line(bid, "0002", _line(**bad), by=team.estimator)
    with pytest.raises(GridInputError, match="bid team"):
        save_line(bid, "0002", _line(), by=team.admin)
