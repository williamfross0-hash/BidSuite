"""B149 (BS-062): a negative rate, hour or cost is refused on estimate and service-quote lines."""

from decimal import Decimal

import pytest
from test_b18a_steps import Team, _bid
from test_b20a_estimate import _calc, _item, _t, team  # noqa: F401

from app.estimating import estimate
from app.estimating.grids import GridInputError
from app.rules.tracked import Marker, Tracked


@pytest.mark.parametrize("name", estimate.NOT_NEGATIVE)
def test_b149_below_zero(name: str) -> None:
    assert estimate._below_zero(Tracked(Decimal("-0.01"), Marker.NONE))
    assert not estimate._below_zero(Tracked(Decimal("0"), Marker.NONE))
    assert not estimate._below_zero(Tracked.unknown("SAMPLE"))


@pytest.mark.django_db
def test_b149_estimate_line_refuses(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B149")
    _item(bid, team, "MP-EST-0001")
    with pytest.raises(GridInputError, match="cannot be negative"):
        estimate.save_line(bid, "MP-EST-0001", _calc(prod_rate=_t("-4")), by=team.estimator)
