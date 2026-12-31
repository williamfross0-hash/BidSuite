"""BS-112 (design 8.9.4, 7.6, 5.3): a takeoff change after submission. SAMPLE data only."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_t4_segments_slope_split import _viewer

from app.estimating import estimate, repricing, scope, versions
from app.estimating.models import BidVersion, EstimateLine
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import estimatelinks
from app.takeoff.detail import change_line, save_line

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def links() -> Iterator[None]:
    estimatelinks.load()
    yield
    estimate.register_quantity_lookup(None)
    scope.register_takeoff_check(None)


def _n(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE)


def _priced(team: Team) -> tuple[Any, EstimateLine]:
    sheet, _client, _url = _viewer(team)
    taken = save_line(
        sheet.bid, package="PIPE", description="SAMPLE pipe", method="Counted", unit="LF",
        raw_quantity=_n("100"), waste=_n("0.10"), confidence="High", by=team.manager,
    )  # fmt: skip
    none = Tracked.not_applicable("SAMPLE")
    inputs = estimate.LineInputs(
        "Takeoff", prod_rate=none, mat_unit_cost=_n("2"), equip_hours=none, equip_rate=none,
        sub_cost=none, odc=none,
    )  # fmt: skip
    return taken, estimate.save_line(sheet.bid, taken.item_id, inputs, by=team.estimator)


def _now(line: EstimateLine) -> tuple[Decimal | None, Decimal | None]:
    row = EstimateLine.objects.get(pk=line.pk)
    return getattr(row, "qty").value, getattr(row, "direct_cost").value  # noqa: B009


@pytest.mark.parametrize("status", sorted(repricing.CLOSED))
def test_bs112_a_closed_bid_keeps_its_estimate(team: Team, status: str) -> None:
    taken, line = _priced(team)
    assert _now(line) == (Decimal(110), Decimal(220))
    BidVersion.objects.filter(bid=line.bid).update(status=status)
    change_line(taken, by=team.manager, values={"raw_quantity": _n("200")})
    assert _now(line) == (Decimal(110), Decimal(220))


def test_bs112_an_open_bid_still_follows_the_takeoff(team: Team) -> None:
    taken, line = _priced(team)
    change_line(taken, by=team.manager, values={"raw_quantity": _n("200")})
    assert _now(line) == (Decimal(220), Decimal(440))


def test_bs112_a_new_version_catches_up_with_the_takeoff(team: Team) -> None:
    taken, line = _priced(team)
    old = BidVersion.objects.get(bid=line.bid)
    BidVersion.objects.filter(pk=old.pk).update(status="SUBMITTED")
    change_line(taken, by=team.manager, values={"raw_quantity": _n("200")})
    made = versions.new_version(
        line.bid, "PostClosingCorrection", by=team.estimator, detail="SAMPLE"
    )
    assert made.copied["takeoff_quantity"] == 1
    assert _now(line) == (Decimal(220), Decimal(440))
