"""B67a: takeoff intake defaults, waste-factor table, metric units (design 8.1 step 1, 8.2,
8.3b; AT-T11, AT-T12, AT-T13).

Done when: AT-T11 (test_at_t11_intake_defaults), AT-T12 (test_at_t12_waste_factors) and
AT-T13 (test_at_t13_metric_bid_from_intake) pass. All data is SAMPLE.
"""

from decimal import Decimal

import pytest
from test_b18a_steps import Team, _bid
from test_b34_takeoff import P0, team  # noqa: F401
from test_b35a_measure import METRIC_PLAN, PLAN, _pts, _q, _register, _save

from app.core import costcodes, intakedefaults
from app.core.companysettings import SettingRefused
from app.estimating.models import Bid
from app.estimating.workbooklive import lists
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import intake, waste
from app.takeoff.contracts import Point
from app.takeoff.detail import quantity_with_waste, save_line
from app.takeoff.models import AssumptionChangeRefused, DetailLine, TakeoffAssumption
from app.takeoff.register import record_scale_check


def _n(value: str) -> Tracked:
    return Tracked(Decimal(value), Marker.NONE, source_ref="SAMPLE entry")


def _w(line: DetailLine) -> Tracked:
    value: Tracked = getattr(line, "waste")  # noqa: B009
    return value


def _defaults(people: Team, **answers: str) -> None:
    intakedefaults.set_defaults(
        people.admin, answers, _n("0.02"), "SAMPLE company defaults", known_keys=intake.KEYS
    )


def _line(bid: Bid, people: Team, package: str, unit: str, **kw: object) -> DetailLine:
    return save_line(
        bid, package=package, description=f"SAMPLE {package} {unit}", method="Counted",
        unit=unit, raw_quantity=_n("100"), confidence="High", by=people.manager, **kw,  # type: ignore[arg-type]
    )  # fmt: skip


@pytest.mark.django_db
def test_at_t11_intake_defaults(team: Team) -> None:  # noqa: F811
    _defaults(team, scope="All divisions shown", role="Prime", basics="", output="SAMPLE Excel")
    bid = _bid(team, "SAMPLE-B67-1")
    row = intake.open_intake(bid, units="Imperial", by=team.estimator)
    tol: Tracked = getattr(row, "tolerance")  # noqa: B009
    assert (tol.value, tol.source_ref) == (Decimal("0.02"), "company default")  # 8.3b
    intake.answer(bid, "scope", "SAMPLE Divisions 22 and 23 only", by=team.estimator)

    written = intake.use_defaults_for_the_rest(bid, by=team.estimator)
    assert sorted(a.question for a in written) == ["output", "role"]  # blank basics = no default
    got = intake.answers(bid)
    assert got["scope"].answer == "SAMPLE Divisions 22 and 23 only"  # an answer is kept
    assert (got["role"].answer, got["role"].source) == ("Prime", "company default")
    rows = list(TakeoffAssumption.objects.filter(bid=bid).order_by("number"))
    assert [(r.number, r.topic, r.text, r.source) for r in rows] == [
        (1, "Bidding role", "Prime", "company default"),
        (2, "Output preferences", "SAMPLE Excel", "company default"),
    ]
    with pytest.raises(AssumptionChangeRefused):
        rows[0].save()

    # with no default and no answer, intake cannot be completed
    with pytest.raises(intake.IntakeRefused, match="unanswered: Project basics, Units and"):
        intake.complete(bid, by=team.estimator)
    for key, _label in intake.QUESTIONS:
        if key not in intake.answers(bid):
            intake.answer(bid, key, f"SAMPLE {key}", by=team.estimator)
    with pytest.raises(intake.IntakeRefused, match="no cost-code system is saved"):  # 4D.3
        intake.complete(bid, by=team.estimator)
    costcodes.choose_masterformat(team.admin, "SAMPLE choice")
    done = intake.complete(bid, by=team.estimator)
    assert done.completed_by == team.estimator and done.cost_code_version is not None
    with pytest.raises(intake.IntakeRefused, match="already complete"):
        intake.complete(bid, by=team.estimator)


@pytest.mark.django_db
def test_intake_defaults_are_company_settings(team: Team) -> None:  # noqa: F811
    assert intakedefaults.answers() == {}
    assert intakedefaults.scale_tolerance().marker is Marker.UNKNOWN  # 8.3b: until set
    with pytest.raises(SettingRefused, match="only an Administrator"):
        intakedefaults.set_defaults(team.estimator, {}, _n("0.02"), "x", known_keys=intake.KEYS)
    with pytest.raises(SettingRefused, match="not an intake question: colour"):
        intakedefaults.set_defaults(team.admin, {"colour": "x"}, _n("0.02"), "x",
                                    known_keys=intake.KEYS)  # fmt: skip
    with pytest.raises(SettingRefused, match="needs a reason"):
        intakedefaults.set_defaults(team.admin, {}, _n("0.02"), " ", known_keys=intake.KEYS)
    _defaults(team, scope="All divisions shown")
    _defaults(team, scope="SAMPLE v2")
    assert intakedefaults.answers() == {"scope": "SAMPLE v2"}
    assert intakedefaults.current() is not None and intakedefaults.current().version == 2  # type: ignore[union-attr]
    bid = _bid(team, "SAMPLE-B67-2")
    intake.open_intake(bid, units="Metric", by=team.estimator)
    with pytest.raises(intake.IntakeRefused, match="already open"):
        intake.open_intake(bid, units="Metric", by=team.estimator)
    with pytest.raises(intake.IntakeRefused, match="not an intake question"):
        intake.answer(bid, "colour", "x", by=team.estimator)


@pytest.mark.django_db
def test_at_t12_waste_factors(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B67-3")
    intake.open_intake(bid, units="Imperial", by=team.estimator)
    for prefix in ("MECH", "PLMB"):
        intake.add_package(bid, prefix=prefix, scope_description=f"SAMPLE {prefix}",
                           by=team.estimator)  # fmt: skip
    before = _line(bid, team, "MECH", "LF")  # no table yet: waste stays blank (Unknown)
    typed = _line(bid, team, "MECH", "LF", waste=_n("0.2"))
    assert waste.is_blank(_w(before)) and quantity_with_waste(before).marker is Marker.UNKNOWN

    for package, unit, value in (("", "", "0.10"), ("MECH", "", "0.05"), ("", "LF", "0.07"),
                                 ("MECH", "LF", "0.03")):  # fmt: skip
        waste.set_factor(bid, package=package, unit=unit, waste=_n(value), by=team.estimator)
    # a new line with a blank waste takes the most specific row
    for package, unit, value in (("MECH", "LF", "0.03"), ("MECH", "EA", "0.05"),
                                 ("PLMB", "LF", "0.07"), ("PLMB", "EA", "0.10")):  # fmt: skip
        got = _w(_line(bid, team, package, unit))
        assert got.value == Decimal(value), (package, unit)
        assert (got.source_ref or "").startswith("Waste-factor table (8.3b)")
    # Fill blank waste fills the earlier blank line and leaves the typed waste unchanged
    assert [ln.pk for ln in waste.fill_blank_waste(bid, by=team.estimator)] == [before.pk]
    assert _w(DetailLine.objects.get(pk=before.pk)).value == Decimal("0.03")
    assert _w(DetailLine.objects.get(pk=typed.pk)).value == Decimal("0.2")
    assert quantity_with_waste(DetailLine.objects.get(pk=before.pk)).value == Decimal(103)
    assert waste.fill_blank_waste(bid, by=team.estimator) == []
    # changing a row changes later fills only
    waste.set_factor(bid, package="MECH", unit="LF", waste=_n("0.04"), by=team.estimator)
    assert len(waste.factors(bid)) == 4
    assert _w(DetailLine.objects.get(pk=before.pk)).value == Decimal("0.03")

    for kw, why in (
        ({"package": "HVAC", "unit": ""}, "not a quote package"),
        ({"package": "", "unit": "FT"}, "unit must be blank"),
    ):
        with pytest.raises(waste.WasteRefused, match=why):
            waste.set_factor(bid, waste=_n("0.1"), by=team.estimator, **kw)
    with pytest.raises(waste.WasteRefused, match="0 % or more"):
        waste.set_factor(bid, package="", unit="EA", waste=Tracked.unknown("x"), by=team.manager)
    with pytest.raises(intake.IntakeRefused, match="prefix 'MECHANICAL'"):
        intake.add_package(bid, prefix="MECHANICAL", scope_description="x", by=team.estimator)
    with pytest.raises(intake.IntakeRefused, match="no cost-code list is loaded"):
        intake.add_package(bid, prefix="EL", scope_description="x", cost_code="26", by=team.manager)


@pytest.mark.django_db
def test_at_t13_metric_bid_from_intake(team: Team) -> None:  # noqa: F811
    sheet = _register(team, METRIC_PLAN)
    bid = sheet.bid
    intake.open_intake(bid, units="Metric", by=team.estimator)
    with pytest.raises(intake.IntakeRefused, match="tolerance"):  # company tolerance not set
        intake.scale_check_input(bid, [P0, P0], stated_scale="1:50", written_value="1270 mm")
    intake.change_intake(bid, tolerance=_n("0.02"), by=team.estimator)
    # a written dimension in mm checks the scale (1:50: 72 pt = 1.27 m)
    entry = intake.scale_check_input(bid, [P0, Point(Decimal(172), Decimal(100))],
                                     stated_scale="1:50", written_value="1270 mm")  # fmt: skip
    assert entry.metric and record_scale_check(sheet, entry, team.manager).result == "Pass"
    with pytest.raises(intake.IntakeRefused, match="cannot change once a sheet"):
        intake.change_intake(bid, units="Imperial", by=team.estimator)
    # lengths, areas and volumes are measured in m, m² and m³
    ln = _save(sheet, team, "Length", {"points": _pts((0, 0), (72, 0))})
    square = _pts((0, 0), (72, 0), (72, 72), (0, 72))
    ar = _save(sheet, team, "Area", {"outline": square, "deductions": []})
    vol = _save(sheet, team, "Volume", {"outline": square}, depth="0.5")
    assert [(m.unit, _q(m).value) for m in (ln, ar, vol)] == [
        ("M", Decimal("1.27")), ("M2", Decimal("1.6129")), ("M3", Decimal("0.8065")),
    ]  # fmt: skip
    # M, M2, M3, KG and TONNE are allowed units
    assert {"M", "M2", "M3", "KG", "TONNE"} <= set(dict(lists())["Unit"])
    for unit in ("KG", "TONNE"):
        assert _line(bid, team, "MECH", unit).unit == unit
    # an Imperial bid's check refuses a value written in mm
    imperial = _register(team, PLAN)
    other = _bid(team, "SAMPLE-B67-4")
    intake.open_intake(other, units="Imperial", by=team.estimator)
    intake.change_intake(other, tolerance=_n("0.02"), by=team.estimator)
    entry = intake.scale_check_input(other, [P0, Point(Decimal(172), Decimal(100))],
                                     stated_scale="1:50", written_value="1270 mm")  # fmt: skip
    assert not entry.metric
    with pytest.raises(ValueError, match="feet and inches"):
        record_scale_check(imperial, entry, team.manager)
