"""Copy as, Change to and Offset (design 8.9.2; block T8): a new line made from the points of
a saved one.

- kinds(): what a line can be copied as. A closed Length to an Area; an Area to a perimeter
  Length, a Wall area or a Volume; any line to its own kind.
- copy_as() leaves the source. change=True supersedes it (8.9.0 rule 2). A blank height or
  depth gives an Unknown quantity, never zero (rule 1).
- offset(): a parallel copy of a Length or an Area outline (app.takeoff.offset).

A copy of another kind takes the points only: a slope, drops and risers, openings and the
hatch stay with the source (an Area copied as a Volume keeps its openings).
TODO(design): 8.9.2 says "outward or inward"; an open run has neither, so its copy goes to
the left or right of the way it was drawn.
"""

from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction

from app.core.models import User
from app.takeoff import columnvalues, measure
from app.takeoff import offset as parallels
from app.takeoff.detail import LineRefused, current_lines
from app.takeoff.lineedit import mark_superseded
from app.takeoff.measuredline import carried_fields, save_measured_line, tool_of, typed_waste
from app.takeoff.measuring import MeasurementRefused, used_check
from app.takeoff.models import DetailLine, Measurement
from app.takeoff.register import ScaledToolLocked

NAMES = {"same": "", "area": "area", "perimeter": "perimeter", "wall": "wall area",
         "volume": "volume"}  # fmt: skip


def is_closed(m: Measurement) -> bool:
    pts = m.geometry.get("points") or []
    return m.tool == "Length" and len(pts) > 3 and pts[0] == pts[-1]


def kinds(m: Measurement) -> tuple[str, ...]:
    if m.tool == "Area" and m.geometry.get("outline"):
        return ("same", "perimeter", "wall", "volume")
    return ("same", "area") if is_closed(m) else ("same",)


def _source(line: DetailLine) -> Measurement:
    m = line.measurement
    if m is None:
        raise MeasurementRefused(f"{line.item_id} was not measured on a drawing")
    if not current_lines(line.bid).filter(pk=line.pk).exists():
        raise MeasurementRefused(f"{line.item_id} is not a current line")
    return m


def _new_line(
    line: DetailLine, m: Measurement, by: User, *, tool: str, geometry: dict[str, Any],
    package: str, description: str, depth: str | None = None, parent: str = "",
) -> tuple[Measurement, DetailLine]:  # fmt: skip
    fields, made_with = carried_fields(line), ("", "")
    if tool == m.tool and bool(geometry.get("wall")) == bool(m.geometry.get("wall")):
        fields["waste"] = typed_waste(line)  # another kind takes the bid's waste table
        made_with = tool_of(line)
    else:  # TODO(design): 8.2 is silent; feet per roll are not square feet per roll (BS-118)
        fields.pop("units_per_purchase", None)
    made = save_measured_line(
        m.sheet, tool=tool, geometry=geometry, package=package, description=description,
        tag=m.tag, layer=m.layer, depth=depth, confidence=line.confidence, by=by, fields=fields,
        saved_tool=made_with, parent=parent,
    )  # fmt: skip
    columnvalues.carry(line, made[1], by=by)
    return made


def _geometry(m: Measurement, kind: str, height: str) -> tuple[str, dict[str, Any]]:
    geo = m.geometry
    if kind == "same":
        return m.tool, dict(geo)
    more = {"scale_view": geo["scale_view"]} if geo.get("scale_view") else {}
    if kind == "area":
        return "Area", {"outline": geo["points"][:-1], **more}
    ring = [*geo["outline"], geo["outline"][0]]
    if kind == "perimeter":
        return "Length", {"points": ring, **more}
    if kind == "wall":
        return "Area", {"points": ring, "wall": {"height": height}, "also_of": m.item_id, **more}
    return "Volume", {"outline": geo["outline"], "deductions": geo.get("deductions", []), **more}


@transaction.atomic
def copy_as(
    line: DetailLine, *, kind: str, by: User, package: str = "", description: str = "",
    height: str = "", depth: str = "", change: bool = False,
) -> tuple[Measurement, DetailLine]:  # fmt: skip
    """Make a new line of `kind` from a saved line's points; change=True supersedes it."""
    m = _source(line)
    if kind not in kinds(m):
        may = ", ".join(NAMES[k] or "its own kind" for k in kinds(m))
        raise MeasurementRefused(f"{line.item_id} can be copied as: {may}")
    package, description = package or m.package, description.strip()
    if not description:
        ending = "" if kind == "same" or change else f" – {NAMES[kind]}"
        description = f"{line.description or m.description}{ending}"
    if kind == "same":
        depth = depth or _depth_of(m)
        if (package, description) == (m.package, line.description or m.description):
            raise MeasurementRefused(
                "this would count the same thing twice: choose another kind, package or description"
            )
    tool, geometry = _geometry(m, kind, height.strip())
    made = _new_line(line, m, by, tool=tool, geometry=geometry, package=package,
                     description=description, depth=depth.strip() or None,
                     parent=line.parent_item_id if change else "")  # fmt: skip
    if change:
        try:
            mark_superseded(line, reason=f"Changed to {made[0].item_id}", by=by)
        except LineRefused as e:
            raise MeasurementRefused(f"{line.item_id} cannot be changed: {e}") from e
    return made


def _depth_of(m: Measurement) -> str:
    found = getattr(m, "depth", None)
    return "" if m.tool != "Volume" or found is None or found.value is None else str(found.value)


@transaction.atomic
def offset(
    line: DetailLine, *, distance: str, side: str, by: User, package: str = "",
    description: str = "",
) -> tuple[Measurement, DetailLine]:  # fmt: skip
    """A parallel copy of a Length or an Area outline at a real distance (LF or M)."""
    m = _source(line)
    geo = m.geometry
    if m.tool not in ("Length", "Area") or geo.get("wall"):
        raise MeasurementRefused("only a Length or an Area outline can be offset")
    try:
        real = Decimal(distance.strip())
    except InvalidOperation:
        raise MeasurementRefused("enter the offset distance as a number") from None
    if not real.is_finite() or real <= 0:
        raise MeasurementRefused("the offset distance is above 0")
    try:
        check = used_check(m.sheet, geo)
        move = real / measure.real_per_point(check.stated_scale, check.metric)
        closed = m.tool == "Area" or is_closed(m)
        pts = measure.points(geo.get("outline") or geo.get("points"), 2, "a shape")
        new = parallels.parallel(pts, move, closed=closed, side=side)
        openings = [measure.opening(d) for d in geo.get("deductions") or []]
        if any(not parallels.holds(new, p) for d in openings for p in parallels.points_of(d)):
            raise MeasurementRefused("an opening would lie outside the new outline")
    except (measure.GeometryRefused, ScaledToolLocked) as e:
        raise MeasurementRefused(str(e)) from e
    text = [[str(p.x), str(p.y)] for p in new]
    kept = {k: geo[k] for k in ("scale_view", "slope", "hatch", "deductions") if geo.get(k)}
    shape = {"outline": text} if m.tool == "Area" else {"points": text + text[:1] * closed}
    name = description.strip() or f"{line.description or m.description} – offset {real:f} {side}"
    return _new_line(line, m, by, tool=m.tool, geometry={**kept, **shape},
                     package=package or m.package, description=name)  # fmt: skip
