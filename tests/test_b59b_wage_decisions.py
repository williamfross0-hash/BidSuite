"""B59b: wage decisions and gate G-5 (design 7.4d, 4D.4 C, 4D.5 G-5, 4D.6 wage_decision /
wage_rate). SAMPLE data only: no real wage decision, locality or rate.

Done when: test_at_c5_wage_classification and test_at_e10_wage_classification pass.
"""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from django.utils import timezone
from test_b17c2b_typed_snapshots import _card
from test_b18a_steps import Team, _accept, _active, _bid, _price_approved, _through, no_g4_guard
from test_b19a_grids import _file
from test_b20a_estimate import WAGE, _calc, _item
from test_b58a_regulatory import _baseline, _verify

from app.estimating import acceptance, estimate, evaluation, reconcile, regulatory, steps
from app.estimating import wagedecisions as wd
from app.estimating.estimate import save_line
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, BidStep, ChangeEvent, EstimateLine, StepState, WageDecision
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
OTHER = "SAMPLE Boilermaker"  # a class the SAMPLE decision does not list


@pytest.fixture(autouse=True)
def step6_stand_in() -> Iterator[None]:
    """AT-S6 and G-4 stand-ins (B18a): these tests walk the steps without T10 lines or a
    Q4 payment type; G-5 stays registered."""
    acceptance.unregister(reconcile.TEST_ID)
    with no_g4_guard():
        yield
    reconcile.load()


@pytest.fixture
def team() -> Team:
    t = Team()
    _card(t.admin, timezone.localdate(), [(WAGE, "40", "10", "30")], "SAMPLE card")
    return t


@pytest.fixture
def scope_map(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setitem(steps.OUTPUT_PROBES, "scope_map", lambda bid: True)
    yield


def _money(v: str) -> Tracked:
    return Tracked(Decimal(v), Marker.NONE, source_ref="SAMPLE wage decision text")


def _decision(bid: Bid, team: Team, *, governing: bool = True) -> WageDecision:
    """SAMPLE-WD-0001 / Mod 0 with WAGE at 42 + 11, checked and (optionally) Governing."""
    d = wd.add_decision(
        bid,
        by=team.estimator,
        identifier="SAMPLE-WD-0001",
        modification_no="0",
        locality="SAMPLE County",
        construction_type="Building",
        source_url="https://sam.gov/SAMPLE",
    )
    wd.add_rate(d, WAGE, by=team.estimator, base_rate=_money("42"), fringe=_money("11"))
    wd.record_check(d, by=team.lead)
    if governing:
        file = _file(bid, "SAMPLE-determination.pdf", team.lead)
        wd.determine(d, by=team.lead, authority="SAMPLE: published before bid opening",
                     file_id=str(file.pk))  # fmt: skip
        d.refresh_from_db()
    return d


def _line(bid: Bid, team: Team, item_id: str, text: str, wage_class: str = WAGE) -> EstimateLine:
    texts = {"wage_class": wage_class, "wage_decision": text}
    return save_line(bid, item_id, _calc(texts=texts), by=team.estimator)


def _labor(line: EstimateLine) -> Tracked:
    line.refresh_from_db()
    t: Tracked = getattr(line, "labor_cost")  # noqa: B009 (TrackedField property)
    return t


def test_at_e10_wage_classification(team: Team) -> None:
    """AT-E10: a line with a classification not in the governing decision shows labor cost
    Unknown; a mapped line takes base rate and fringe from the decision (7.4d rule 1)."""
    bid = _bid(team, "SAMPLE-B59B-E10")
    _item(bid, team, "MP-EST-0001")
    _item(bid, team, "MP-EST-0002")
    d = _decision(bid, team, governing=False)
    label = "SAMPLE-WD-0001 / Mod 0"

    mapped = _line(bid, team, "MP-EST-0001", label)
    labor = _labor(mapped)  # 60 h x (42 + 11) x 1.30 (burden from the bid rate row)
    assert (labor.value, labor.marker) == (Decimal("4134"), Marker.NONE)
    rate = estimate.line_rate(bid, WAGE, label)
    assert rate.base_rate.source_ref == "SAMPLE wage decision text"

    unmapped = _line(bid, team, "MP-EST-0002", label, wage_class=OTHER)
    assert _labor(unmapped).marker is Marker.UNKNOWN
    reason = estimate.line_rate(bid, OTHER, label).base_rate.reason or ""
    assert f"classification {OTHER} not in wage decision {label}" in reason

    with pytest.raises(GridInputError) as refused:  # rule 4: an unknown value is an error
        _line(bid, team, "MP-EST-0001", "SAMPLE-WD-9999 / Mod 0")
    assert "wage_decision" in refused.value.errors

    reasons = wd.problems(bid)
    assert any("no Governing wage decision" in r for r in reasons)
    assert any("T5 MP-EST-0001: SAMPLE-WD-0001 / Mod 0 is Proposed" in r for r in reasons)

    file = _file(bid, "SAMPLE-determination.pdf", team.lead)
    wd.determine(d, by=team.lead, authority="SAMPLE authority", file_id=str(file.pk))
    reasons = wd.problems(bid)
    assert reasons == [
        f"T5 MP-EST-0002: classification {OTHER} not in {label}: labor cost Unknown (G-5)"
    ]
    gate = {g.check_id: g for g in evaluation.evaluate(bid).gates}[wd.GATE_ID]
    assert gate.outcome.startswith("Not verified")

    _line(bid, team, "MP-EST-0002", label)  # mapped now
    assert wd.problems(bid) == []
    assert {g.check_id: g for g in evaluation.evaluate(bid).gates}[wd.GATE_ID].outcome == ("Passed")


def test_at_c5_wage_classification(team: Team, scope_map: None) -> None:
    """AT-C5 (4D.5 G-5): an unmapped classification makes labor cost Unknown and step 6
    fails; with every class mapped G-5 no longer holds step 6."""
    bid = _bid(team, "SAMPLE-B59B-C5")
    _through(team, bid, 5)
    _item(bid, team, "MP-EST-0001")
    _decision(bid, team)
    line = _line(bid, team, "MP-EST-0001", "SAMPLE-WD-0001 / Mod 0", wage_class=OTHER)
    assert _labor(line).marker is Marker.UNKNOWN

    result = _accept(team, bid, 6)
    assert not result.ok
    assert any(r.startswith("G-5: T5 MP-EST-0001: classification") for r in result.reasons)

    _line(bid, team, "MP-EST-0001", "SAMPLE-WD-0001 / Mod 0")
    result = _accept(team, bid, 6)
    assert not any(r.startswith("G-5") for r in result.reasons)


def test_b59b_modification_chain(team: Team, scope_map: None) -> None:
    """7.4d rule 3: a modification is a new Proposed row; lines on the old decision are
    flagged, the wage-change reopen fires and the price approval is cleared; it governs only
    by a determination with a verified timing check (rule 2)."""
    bid = _bid(team, "SAMPLE-B59B-MOD")
    _price_approved(team, bid)
    assert _active(bid, 7)
    _item(bid, team, "MP-EST-0001")
    old = _decision(bid, team)
    _line(bid, team, "MP-EST-0001", "SAMPLE-WD-0001 / Mod 0")
    assert wd.reprice_lines(bid) == []

    with pytest.raises(GridInputError, match="bid team"):
        wd.receive_modification(old, by=team.outsider, modification_no="1")
    new = wd.receive_modification(old, by=team.estimator, modification_no="1")
    assert (new.status, new.supersedes_id) == ("Proposed", old.pk)
    change = ChangeEvent.objects.get(bid=bid)
    assert change.trigger == "Wage change" and {3, 6} <= set(change.steps_reopened)
    assert not _active(bid, 7)  # the Pricing Approver's approval is cleared
    assert BidStep.objects.get(bid=bid, step_id=6).state == StepState.REOPENED
    assert wd.reprice_lines(bid) == ["MP-EST-0001"]
    reasons = wd.problems(bid)
    assert f"T5 MP-EST-0001: {wd.REPRICE} (SAMPLE-WD-0001 / Mod 0)" in reasons
    assert any("Mod 1: modification awaits" in r for r in reasons)
    with pytest.raises(GridInputError):  # the chain is linear
        wd.receive_modification(old, by=team.estimator, modification_no="2")

    file = _file(bid, "SAMPLE-SF30.pdf", team.lead)
    with pytest.raises(GridInputError, match="Contracts Lead"):
        wd.determine(new, by=team.estimator, authority="x", file_id=str(file.pk))
    with pytest.raises(GridInputError) as refused:  # no timing check yet
        wd.determine(new, by=team.lead, authority="SAMPLE", file_id=str(file.pk))
    assert "timing_check" in refused.value.errors
    _baseline(bid, team)
    check = regulatory.add_check(bid, "WageDecision", "SAMPLE 29 CFR 1.6(c)", by=team.lead)
    _verify(check, team, verified_value="SAMPLE-WD-0001 / Mod 1")
    check.refresh_from_db()
    wd.determine(new, by=team.lead, authority="SAMPLE: published before bid opening",
                 file_id=str(file.pk), timing_check=check)  # fmt: skip
    old.refresh_from_db()
    new.refresh_from_db()
    assert (old.status, new.status) == ("Superseded", "Governing")

    wd.add_rate(new, WAGE, by=team.estimator, base_rate=_money("43"), fringe=_money("11"))
    wd.record_check(new, by=team.lead)
    line = _line(bid, team, "MP-EST-0001", "SAMPLE-WD-0001 / Mod 1")  # re-priced
    assert _labor(line).value == Decimal("4212")  # 60 h x (43 + 11) x 1.30
    assert wd.reprice_lines(bid) == [] and wd.problems(bid) == []


def test_b59b_unchecked_decision_and_refusals(team: Team) -> None:
    """4D.4 C: required fields; a decision is Not verified until checked; only the bid
    team records; a bid with no wage decision is untouched by G-5 (B20a behaviour)."""
    bid = _bid(team, "SAMPLE-B59B-REF")
    _item(bid, team, "MP-EST-0001")
    line = _line(bid, team, "MP-EST-0001", "SAMPLE free text")  # no decisions: not triggered
    assert _labor(line).value == Decimal("3900") and wd.problems(bid) == []

    with pytest.raises(GridInputError) as refused:
        wd.add_decision(bid, by=team.estimator, identifier="", modification_no="0",
                        locality="", construction_type="Heavy")  # fmt: skip
    assert {"identifier", "locality"} <= set(refused.value.errors)
    with pytest.raises(GridInputError, match="bid team"):
        wd.add_decision(bid, by=team.outsider, identifier="SAMPLE-WD-2", modification_no="0",
                        locality="SAMPLE", construction_type="Heavy")  # fmt: skip
    d = wd.add_decision(bid, by=team.estimator, identifier="SAMPLE-WD-2", modification_no="0",
                        locality="SAMPLE", construction_type="Heavy")  # fmt: skip
    with pytest.raises(GridInputError, match="already recorded"):
        wd.add_decision(bid, by=team.estimator, identifier="SAMPLE-WD-2", modification_no="0",
                        locality="SAMPLE", construction_type="Heavy")  # fmt: skip
    wd.add_rate(d, WAGE, by=team.estimator, base_rate=_money("42"), fringe=_money("11"))
    rate = estimate.line_rate(bid, WAGE, "SAMPLE-WD-2 / Mod 0")
    assert rate.base_rate.marker is Marker.NOT_VERIFIED  # not checked yet
    assert any(r.startswith("SAMPLE-WD-2 / Mod 0: Not verified") for r in wd.problems(bid))
    # the earlier free-text line now names no recorded decision
    assert any("wage decision SAMPLE free text not recorded" in r for r in wd.problems(bid))
