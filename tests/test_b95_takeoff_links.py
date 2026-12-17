"""B95: the takeoff side of the estimating hooks: T5 Quantity Source "Takeoff" reads T4
Quantity with Waste and Unit (7.4b, 7.6), and G-12 condition 6 checks the easy-to-miss
answers (7.4f, 8.4a.3 rule 3, F-8). SAMPLE data only."""

import inspect
from collections.abc import Iterator
from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b38a_workbook import _bid

from app.estimating import apps as estimating_apps
from app.estimating import estimate, scope
from app.estimating.models import EstimateLine
from app.rules.tracked import Marker, Tracked
from app.takeoff import checklist, estimatelinks
from app.takeoff.detail import change_line


@pytest.fixture
def links() -> Iterator[None]:
    """Register the production hooks (other tests clear them), then clear them again."""
    estimatelinks.load()
    yield
    estimate.register_quantity_lookup(None)
    scope.register_takeoff_check(None)


def test_b95_wired_at_start_up() -> None:
    """EstimatingConfig.ready() calls estimatelinks.load(), so production registers both."""
    assert "estimatelinks.load()" in inspect.getsource(estimating_apps.EstimatingConfig.ready)


@pytest.mark.django_db
def test_b95_takeoff_quantity(team: Team, links: None) -> None:  # noqa: F811
    bid, run, hidden = _bid(team)
    qty, unit = estimatelinks.quantity(bid, run.item_id) or (None, "")
    assert qty is not None and unit == "LF"
    assert qty.value == Decimal("15.75")  # 15 LF x (1 + 0.05)
    assert qty.marker is Marker.NONE
    assert qty.source_ref == f"T4 Quantity with Waste, {run.item_id}"
    unknown, unit = estimatelinks.quantity(bid, hidden.item_id) or (None, "")
    assert unknown is not None and unknown.marker is Marker.UNKNOWN and unit == "LF"
    assert estimatelinks.quantity(bid, "SAMPLE-NO-LINE") is None
    assert estimate._lookup == [estimatelinks.quantity]


@pytest.mark.django_db
def test_b95_g12_condition_6(team: Team, links: None) -> None:  # noqa: F811
    bid, run, _hidden = _bid(team)
    assert estimatelinks.scope_problems(bid) == []
    checklist.answer(bid, "MECH", "EM-01", "TakenOff", by=team.estimator,
                     item_ids=[run.item_id])  # fmt: skip
    checklist.answer(bid, "MECH", "EM-03", "OutOfScope", by=team.estimator,
                     reason="SAMPLE firestopping by others")  # fmt: skip
    found = estimatelinks.scope_problems(bid)
    assert len(found) == 1 and found[0].startswith(f"Item {run.item_id} is Taken off for MECH")
    assert all("Out of scope" not in p for p in found)  # F-8 exclusion is recorded
    assert any(p.startswith(f"Item {run.item_id} is Taken off") for p in scope.problems(bid))
    scope.assign(bid, run.item_id, "Self-perform", by=team.estimator)
    assert estimatelinks.scope_problems(bid) == []


@pytest.mark.django_db
def test_b95_takeoff_change_reaches_t5(team: Team, links: None) -> None:  # noqa: F811
    """A saved T4 line's new quantity reaches the item's Takeoff-sourced T5 line (7.6)."""
    bid, run, _hidden = _bid(team)
    line = estimate.save_line(bid, run.item_id, estimate.LineInputs("Takeoff"), by=team.estimator)
    first: Tracked = getattr(line, "qty")  # noqa: B009
    assert first.value == Decimal("15.75") and line.unit == "LF"
    change_line(run, by=team.manager, values={"raw_quantity": Tracked(Decimal(20), Marker.NONE)})
    again = EstimateLine.objects.get(bid=bid, item_id=run.item_id)
    qty: Tracked = getattr(again, "qty")  # noqa: B009
    assert qty.value == Decimal("21.0000")  # 20 LF x 1.05
    assert again.updated_by == team.manager
    assert qty.source_ref == f"T4 Quantity with Waste, {run.item_id}"


def test_b95_item_id_fix_says_what_to_enter() -> None:
    """The grid's fix message for an Item ID names what an Item ID looks like (11.2a)."""
    from app.core.fixes import grid_enter
    from app.estimating.grids import Column

    assert "Active item of this bid" in grid_enter(Column("item_id", "Item ID"))
    assert grid_enter(Column("description", "Description")) == "Enter the text for this column"
