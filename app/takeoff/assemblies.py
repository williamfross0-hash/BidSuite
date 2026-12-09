"""Mechanical and piping takeoff assemblies (design 8.6; B36).

seed_templates(by=) loads the seven 8.6 templates with their generated component lines,
worded as the 8.6 table words them (once; an existing template ID is left alone, so a
company's edits are kept). add_component() and change_component() edit a template ("Each
template is editable"). expand(parent, template_id, by=) turns one measured run (a Takeoff
Detail line) into its component lines: each gets its own Item ID on the run's package with
Parent Item ID = the run (7.4b T4 "parent for assembly components") and copies the run's
system, size, material/spec, schedule, sheet, detail and location.

TODO(design): 8.6 gives no ratios (hangers per foot, welds per joint). Built: a component
marked takes_measured copies the run's quantity (Calculated); every other component starts
Unknown ("count from drawing", Counted), never zero, and is listed by
detail.unknown_without_rfi until a person enters it.
TODO(design): 8.6 names no units for the component lines. Built choices: LF for runs,
insulation and duct, EA for counted items, LS for rigging, startup, test medium and the
cleaning scope, HR for test duration; on a metric run LF/SF/CY become M/M2/M3.
TODO(design): whether the measured run line is itself priced once expanded (Pipe LF would
then be counted twice) is not stated; the run line is left as it is.
TODO(design): 1A/8.6 do not say whether the templates load for every company or only with
the example content pack, nor who calls seed_templates (install, wizard or a command).
TODO(design): 8.6 "These lines default to performer 'service quote'": the template keeps
the performer; the T5 locks (7.4f, AT-SC6) and the pre-quote ROM (7.4g) are estimate-side
blocks. Template IDs (ASM-*) are a build choice.
"""

from django.db import transaction

from app.core.models import User
from app.rules.tracked import Tracked
from app.takeoff.detail import LineRefused, save_line
from app.takeoff.models import UNITS, AssemblyComponent, AssemblyTemplate, DetailLine

SERVICE_QUOTE = "Service quote"
METRIC = {"LF": "M", "SF": "M2", "CY": "M3"}

# (template ID, name, measured input, performer, [(component, unit, takes_measured)])
TEMPLATES: tuple[tuple[str, str, str, str, tuple[tuple[str, str, bool], ...]], ...] = (
    ("ASM-PIPE", "Pipe run", "Length by system, size, material/spec, schedule", "", (
        ("Pipe", "LF", True),
        ("Fittings by type (counted from drawing)", "EA", False),
        ("Joints/welds by size", "EA", False),
        ("Supports and hangers", "EA", False),
        ("Insulation and jacketing where shown", "LF", False),
    )),
    ("ASM-TUBE", "Tubing run (high-purity / orbital weld)", "Length by size and material", "", (
        ("Tube", "LF", True),
        ("Orbital welds (count)", "EA", False),
        ("Fittings", "EA", False),
        ("Supports", "EA", False),
    )),
    ("ASM-VALVE", "Valve and specialty set", "Count from schedule or legend", "", (
        ("Valves by type/size/rating", "EA", True),
        ("Actuators", "EA", False),
        ("Relief valves (links to service-provider recertification)", "EA", False),
    )),
    ("ASM-EQUIP", "Equipment set", "Count from equipment schedule", "", (
        ("Equipment (vessel, skid, pump, chiller, boiler, cooling tower)", "EA", True),
        ("Rigging", "LS", False),
        ("Connections", "EA", False),
        ("Startup", "LS", False),
    )),
    ("ASM-TEST", "Pressure test per system", "System boundary", SERVICE_QUOTE, (
        ("Test medium and pressure (from spec, else Unknown)", "LS", False),
        ("Test duration", "HR", False),
        ("Blinds and gauges", "EA", False),
    )),
    ("ASM-CLEAN", "Cleaning per system", "System boundary and cleanliness requirement",
     SERVICE_QUOTE, (
        ("Service cleaning scope line (oxygen, critical or passivation), priced through the "
         "service-quote path (7.11)", "LS", False),
    )),
    ("ASM-HVAC", "HVAC duct and plumbing", "Duct size/length; fixture counts", "", (
        ("Duct by gauge/size", "LF", True),
        ("Fittings", "EA", False),
        ("Fixtures", "EA", False),
        ("Rough-in", "EA", False),
    )),
)  # fmt: skip


class AssemblyRefused(ValueError):
    """An assembly cannot be edited or expanded; the message says why."""


@transaction.atomic
def seed_templates(*, by: User) -> int:
    """Load the 8.6 templates that are not there yet; returns how many were added."""
    added = 0
    for template_id, name, measured, performer, components in TEMPLATES:
        if AssemblyTemplate.objects.filter(template_id=template_id).exists():
            continue
        t = AssemblyTemplate.objects.create(template_id=template_id, name=name,
                                            measured_input=measured, performer=performer,
                                            created_by=by)  # fmt: skip
        for position, (text, unit, takes) in enumerate(components, start=1):
            AssemblyComponent.objects.create(template=t, position=position, description=text,
                                             unit=unit, takes_measured=takes,
                                             created_by=by)  # fmt: skip
        added += 1
    return added


def _unit(unit: str) -> str:
    if unit not in UNITS:
        raise AssemblyRefused(f"unit must be one of: {', '.join(UNITS)}")
    return unit


@transaction.atomic
def add_component(
    template: AssemblyTemplate, *, description: str, unit: str, by: User,
    takes_measured: bool = False,
) -> AssemblyComponent:  # fmt: skip
    """Add a component line at the end of a template."""
    if not description.strip():
        raise AssemblyRefused("a description is required")
    last = template.components.order_by("-position").first()
    return AssemblyComponent.objects.create(
        template=template, position=(last.position if last else 0) + 1,
        description=description.strip(), unit=_unit(unit), takes_measured=takes_measured,
        created_by=by,
    )  # fmt: skip


@transaction.atomic
def change_component(
    component: AssemblyComponent, *, by: User, description: str | None = None,
    unit: str | None = None, takes_measured: bool | None = None,
) -> AssemblyComponent:  # fmt: skip
    """Change a component line's wording, unit or whether it copies the measured input."""
    if description is not None:
        if not description.strip():
            raise AssemblyRefused("a description is required")
        component.description = description.strip()
    if unit is not None:
        component.unit = _unit(unit)
    if takes_measured is not None:
        component.takes_measured = takes_measured
    component.updated_by = by
    component.save()
    return component


COPIED = ("revision", "cost_code", "system", "size", "material_spec", "schedule_class",
          "sheet_ref", "detail", "location")  # fmt: skip


@transaction.atomic
def expand(parent: DetailLine, template_id: str, *, by: User) -> list[DetailLine]:
    """8.6: one measured run → its component lines, each linked to the run by Parent Item
    ID. A run is expanded once per template."""
    template = AssemblyTemplate.objects.filter(template_id=template_id).first()
    if template is None:
        raise AssemblyRefused(f"no assembly template {template_id}")
    if parent.parent_item_id:
        raise AssemblyRefused(f"{parent.item_id} is itself a component of {parent.parent_item_id}")
    done = DetailLine.objects.filter(bid_id=parent.bid_id, parent_item_id=parent.item_id,
                                     template=template_id)  # fmt: skip
    if done.exists():
        raise AssemblyRefused(f"{parent.item_id} is already expanded with {template.name}")
    metric = parent.unit in METRIC.values()
    run: Tracked = getattr(parent, "raw_quantity")  # noqa: B009
    texts = {name: getattr(parent, name) for name in COPIED}
    lines = []
    for c in template.components.order_by("position"):
        if c.takes_measured:
            unit, method, quantity = parent.unit, "Calculated", run
            formula = f"= {parent.item_id} raw quantity"
        else:
            unit = METRIC.get(c.unit, c.unit) if metric else c.unit
            method, formula = "Counted", ""
            quantity = Tracked.unknown(f"count from drawing ({template.name}, 8.6)")
        try:
            lines.append(save_line(
                parent.bid, package=parent.package, description=c.description, method=method,
                unit=unit, raw_quantity=quantity, confidence=parent.confidence, by=by,
                sheet=parent.sheet, template=template_id,
                texts=texts | {"parent_item_id": parent.item_id, "formula": formula,
                               "notes": f"{template.name} component of {parent.item_id}"},
            ))  # fmt: skip
        except LineRefused as e:
            raise AssemblyRefused(str(e)) from e
    return lines
