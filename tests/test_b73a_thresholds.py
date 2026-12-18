"""B73a: the 4D.4 D threshold table and the bid's expected award date (AT-C15), and the
certified-data threshold row of the 7.5b data decision in gate G-16 (AT-CP3, second half).
SAMPLE bids, people, deviations and amounts only; the seeded rows are the design's
suggested examples, Not verified."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from test_b18a_steps import Team, _bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b50_cost_proposal import _check, _cost_bid, _elements, _gate, _money
from test_b72b_discussion_cas import _baseline

from app.estimating import costproposal, regulatory, thresholds
from app.estimating.acceptance import Outcome
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, RegulatoryThreshold
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db

KEY = "SAMPLE subcontracting plan"
DEVIATION = "SAMPLE agency class deviation 2026-01"
ECFR = "https://www.ecfr.gov/current/title-48/SAMPLE"


def today() -> date:
    """The date now, read per call (a run may cross midnight UTC)."""
    return date.today()


def _row(team: Team, amount: str, start: date, **more: object) -> RegulatoryThreshold:
    values: dict[str, object] = {
        "key": KEY,
        "amount": _money(amount, "SAMPLE table entry"),
        "date_rule": "Contracts awarded on or after",
        "effective_from": start,
        "citation": "SAMPLE FAR 19.000",
    }
    return thresholds.add_row(team.admin, **(values | more))  # type: ignore[arg-type]


def _checked(team: Team, row: RegulatoryThreshold) -> RegulatoryThreshold:
    return thresholds.record_check(
        team.admin, row.pk, official_source="eCFR", url=ECFR, checked_date=today()
    )


def _award(bid: Bid, team: Team, day: date) -> None:
    thresholds.record_award_date(bid, day, by=team.lead, source_ref="SAMPLE section L")


def test_at_c15_threshold_table(team: Team) -> None:
    """AT-C15: two bids with different baselines or award dates pick different rows for the
    same threshold key; a row with no check stays Not verified."""
    old = _checked(team, _row(team, "700000", date(2020, 1, 1)))
    new = _row(team, "900000", date(2025, 10, 1))
    deviated = _row(
        team, "950000", date(2025, 10, 1), baseline_basis="Agency class deviation",
        deviation=DEVIATION,
    )  # fmt: skip

    early, late, deviation = (_bid(team, f"SAMPLE-C15-{n}") for n in "ABC")
    # No baseline and no award date: nothing is picked and the amount is Unknown.
    unknown = thresholds.pick(early, KEY)
    assert unknown.row is None and unknown.amount.marker is Marker.UNKNOWN
    assert unknown.reasons == (thresholds.NO_BASELINE, thresholds.NO_AWARD_DATE)

    for bid in (early, late):
        _baseline(bid, team)
    regulatory.record_baseline(
        deviation, basis="Agency class deviation", deviation=DEVIATION,
        deviation_date=date(2026, 1, 15), source_ref="SAMPLE section I", by=team.lead,
    )  # fmt: skip
    _award(early, team, date(2024, 6, 1))
    _award(late, team, date(2026, 3, 1))
    _award(deviation, team, date(2026, 3, 1))

    # Same key, different award dates → different rows; same date, different baseline too.
    picked = {b.bid_no: thresholds.pick(b, KEY) for b in (early, late, deviation)}
    assert picked["SAMPLE-C15-A"].row == old
    assert picked["SAMPLE-C15-B"].row == new
    assert picked["SAMPLE-C15-C"].row == deviated
    # The checked row's amount is usable; an unchecked row stays Not verified.
    assert picked["SAMPLE-C15-A"].amount == Tracked(
        Decimal("700000"), Marker.NONE, source_ref=ECFR, as_of=today()
    )
    assert picked["SAMPLE-C15-A"].reasons == ()
    for no in ("SAMPLE-C15-B", "SAMPLE-C15-C"):
        assert picked[no].amount.marker is Marker.NOT_VERIFIED
        assert picked[no].reasons[0].startswith(thresholds.NOT_CHECKED)
    assert thresholds.state(new)[0] is Marker.NOT_VERIFIED

    # A date before every row: no row in effect (Unknown, never a fallback amount).
    _award(early, team, date(2019, 1, 1))
    assert thresholds.pick(early, KEY).row is None
    assert thresholds.pick(early, KEY).amount.marker is Marker.UNKNOWN

    # The seeded design examples are suggested and Not verified.
    seeded = RegulatoryThreshold.objects.filter(suggested=True)
    assert seeded.count() == 6 and seeded.filter(created_by__isnull=True).count() == 6
    assert all(thresholds.state(r)[0] is Marker.NOT_VERIFIED for r in seeded)
    certified = seeded.get(key=thresholds.CERTIFIED_DATA)
    stored = thresholds.amount_of(certified)
    assert (stored.value, stored.marker) == (Decimal("10000000"), Marker.NOT_VERIFIED)

    # Refusals: only an Administrator changes the table; a check needs its source fields;
    # only the bid team records the award date, with its source.
    with pytest.raises(GridInputError, match="Administrator"):
        thresholds.add_row(team.lead, key=KEY, amount=_money("1"))
    with pytest.raises(GridInputError) as refused:
        thresholds.add_row(
            team.admin, key=" ", amount=Tracked.unknown("SAMPLE"), deviation="SAMPLE",
            date_rule="Sometime",
        )  # fmt: skip
    assert set(refused.value.errors) == {"key", "deviation", "date_rule", "amount"}
    with pytest.raises(GridInputError) as refused:
        thresholds.record_check(
            team.admin, new.pk, official_source="", url="https://example.test/SAMPLE",
            checked_date=today() + timedelta(days=1),
        )  # fmt: skip
    assert set(refused.value.errors) == {"official_source", "url", "checked_date"}
    with pytest.raises(GridInputError, match="bid team"):
        thresholds.record_award_date(late, today(), by=team.admin, source_ref="SAMPLE")
    with pytest.raises(GridInputError, match="source_ref") as no_source:
        thresholds.record_award_date(late, today(), by=team.lead)
    assert set(no_source.value.errors) == {"source_ref"}


def test_at_cp3_data_threshold_row(team: Team) -> None:
    """AT-CP3 (second half): the data threshold used is the table row for the bid's
    baseline and expected award date; the data decision records it and G-16 clears only
    while that row is checked and still the one the bid picks."""
    bid = _cost_bid(team, "SAMPLE-CP3-ROW")
    _elements(bid, team, rate=_money("0.15", "SAMPLE forward-pricing basis"))
    check = str(_check(bid, team, "No").check_id)

    # No baseline or award date: the decision records no row; G-16 names the line.
    costproposal.decide_data_requirement(bid, "Other data", check, by=team.lead)
    assert costproposal.proposal(bid).data_threshold is None  # type: ignore[union-attr]
    held = _gate(bid)
    assert (held.outcome, held.reasons) == (Outcome.NOT_VERIFIED, (costproposal.THRESHOLD_LINE,))

    _baseline(bid, team)
    _award(bid, team, date(2026, 9, 1))
    costproposal.decide_data_requirement(bid, "Other data", check, by=team.lead)
    seeded = RegulatoryThreshold.objects.get(suggested=True, key=thresholds.CERTIFIED_DATA)
    assert costproposal.proposal(bid).data_threshold == seeded  # type: ignore[union-attr]
    # The seeded row is Not verified, so G-16 stays Not verified with the reason.
    held = _gate(bid)
    assert held.outcome is Outcome.NOT_VERIFIED
    assert held.reasons[0].startswith("Certified-data threshold row Not verified: threshold")

    _checked(team, seeded)
    assert _gate(bid).outcome is Outcome.PASSED

    # An award date before 1 July 2026 picks an earlier row of the same key:
    # the recorded decision no longer matches and must be recorded again.
    before = thresholds.add_row(
        team.admin, key=thresholds.CERTIFIED_DATA, amount=_money("2000000", "SAMPLE"),
        date_rule="Contracts awarded on or after", effective_from=date(2018, 7, 1),
        citation="SAMPLE earlier threshold",
    )  # fmt: skip
    _award(bid, team, date(2026, 3, 1))
    assert _gate(bid).reasons == (costproposal.THRESHOLD_MOVED,)
    costproposal.decide_data_requirement(bid, "Other data", check, by=team.lead)
    assert costproposal.proposal(bid).data_threshold == before  # type: ignore[union-attr]
    assert _gate(bid).outcome is Outcome.NOT_VERIFIED
    _checked(team, before)
    assert _gate(bid).outcome is Outcome.PASSED
