"""B168 (BS-098, owner's decision 2026-12-28): where the Excel estimate and BidSuite round
differently, BidSuite wins. T5 Total Direct Cost in the file adds the unrounded costs and
rounds once. SAMPLE data only."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b20a_estimate import _calc, _item
from test_b21a_markups import team as team
from test_b26b_live_formulas import T5, Book, _check_all, _sample

from app.estimating.estimate import save_line
from app.estimating.models import EstimateLine
from app.estimating.workbook import export_workbook
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]


def _known(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE, source_ref="SAMPLE")


def test_b168_total_direct_cost_rounds_once_as_bidsuite_does(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        bid = _sample(team, "SAMPLE-B168-1")
        _item(bid, team, "MP-EST-0003")
        # three costs of 0.004 each: every one shows 0.00, their total is 0.012 = 0.01
        inputs = _calc(
            "1",
            mat_unit_cost=_known("0.004"),
            equip_hours=_known("1"),
            equip_rate=_known("0.004"),
            sub_cost=_known("0.004"),
            odc=Tracked.known_zero("SAMPLE no other cost"),
        )
        save_line(bid, "MP-EST-0003", inputs, by=team.estimator)
    line = EstimateLine.objects.get(bid=bid, item_id="MP-EST-0003")
    parts = [getattr(line, n).value for n in ("labor_cost", "mat_cost", "equip_cost")]
    direct = getattr(line, "direct_cost").value  # noqa: B009
    cents = Decimal("0.01")
    apart = sum((p.quantize(cents) for p in parts), Decimal("0.00")) + Decimal("0.00")
    assert direct.quantize(cents) != apart  # the two ways of rounding differ on this line
    book = Book(export_workbook(bid, team.estimator.username))
    assert book.at(T5, "Total Direct Cost", "MP-EST-0003") == pytest.approx(
        float(direct), abs=0.005
    )
    assert round(book.at(T5, "Total Direct Cost", "MP-EST-0003"), 2) == float(
        direct.quantize(cents)
    )
    assert book.at(T5, "Material Cost", "MP-EST-0003") == 0  # each cost still shows its cents
    assert _check_all(book, bid) > 0  # every live cell still equals BidSuite
