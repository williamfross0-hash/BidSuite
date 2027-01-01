"""Takeoff lines and spaces (design 8.9.3; block T10): Fill empty locations, Split by space.

fill_locations() sets the Location of this sheet's measured lines that have none; a Location
already there is never overwritten. The measurement itself is not changed (8.9.0 rule 2).

split_by_space() turns one Count into a line per space, and one for the marks in no space.
The old line is kept as superseded and every new line has its own Item ID.
"""

from typing import Any

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.takeoff import columnvalues, measure, spaces
from app.takeoff.detail import LineRefused, current_lines
from app.takeoff.lineedit import mark_superseded
from app.takeoff.measuredline import carried_fields, save_measured_line, tool_of, typed_waste
from app.takeoff.measuring import MeasurementRefused
from app.takeoff.models import DetailLine, Measurement, Sheet


@transaction.atomic
def fill_locations(sheet: Sheet, *, by: User) -> list[DetailLine]:
    """Returns the lines changed."""
    changed = []
    lines = current_lines(sheet.bid).filter(measurement__sheet=sheet).select_related("measurement")
    with audit_context(person=str(by.pk), reason="Fill empty locations (8.9.3)"):
        for line in lines.order_by("item_id"):
            m = line.measurement
            if m is None or line.location.strip():
                continue
            found = spaces.space_for(sheet, m.geometry)
            if found is None:
                continue
            line.location, line.updated_by = found.full_name, by
            line.save()
            changed.append(line)
    return changed


@transaction.atomic
def split_by_space(line: DetailLine, *, by: User) -> list[tuple[Measurement, DetailLine]]:
    m = line.measurement
    if m is None or m.tool != "Count":
        raise MeasurementRefused("only a Count can be split by space")
    if not current_lines(line.bid).filter(pk=line.pk).exists():
        raise MeasurementRefused(f"{line.item_id} is not a current line")
    here = spaces.in_use(m.sheet)
    groups: dict[str, list[Any]] = {}
    for raw, point in zip(m.geometry["marks"], measure.points(m.geometry["marks"], 1, "a count"),
                          strict=True):  # fmt: skip
        found = spaces.holding(here, [point])
        groups.setdefault(found.full_name if found else "", []).append(raw)
    if len(groups) < 2:
        only = next(iter(groups), "")
        where = f"in {only}" if only else "outside every space of this sheet"
        raise MeasurementRefused(f"all the marks of {line.item_id} are {where}")
    fields = carried_fields(line) | {"waste": typed_waste(line)}
    mark = {"mark": m.geometry["mark"]} if m.geometry.get("mark") else {}
    made = []
    for name in sorted(groups, key=lambda n: (not n, n.casefold())):  # marks in no space last
        made.append(save_measured_line(
            m.sheet, tool="Count", geometry={"marks": groups[name], **mark}, package=m.package,
            description=line.description or m.description, tag=m.tag, layer=m.layer,
            saved_tool=tool_of(line), parent=line.parent_item_id,
            confidence=line.confidence, by=by,
            fields=fields | ({"location": name} if name else {}),
        ))  # fmt: skip
    for _, new in made:
        columnvalues.carry(line, new, by=by)
    ids = ", ".join(row.item_id for row, _ in made)
    try:
        mark_superseded(line, reason=f"Split by space into {ids}", by=by)
    except LineRefused as e:
        raise MeasurementRefused(f"{line.item_id} cannot be split: {e}") from e
    return made
