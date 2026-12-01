"""B54a: design 7.4f scope assignment, trade packages and coverage, gate G-12 (AT-SC1 to
AT-SC3; SAMPLE data only).

The SAMPLE bid is B24a's `_bid_with_estimate` (T5 MP-EST-0001, bid item 0001, priced);
quotes are B22's T7 rows on a SAMPLE file.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import replace
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import _calc, _item, _na
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b22_quotes import _quote
from test_b24_reconcile import _bid_with_estimate

from app.core.models import ItemOrigin
from app.estimating import acceptance, evaluation, scope
from app.estimating.acceptance import Outcome
from app.estimating.estimate import save_line
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, QuoteLevel, ScopeAssignment, StepDefinition
from app.rules.tracked import Tracked

Commit = Callable[..., AbstractContextManager[Any]]
pytestmark = pytest.mark.django_db


def _step6(bid: Bid) -> list[str]:
    """The G-12 reasons that hold step 6 acceptance."""
    result = acceptance.run(bid, StepDefinition.objects.get(number=6))
    return [r for r in result.reasons if r.startswith("G-12: ")]


def _g12(bid: Bid) -> evaluation.CheckLine:
    return next(g for g in evaluation.evaluate(bid).gates if g.check_id == "G-12")


def _held(bid: Bid) -> bool:
    return any(h.text == "G-12 Scope coverage" for h in evaluation.evaluate(bid).hold_reasons)


def _edit_quote(bid: Bid, level_id: str, **values: Any) -> None:
    """Change a SAMPLE T7 row's selection or Item ID (never its original amount or file)."""
    row = QuoteLevel.objects.get(bid=bid, level_id=level_id)
    for name, value in values.items():
        setattr(row, name, value)
    row.save()


def _sample(team: Team, bid_no: str) -> Bid:
    """The B24a bid; its item is self-performed in package PK-MECH; PK-SUB is the sub's."""
    bid = _bid_with_estimate(team, bid_no)
    by = team.estimator
    scope.add_package(bid, "PK-MECH", "SAMPLE mechanical", by=by, performer="Self-perform")
    scope.add_package(bid, "PK-SUB", "SAMPLE insulation", by=by, performer="Subcontract")
    scope.assign(bid, "MP-EST-0001", "Self-perform", by=by, package_id="PK-MECH")
    return bid


def test_at_sc1_sub_exclusion_picked_up(team: Team) -> None:
    """AT-SC1 (7.4f G-12 condition 3, F-3): an item excluded by the selected sub and not
    reassigned blocks step 6; a disclosed exclusion clears it."""
    bid = _sample(team, "SAMPLE-B54-1")
    _item(bid, team, "MP-0001")
    scope.assign(bid, "MP-0001", "Subcontract", by=team.estimator, package_id="PK-SUB")
    quote_file = _file(bid, "SAMPLE quote LV-001.pdf", team.estimator)
    _quote(bid, team, "LV-001", quote_file.pk, work_package="PK-SUB", selected="Y")
    assert _step6(bid) == [] and _g12(bid).outcome == Outcome.PASSED.value

    scope.mark_quote_scope(bid, "LV-001", "MP-0001", "Excluded", by=team.estimator, note="SAMPLE")
    wanted = (
        "G-12: Item MP-0001 is Excluded by selected quote LV-001 and not assigned to another "
        "performer, an allowance or a disclosed exclusion"
    )
    assert _step6(bid) == [wanted]
    assert _g12(bid).outcome == Outcome.FAILED.value and _held(bid)

    # Still in the sub's package as Supplier: not reassigned. A different package is.
    scope.assign(bid, "MP-0001", "Supplier", by=team.estimator, package_id="PK-SUB")
    assert _step6(bid) == [wanted]
    scope.assign(bid, "MP-0001", "Supplier", by=team.estimator, package_id="PK-MECH")
    assert _step6(bid) == []

    # An exclusion that is not disclosed does not count; a disclosed one does.
    scope.add_exclusion(bid, "EX-001", "SAMPLE insulation by others", "SAMPLE sub excluded",
                        team.estimator.username, by=team.estimator, item_id="MP-0001",
                        disclosed=False)  # fmt: skip
    scope.assign(bid, "MP-0001", "Excluded", by=team.estimator, exclusion_id="EX-001")
    assert _step6(bid) == [wanted]
    scope.add_exclusion(bid, "EX-001", "SAMPLE insulation by others", "SAMPLE sub excluded",
                        team.estimator.username, by=team.estimator, item_id="MP-0001")  # fmt: skip
    assert _step6(bid) == [] and not _held(bid)

    # Qualified counts like Excluded; Included does not.
    scope.assign(bid, "MP-0001", "Subcontract", by=team.estimator, package_id="PK-SUB")
    scope.mark_quote_scope(bid, "LV-001", "MP-0001", "Qualified", by=team.estimator)
    assert len(_step6(bid)) == 1
    scope.mark_quote_scope(bid, "LV-001", "MP-0001", "Included", by=team.estimator)
    assert _step6(bid) == []


def test_at_sc2_no_double_pricing(team: Team) -> None:
    """AT-SC2 (7.4f G-12 condition 4, F-4/F-10): an item with self-performed labor and a
    selected sub quote is flagged and blocks step 6 until split or explained."""
    bid = _sample(team, "SAMPLE-B54-2")
    quote_file = _file(bid, "SAMPLE quote LV-002.pdf", team.estimator)
    _quote(bid, team, "LV-002", quote_file.pk, item_id="MP-EST-0001", work_package="PK-SUB")
    assert _step6(bid) == []  # not selected: no double pricing

    _edit_quote(bid, "LV-002", selected=True)
    wanted = (
        "G-12: Item MP-EST-0001 has self-performed cost and a selected quote "
        "(split the lines and record an explanation)"
    )
    assert _step6(bid) == [wanted] and _held(bid)

    # A quote that names the item only through its coverage counts the same.
    _edit_quote(bid, "LV-002", item_id=None)
    assert _step6(bid) == []
    scope.mark_quote_scope(bid, "LV-002", "MP-EST-0001", "Included", by=team.estimator)
    assert _step6(bid) == [wanted]

    # Self-performed cost made Not applicable everywhere: no double pricing.
    na = _calc(prod_rate=_na("SAMPLE by sub"), mat_unit_cost=_na("SAMPLE by sub"),
               equip_hours=_na("SAMPLE by sub"))  # fmt: skip
    save_line(bid, "MP-EST-0001", replace(na, texts={**na.texts, "bid_item": "0001"}),
              by=team.estimator)  # fmt: skip
    assert _step6(bid) == []

    # Back to self-performed labor; an explanation of the split clears it.
    labor = _calc(equip_hours=_na("SAMPLE no equipment"))
    save_line(bid, "MP-EST-0001", replace(labor, texts={**labor.texts, "bid_item": "0001"}),
              by=team.estimator)  # fmt: skip
    assert _step6(bid) == [wanted]
    scope.assign(bid, "MP-EST-0001", "Self-perform", by=team.estimator, package_id="PK-MECH",
                 split_explanation="SAMPLE: labor to set, sub insulates; lines split")  # fmt: skip
    assert _step6(bid) == [] and not _held(bid)


def test_at_sc3_every_bid_item_covered(team: Team) -> None:
    """AT-SC3 (7.4f G-12 condition 2, F-11): a bid item with no priced line and no
    disclosed exclusion blocks READY."""
    bid = _sample(team, "SAMPLE-B54-3")
    assert not _held(bid)
    _item(bid, team, "MP-EST-0002")
    unpriced = _calc(prod_rate=Tracked.unknown("SAMPLE production rate not yet known"))
    save_line(bid, "MP-EST-0002", replace(unpriced, texts={**unpriced.texts, "bid_item": "0002"}),
              by=team.estimator)  # fmt: skip
    scope.assign(bid, "MP-EST-0002", "Self-perform", by=team.estimator, package_id="PK-MECH")
    wanted = "Bid item 0002 has no priced estimate line or disclosed exclusion"
    assert _g12(bid).reasons == (wanted,)
    assert _held(bid) and evaluation.evaluate(bid).status != "READY"

    scope.add_exclusion(bid, "EX-002", "SAMPLE bid item 0002 excluded", "SAMPLE not in scope",
                        team.estimator.username, by=team.estimator, bid_item="0002",
                        disclosed=False)  # fmt: skip
    assert _g12(bid).reasons == (wanted,)
    scope.add_exclusion(bid, "EX-002", "SAMPLE bid item 0002 excluded", "SAMPLE not in scope",
                        team.estimator.username, by=team.estimator, bid_item="0002")  # fmt: skip
    assert _g12(bid).outcome == Outcome.PASSED.value and not _held(bid)


def test_b54a_assignment_unresolved_scope_and_database_rules(team: Team) -> None:
    """7.4f conditions 1 and 5, the 7.4f CHECKs and composite keys, the takeoff probe
    (condition 6), and a fixed number of queries (AT-X4)."""
    bid = _sample(team, "SAMPLE-B54-4")
    _item(bid, team, "MP-0002", ItemOrigin.TAKEOFF)
    missing = "Item MP-0002 has no scope assignment with a performer other than Unknown"
    assert _g12(bid).reasons == (missing,)
    scope.assign(bid, "MP-0002", "Unknown", by=team.estimator)
    assert _g12(bid).reasons == (missing,)
    scope.assign(bid, "MP-0002", "Owner-furnished", by=team.estimator, furnish="Owner")
    assert _g12(bid).outcome == Outcome.PASSED.value

    scope.add_unresolved(bid, "US-001", "SAMPLE roof penetrations not shown", by=team.estimator)
    need = "Unresolved scope US-001 needs an owner and a treatment"
    assert _g12(bid).reasons == (need,)
    scope.add_unresolved(bid, "US-001", "SAMPLE roof penetrations not shown", by=team.estimator,
                         owner=team.estimator.username)  # fmt: skip
    assert _g12(bid).reasons == (need,)
    scope.add_allowance(bid, "AL-001", "SAMPLE penetrations", "SAMPLE 10 EA at 150",
                        team.estimator.username, Tracked.unknown("SAMPLE amount"),
                        by=team.estimator)  # fmt: skip
    scope.add_unresolved(bid, "US-001", "SAMPLE roof penetrations not shown", by=team.estimator,
                         owner=team.estimator.username, treatment="Allowance",
                         allowance_id="AL-001")  # fmt: skip
    assert _g12(bid).outcome == Outcome.PASSED.value

    refused: list[Callable[[], object]] = [
        lambda: scope.assign(bid, "MP-0002", "Excluded", by=team.estimator),  # no exclusion
        lambda: scope.assign(bid, "MP-0002", "Allowance", by=team.estimator),  # no allowance
        lambda: scope.assign(bid, "MP-0002", "Somebody", by=team.estimator),
        lambda: scope.assign(bid, "MP-0002", "Supplier", by=team.estimator, warrant="Maybe"),
        lambda: scope.assign(bid, "MP-0002", "Supplier", by=team.estimator, package_id="PK-NONE"),
        lambda: scope.assign(bid, "MP-9999", "Supplier", by=team.estimator),  # no such item
        lambda: scope.assign(bid, "MP-0002", "Excluded", by=team.estimator, exclusion_id="EX-9"),
        lambda: scope.mark_quote_scope(bid, "LV-9", "MP-0002", "Excluded", by=team.estimator),
        lambda: scope.mark_quote_scope(bid, "LV-9", "MP-0002", "Maybe", by=team.estimator),
        lambda: scope.add_unresolved(
            bid, "US-002", "SAMPLE", by=team.estimator, treatment="Exclusion"
        ),  # fmt: skip
        lambda: scope.add_package(bid, "PK-X", "SAMPLE", by=team.estimator, performer="Owner"),
        lambda: scope.add_package(bid, "PK-X", "SAMPLE", by=team.outsider),  # not on the team
    ]
    for attempt in refused:
        with pytest.raises(GridInputError):
            attempt()
    row = ScopeAssignment.objects.get(bid=bid, item_id="MP-0002")
    assert (row.performer, row.furnish, row.install) == ("Owner-furnished", "Owner", "Unknown")

    def probe(b: Bid) -> list[str]:
        return ["SAMPLE easy-to-miss Out of scope answer EM-01"]

    scope.register_takeoff_check(probe)
    try:
        assert _g12(bid).reasons == ("SAMPLE easy-to-miss Out of scope answer EM-01",)
    finally:
        scope.register_takeoff_check(None)

    with CaptureQueriesContext(connection) as few:
        scope.problems(bid)
    for n in range(3, 8):
        _item(bid, team, f"MP-{n:04d}")
        scope.assign(bid, f"MP-{n:04d}", "Supplier", by=team.estimator, package_id="PK-SUB")
    with CaptureQueriesContext(connection) as many:
        scope.problems(bid)
    assert len(many) == len(few)
