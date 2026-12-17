"""B92b: the allowance "In GMP" flag is entered on the Allowances grid and feeds the
GMP allowance total (design 7.4 allowance in_gmp, 7.4a). SAMPLE data only."""

import pytest
from test_b18a_steps import Team
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b54a_scope import _sample

from app.estimating import grids
from app.estimating.models import Allowance


def _save(team: Team, bid: object, gmp: str, row: object = None) -> Allowance:
    data = {"allowance_id": "AL-SAMPLE-1", "description": "SAMPLE allowance",
            "basis": "SAMPLE owner direction", "amount": "1500", "owner": "SAMPLE",
            "in_gmp": gmp}  # fmt: skip
    grids.save_row(grids.GRIDS["allowances"], bid, team.estimator, data, row)  # type: ignore[arg-type]
    return Allowance.objects.get(allowance_id="AL-SAMPLE-1")


@pytest.mark.django_db
def test_b92b_allowance_in_gmp(team: Team) -> None:
    bid = _sample(team, "SAMPLE-B92B-AL")
    row = _save(team, bid, "")
    assert row.in_gmp is None  # blank stays Unknown
    row = _save(team, bid, "Y", row)
    assert row.in_gmp is True
    assert grids.GRIDS["allowances"].columns[-1].read(row) == "Y"  # type: ignore[misc]
    row = _save(team, bid, "N", row)
    assert row.in_gmp is False
