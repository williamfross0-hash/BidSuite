"""B57b: G-10 refresh from company settings, bid-side labor rate changes and the bid
threshold override (design 4D.2 2–3, 4D.3 "Bid labor rates", 4D.4 A, 4D.5 G-10, 7.3).
SAMPLE data only."""

from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal

import pytest
from test_b17c2b_typed_snapshots import UNIT, _card
from test_b18a_steps import Team, _active, _bid, _price_approved, no_g4_guard
from test_b19a_grids import _file

from app.core import ratecards, thresholds
from app.core.models import ChangeLog
from app.estimating import acceptance, bidrates, capturegates, reconcile, refresh, steps
from app.estimating.bidrates import RateRefused
from app.estimating.models import Bid, BidRate, BidStep, ChangeTrigger, StepState
from app.estimating.refresh import RefreshRefused
from app.estimating.tieroverride import OverrideRefused, override_tiers
from app.estimating.typedsnapshots import bid_rates, bid_tiers, rate_lines, snapshot_tiers
from app.rules.tracked import Marker, Tracked

pytestmark = pytest.mark.django_db

PIPE, WELD = "SAMPLE Pipefitter", "SAMPLE Welder"
PA, AO, SR = "Pricing Approver", "Authorized Official", "Second Reviewer"


@pytest.fixture(autouse=True)
def step6_stand_in() -> Iterator[None]:
    """As B18a: walk step 6 without T10 lines (AT-S6 Not built yet stand-in)."""
    acceptance.unregister(reconcile.TEST_ID)
    with no_g4_guard():  # B59a: the SAMPLE bid has no Q4 payment type
        yield
    reconcile.load()


@pytest.fixture
def team() -> Team:
    return Team()


@pytest.fixture
def scope_map(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setitem(steps.OUTPUT_PROBES, "scope_map", lambda bid: True)
    yield


def _money(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE)


def _rate(bid: Bid, key: str = PIPE) -> BidRate:
    return next(r for r in bid_rates(bid) if r.key == key)


def _base(row: BidRate, name: str = "base_rate") -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _cards(team: Team) -> None:
    """The first company card took effect yesterday, so a second one can start today."""
    yesterday = date.today() - timedelta(days=1)
    _card(team.admin, yesterday, [(PIPE, "40", "10", "30")], "SAMPLE card 1")


def _new_card(team: Team, rows: list[tuple[str, str, str, str]]) -> None:
    _card(team.admin, date.today(), rows, "SAMPLE card 2")


def test_at_c10_company_default_change(team: Team, scope_map: None) -> None:
    _cards(team)
    bid = _bid(team, "SAMPLE-B57B-C10")
    _price_approved(team, bid)
    assert _active(bid, 6) and _active(bid, 7)

    _new_card(team, [(PIPE, "45", "10", "30")])  # the company changes its rate card mid-bid
    assert _base(_rate(bid)).value == Decimal("40")  # no silent change (G-10)
    assert _base(_rate(bid), "company_base_rate").value == Decimal("40")
    assert _active(bid, 6) and _active(bid, 7)
    assert any(PIPE in line for line in refresh.pending(bid))

    with pytest.raises(RefreshRefused, match="Bid Manager"):
        refresh.refresh_from_company(bid, by=team.estimator)

    result = refresh.refresh_from_company(bid, by=team.manager)
    assert _base(_rate(bid)).value == Decimal("45")
    assert _base(_rate(bid), "company_base_rate").value == Decimal("45")
    assert _rate(bid).card_name == "SAMPLE card 2"
    assert result.change is not None and result.change.trigger == ChangeTrigger.PRICE_CHANGE
    assert not _active(bid, 6) and not _active(bid, 7)  # affected approvals cleared (7.3)
    states = {s.step_id: s.state for s in BidStep.objects.filter(bid=bid, step_id__in=(6, 7))}
    assert states == {6: StepState.REOPENED, 7: StepState.REOPENED}
    logged = ChangeLog.objects.filter(
        record_type="estimating.BidRate", bid_id=str(bid.bid_id), reason=refresh.REASON
    )
    assert logged.filter(person=str(team.manager.pk)).exists()  # the refresh is logged
    assert not any(PIPE in line for line in refresh.pending(bid))

    again = refresh.refresh_from_company(bid, by=team.manager)  # nothing new: no reopen
    assert again.change is None and not again.updated


def test_at_c14_bid_labor_rates(team: Team) -> None:
    _cards(team)
    bid, other = _bid(team, "SAMPLE-B57B-C14A"), _bid(team, "SAMPLE-B57B-C14B")
    row = _rate(bid)  # a new bid copies the company rates
    assert (_base(row).value, row.source) == (Decimal("40"), "Company rate card")

    with pytest.raises(RateRefused, match="reason"):
        bidrates.change_rate(bid, PIPE, by=team.estimator, reason=" ", base_rate=_money("48"))
    with pytest.raises(RateRefused, match="bid team"):
        bidrates.change_rate(bid, PIPE, by=team.outsider, reason="x", base_rate=_money("48"))
    with pytest.raises(RateRefused, match="negative"):
        bidrates.change_rate(bid, PIPE, by=team.estimator, reason="x", base_rate=_money("-1"))

    why = "SAMPLE project labor agreement"
    bidrates.change_rate(bid, PIPE, by=team.estimator, reason=why, base_rate=_money("48"))
    row = _rate(bid)
    assert _base(row).value == Decimal("48") and row.source == "Bid rate"
    assert _base(row).source_ref == f"Bid rate: {why}" and _base(row).as_of == date.today()
    assert row.updated_by == team.estimator
    assert _base(row, "company_base_rate").value == Decimal("40")  # company value beside
    assert rate_lines(bid)[0]["company"].startswith("Company: ")
    assert rate_lines(other)[0]["company"] == ""
    assert [r.key for r in bidrates.changed_rates(bid)] == [PIPE]
    assert _base(_rate(other)).value == Decimal("40")  # that bid only
    company = ratecards.rates_in_effect(UNIT, date.today(), "Labor")
    assert company[0].base_rate.value == Decimal("40")  # never the company rate card

    _new_card(team, [(PIPE, "45", "10", "30"), (WELD, "42", "9", "30")])
    result = refresh.refresh_from_company(bid, by=team.manager)
    row = _rate(bid)
    assert _base(row).value == Decimal("48")  # the bid value is kept through a refresh
    assert _base(row, "company_base_rate").value == Decimal("45")
    assert _base(_rate(bid, WELD)).value == Decimal("42")  # new classification added
    assert any(PIPE in k for k in result.kept)
    refresh.refresh_from_company(other, by=team.manager)
    assert _base(_rate(other)).value == Decimal("45")  # unchanged rows take the new value

    bidrates.reset_rate(bid, PIPE, by=team.estimator)
    row = _rate(bid)
    assert (_base(row).value, row.source) == (Decimal("45"), "Company rate card")
    assert bidrates.changed_rates(bid) == []


def _company_tiers(team: Team) -> None:
    data = {"lower_1": "0", "upper_1": "10000", "approver_1": PA,
            "lower_2": "10000", "upper_2": "", "approver_2": AO}  # fmt: skip
    asked = thresholds.request_tiers(team.admin, UNIT, thresholds.tiers_from_form(data), "SAMPLE")
    thresholds.approve(team.compliance, asked.pk)


def _tiers(*rows: tuple[str, str, str]) -> list[thresholds.TierInput]:
    data: dict[str, str] = {}
    for n, (lower, upper, who) in enumerate(rows, start=1):
        data |= {f"lower_{n}": lower, f"upper_{n}": upper, f"approver_{n}": who}
    return thresholds.tiers_from_form(data)


def test_b57b_threshold_override_never_below_the_company_table(team: Team) -> None:
    _company_tiers(team)
    bid = _bid(team, "SAMPLE-B57B-OV")
    evidence = str(_file(bid, "SAMPLE-override-approval.pdf", team.manager).pk)
    stricter = _tiers(("0", "5000", PA), ("5000", "", AO))

    with pytest.raises(OverrideRefused, match="Bid Manager"):
        override_tiers(bid, stricter, reason="SAMPLE", file_id=evidence, by=team.estimator)
    with pytest.raises(OverrideRefused, match="reason"):
        override_tiers(bid, stricter, reason="", file_id=evidence, by=team.manager)
    with pytest.raises(OverrideRefused, match="evidence"):
        override_tiers(bid, stricter, reason="SAMPLE", file_id="999999", by=team.manager)
    lower = _tiers(("0", "20000", PA), ("20000", "", AO))
    with pytest.raises(OverrideRefused, match="below the company table's Authorized Official"):
        override_tiers(bid, lower, reason="SAMPLE", file_id=evidence, by=team.manager)
    other = _tiers(("0", "", SR))
    with pytest.raises(OverrideRefused, match="not an approver in the company table"):
        override_tiers(bid, other, reason="SAMPLE", file_id=evidence, by=team.manager)
    assert [t.provenance for t in bid_tiers(bid)] == ["CompanyDefault", "CompanyDefault"]

    row = override_tiers(
        bid, stricter, reason="SAMPLE owner asks for earlier sign-off", file_id=evidence,
        by=team.manager,
    )  # fmt: skip
    assert row.designation == "Bid Manager" and row.evidence_id == int(evidence)
    tiers = bid_tiers(bid)
    assert [t.provenance for t in tiers] == ["UserEntered", "UserEntered"]
    assert getattr(tiers[0], "upper_amount").value == Decimal("5000")  # noqa: B009
    assert capturegates.material(bid, _money("7000")).approver == AO
    assert len(snapshot_tiers(bid)) == 2  # the company snapshot stays beside the override
