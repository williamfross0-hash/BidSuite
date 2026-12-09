"""B36: Takeoff Detail lines and mechanical piping assemblies (design 8.2, 8.6, 7.4b T4).

Done when: an assembly expands to linked component lines
(test_assembly_expands_to_linked_component_lines). SAMPLE drawings are made by WeasyPrint
(B34/B35a helpers); nothing is real bid data.
"""

from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _pts, _register, _save, _sheet

from app.core.models import Item, ItemOrigin
from app.estimating.models import Rfi
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff.assemblies import (
    TEMPLATES,
    AssemblyRefused,
    add_component,
    change_component,
    expand,
    seed_templates,
)
from app.takeoff.detail import (
    LineRefused,
    change_line,
    line_from_measurement,
    purchase_quantity,
    quantity_with_waste,
    save_line,
    unknown_without_rfi,
)
from app.takeoff.models import AssemblyTemplate, DetailLine


def _q(line: DetailLine) -> Tracked:
    value: Tracked = getattr(line, "raw_quantity")  # noqa: B009
    return value


def _n(value: str) -> Tracked:
    return Tracked(Decimal(value), Marker.NONE, source_ref="SAMPLE entry")


def _run(people: Team) -> DetailLine:
    """A SAMPLE 15 LF measured pipe run (180 pt + 90 pt at 1/4" = 1'-0") as its T4 line."""
    sheet = _sheet(people)
    m = _save(sheet, people, "Length", {"points": _pts((0, 0), (180, 0), (180, 90))},
              description="SAMPLE process gas pipe")  # fmt: skip
    return line_from_measurement(m, confidence="High", by=people.manager, system="SAMPLE PG",
                                 size='2"', material_spec="SAMPLE 316L", schedule_class="10S",
                                 detail="3", location="L1 / A-3")  # fmt: skip


@pytest.mark.django_db
def test_assembly_expands_to_linked_component_lines(team: Team) -> None:  # noqa: F811
    assert seed_templates(by=team.manager) == len(TEMPLATES) == 7
    assert seed_templates(by=team.manager) == 0  # a company's edits are kept
    run = _run(team)
    lines = expand(run, "ASM-PIPE", by=team.manager)

    words = [ln.description for ln in lines]
    assert words == ["Pipe", "Fittings by type (counted from drawing)", "Joints/welds by size",
                     "Supports and hangers", "Insulation and jacketing where shown"]  # fmt: skip
    for ln in lines:
        saved = DetailLine.objects.get(pk=ln.pk)
        assert saved.parent_item_id == run.item_id and saved.template == "ASM-PIPE"
        assert (saved.system, saved.size, saved.schedule_class) == ("SAMPLE PG", '2"', "10S")
        assert saved.package == run.package and saved.item_id != run.item_id
        item = Item.objects.get(bid=run.bid, item_id=saved.item_id)
        assert (item.parent_item_id, item.origin) == (run.item_id, ItemOrigin.TAKEOFF)
    pipe = lines[0]
    assert (pipe.method, pipe.unit, _q(pipe).value) == ("Calculated", "LF", Decimal(15))
    for ln in lines[1:]:  # no ratios in 8.6: Unknown until counted, never zero
        assert _q(ln).marker is Marker.UNKNOWN and ln.method == "Counted"
    assert {ln.item_id for ln in unknown_without_rfi(run.bid)} == {ln.item_id for ln in lines[1:]}
    with pytest.raises(AssemblyRefused, match="already expanded"):
        expand(run, "ASM-PIPE", by=team.manager)
    with pytest.raises(AssemblyRefused, match="itself a component"):
        expand(pipe, "ASM-TUBE", by=team.manager)


@pytest.mark.django_db
def test_service_templates_default_to_service_quote(team: Team) -> None:  # noqa: F811
    seed_templates(by=team.manager)
    performers = {t.template_id: t.performer for t in AssemblyTemplate.objects.all()}
    assert performers["ASM-TEST"] == performers["ASM-CLEAN"] == "Service quote"
    assert performers["ASM-PIPE"] == ""


@pytest.mark.django_db
def test_template_is_editable(team: Team) -> None:  # noqa: F811
    seed_templates(by=team.manager)
    tube = AssemblyTemplate.objects.get(template_id="ASM-TUBE")
    added = add_component(tube, description="SAMPLE purge caps", unit="EA", by=team.manager)
    assert added.position == 5
    change_component(added, by=team.manager, description="SAMPLE purge dams")
    with pytest.raises(AssemblyRefused, match="unit"):
        change_component(added, by=team.manager, unit="BOX")
    lines = expand(_run(team), "ASM-TUBE", by=team.manager)
    assert lines[-1].description == "SAMPLE purge dams"


@pytest.mark.django_db
def test_waste_and_purchase_rounding(team: Team) -> None:  # noqa: F811
    run = _run(team)
    assert quantity_with_waste(run).marker is Marker.UNKNOWN  # blank Waste %: no 8.3b table
    change_line(run, by=team.manager, values={"waste": _n("0.05"),
                "units_per_purchase": _n("21"), "purchase_unit": "21 ft stick"})  # fmt: skip
    assert quantity_with_waste(run).value == Decimal("15.75")
    assert purchase_quantity(run).value == Decimal(1)  # ROUNDUP(15.75 / 21)
    change_line(run, by=team.manager, values={"units_per_purchase": _n("5")})
    assert purchase_quantity(run).value == Decimal(4)  # ROUNDUP(3.15)
    change_line(run, by=team.manager, values={"units_per_purchase": _n("0")})
    assert purchase_quantity(run).marker is Marker.UNKNOWN  # division by zero


@pytest.mark.django_db
def test_raster_confidence_and_rfi_link(team: Team) -> None:  # noqa: F811
    raster = _register(team, "")
    m = _save(raster, team, "Count", {"marks": _pts((5, 5))}, description="SAMPLE valve")
    line = line_from_measurement(m, confidence="High", by=team.manager)
    assert (line.confidence, line.method, line.item_id) == ("Medium", "Counted", m.item_id)
    with pytest.raises(LineRefused, match="not an RFI"):
        change_line(line, by=team.manager, values={"linked_rfi_id": "RFI-SAMPLE-1"})
    rfi = Rfi(bid=line.bid, rfi_id="RFI-SAMPLE-1", origin="Takeoff",
              question="SAMPLE size?", created_by=team.manager)  # fmt: skip
    setattr(rfi, "impact_price", Tracked.unknown("SAMPLE"))  # noqa: B010
    rfi.save()
    unknown = save_line(line.bid, package="MECH", description="SAMPLE hidden run",
                        method="Scaled", unit="LF", raw_quantity=Tracked.unknown("SAMPLE"),
                        confidence="Low", by=team.manager, texts={})  # fmt: skip
    assert [ln.item_id for ln in unknown_without_rfi(line.bid)] == [unknown.item_id]
    change_line(unknown, by=team.manager, values={"linked_rfi_id": "RFI-SAMPLE-1"})
    assert unknown_without_rfi(line.bid) == []


@pytest.mark.django_db
def test_metric_run_components_use_metric_units(team: Team) -> None:  # noqa: F811
    seed_templates(by=team.manager)
    sheet = _sheet(team, "GROUND FLOOR PLAN SCALE 1:50", metric=True)
    m = _save(sheet, team, "Length", {"points": _pts((0, 0), (72, 0))}, description="SAMPLE")
    run = line_from_measurement(m, confidence="Medium", by=team.manager)
    lines = expand(run, "ASM-PIPE", by=team.manager)
    assert (run.unit, _q(run).value) == ("M", Decimal("1.27"))
    assert [ln.unit for ln in lines] == ["M", "EA", "EA", "EA", "M"]
