"""Save a measurement with its geometry (design 8.1 step 6, 8.2, 8.3a; B35a).

save_measurement() works out the quantity (app.takeoff.measure), gives the measurement a new
Item ID on the chosen package (6.2, B16 next_item_id/create_item, origin TAKEOFF) and stores
the geometry in PDF points. Length, Area and Volume need the sheet's scale lock open (8.1
step 4, B34 require_scaled_tool) and go through the stated scale of its newest (passing)
check; that check also says whether the sheet is measured in metric units (AT-T13). Count is
never locked. A saved measurement is never changed or deleted.

TODO(design): 8.1 step 1 puts each quote package's Item ID prefix on the intake page (B67, not
built). Built: the caller passes the package prefix; there is no default package (8.1 step 6
"starts blank ('- Choose a package -') unless the bid has one package").
TODO(design): 6.2 does not state an item's first current_rev. Built: the sheet's revision,
or "Unknown" while it is blank.
"""

from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction

from app.core.items import create_item, next_item_id
from app.core.models import ItemOrigin, User
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import measure, typedshape
from app.takeoff.contracts import Point, ScaledTool, ScaleResult
from app.takeoff.measure import GeometryRefused, Quantity
from app.takeoff.models import DetailLine, Measurement, ScaleCheck, Sheet
from app.takeoff.regions import region_for
from app.takeoff.register import ScaledToolLocked, latest_check, require_scaled_tool
from app.takeoff.spaces import space_for

MOST_LAYER = 60


class MeasurementRefused(ValueError):
    """A measurement cannot be saved; the message says why."""


def _text_points(pts: list[Point]) -> list[list[str]]:
    return [[str(p.x), str(p.y)] for p in pts]


def _stored_opening(d: measure.Opening) -> Any:
    """A deduction as kept: a polygon's points, or {"ellipse" | "circle": two points} (8.9.2)."""
    if isinstance(d, measure.Round):
        return {d.kind: _text_points([d.a, d.b])}
    return _text_points(list(d))


def _depth(raw: object) -> Tracked:
    if raw is None or raw == "":
        return Tracked.unknown("depth not entered")
    try:
        value = Decimal(str(raw))
    except ArithmeticError:
        value = Decimal("NaN")
    if not value.is_finite():
        raise MeasurementRefused(f"depth {raw!r} is not a number")
    return Tracked(value, Marker.NONE, source_ref="entered depth")


def used_check(sheet: Sheet, geometry: dict[str, Any]) -> ScaleCheck:
    """The scale check a scaled measurement goes through: the scale region its points lie in
    (8.9.1), else the detail view it names (B167), else the sheet's own (8.1 step 4). A
    detail's newest check must pass."""
    check = latest_check(sheet)
    if check is None:  # require_scaled_tool already refuses a sheet with no check
        raise ScaledToolLocked(f"scaled tools are locked on {sheet}: no scale check yet")
    view = str(geometry.get("scale_view") or "").strip()
    detail = region_for(sheet, geometry)
    if view and (detail is None or detail.view != view):
        named = latest_check(sheet, view)
        if named is None:
            raise ScaledToolLocked(f"{sheet} has no scale check for the detail {view!r}")
        if detail is not None:
            raise GeometryRefused(
                f"this shape lies in the detail {detail.view!r}, not {view!r}: "
                "set Scale used to the sheet's scale and save again"
            )
        if named.region is not None:
            raise GeometryRefused(f"this shape lies outside the rectangle of the detail {view!r}")
        detail = named
    if detail is None:
        return check
    if detail.result != ScaleResult.PASS:
        raise ScaledToolLocked(f"the scale check of the detail {detail.view!r} failed")
    return detail


def with_typed_points(sheet: Sheet, tool: str, geometry: dict[str, Any]) -> dict[str, Any]:
    """The geometry with its points worked out from the typed size (8.9.2, T7), at the scale
    in use at the start point. A shape that then crosses into another scale is refused."""
    typed, view = geometry["typed"], geometry.get("scale_view")
    if geometry.get("wall"):
        raise GeometryRefused("only a Length, an Area or a Volume can be typed")
    check = used_check(sheet, {"points": typedshape.start_of(typed), "scale_view": view})
    pts = _text_points(typedshape.corners(tool, typed, check.stated_scale, check.metric))
    name, other = ("points", "outline") if tool == "Length" else ("outline", "points")
    return {k: v for k, v in geometry.items() if k != other} | {name: pts}


def draw_typed(sheet: Sheet, tool: str, geometry: dict[str, Any]) -> list[Any]:
    """The points of a typed size, to draw before saving (8.9.2); nothing is saved.
    An area may still be short of sides here: it is drawn side by side."""
    try:
        if tool not in typedshape.TOOLS:
            raise GeometryRefused("only a Length, an Area or a Volume can be typed")
        require_scaled_tool(sheet, ScaledTool(tool))
        shape = with_typed_points(sheet, tool, geometry)
    except (GeometryRefused, ScaledToolLocked) as e:
        raise MeasurementRefused(str(e)) from e
    points: list[Any] = shape["points"] if tool == "Length" else shape["outline"]
    return points


def _work_out(sheet: Sheet, tool: str, geometry: dict[str, Any], depth: object) -> tuple[
    Quantity, dict[str, Any], Tracked
]:  # fmt: skip
    na = Tracked.not_applicable("not a volume")
    if tool == "Count":
        marks = measure.points(geometry.get("marks"), 1, "a count")
        style = {"mark": measure.mark_style(geometry["mark"])} if geometry.get("mark") else {}
        return measure.count(marks), {"marks": _text_points(marks), **style}, na
    require_scaled_tool(sheet, ScaledTool(tool))
    typed = geometry.get("typed")
    if typed:  # 8.9.2 Type the size: the points come from the typed values, not the browser
        geometry = with_typed_points(sheet, tool, geometry)
        if tool != "Length" and len(geometry["outline"]) < 3:
            raise GeometryRefused("an area needs at least two sides; the last is closed for you")
    check = used_check(sheet, geometry)
    scale, metric = check.stated_scale, check.metric
    more: dict[str, Any] = {"scale_view": check.view} if check.view else {}
    if typed:
        more["typed"] = typedshape.kept(typed)
    if tool == "Length":
        pts = measure.points(geometry.get("points"), 2, "a length")
        run, kept = measure.length(pts, scale, metric), {"points": _text_points(pts), **more}
        if geometry.get("slope"):  # B167: before the vertical runs, which are not sloped
            run, kept["slope"] = measure.with_slope(run, geometry["slope"])
        if geometry.get("vertical"):  # B166: drops and risers
            run, kept["vertical"] = measure.with_vertical(run, geometry["vertical"])
        return run, kept, na
    if tool == "Area" and geometry.get("wall"):  # B167: length x height
        if not isinstance(geometry["wall"], dict):
            raise GeometryRefused("a wall area is a run and a height")
        pts = measure.points(geometry.get("points"), 2, "a wall run")
        also_of = str(geometry.get("also_of") or "")  # 8.9.2 Also save: blank height = Unknown
        found, height = measure.wall(
            pts, geometry["wall"].get("height", ""), scale, metric, blank_unknown=bool(also_of)
        )
        if also_of:
            more["also_of"] = also_of
        return found, {"points": _text_points(pts), "wall": {"height": height}, **more}, na
    outline = measure.points(geometry.get("outline"), 3, "an area outline")
    raw = geometry.get("deductions") or []
    if not isinstance(raw, list):
        raise GeometryRefused("deductions are a list of outlines")
    openings = [measure.opening(d) for d in raw]
    stored: dict[str, Any] = {
        "outline": _text_points(outline), "deductions": [_stored_opening(d) for d in openings],
        **more,
    }  # fmt: skip
    if tool == "Area":
        if geometry.get("hatch"):  # 8.9.3: how the area is filled on the drawing
            stored["hatch"] = measure.hatch(geometry["hatch"])
        flat = measure.area(outline, openings, scale, metric)
        if geometry.get("slope"):  # B167
            flat, stored["slope"] = measure.with_slope(flat, geometry["slope"])
        return flat, stored, na
    d = _depth(depth)
    return measure.volume(outline, openings, d, scale, metric), stored, d


@transaction.atomic
def save_measurement(
    sheet: Sheet,
    *,
    tool: str,
    geometry: object,
    package: str,
    description: str,
    by: User,
    tag: str = "",
    depth: object = None,
    layer: str = "",
    saved_tool: tuple[str, str] = ("", ""),
) -> Measurement:
    """Save one Count, Length, Area or Volume with its geometry and a new Item ID. saved_tool is
    the tool set and the saved tool it was measured with (8.9.3), when there is one."""
    if tool not in ("Count", "Length", "Area", "Volume"):
        raise MeasurementRefused(f"{tool!r} is not a measuring tool")
    if not package:
        raise MeasurementRefused("choose a package")
    if not isinstance(geometry, dict):
        raise MeasurementRefused("geometry is an object")
    layer = " ".join(layer.split())
    if len(layer) > MOST_LAYER:
        raise MeasurementRefused(f"keep the layer's name to {MOST_LAYER} characters")
    try:
        quantity, stored, depth_value = _work_out(sheet, tool, geometry, depth)
    except (GeometryRefused, ScaledToolLocked, ValueError) as e:
        raise MeasurementRefused(str(e)) from e
    try:
        item_id = next_item_id(sheet.bid_id, package)
    except ValueError as e:
        raise MeasurementRefused(str(e)) from e
    text = description.strip() or f"{tool} on {sheet}"
    try:
        with transaction.atomic():
            create_item(bid_id=sheet.bid_id, item_id=item_id, origin=ItemOrigin.TAKEOFF,
                        description=text, current_rev=sheet.revision or "Unknown",
                        created_by=by, work_package=package)  # fmt: skip
    except IntegrityError:
        raise MeasurementRefused(f"{item_id} was taken; save again") from None
    row = Measurement(
        bid_id=sheet.bid_id,
        item_id=item_id,
        sheet=sheet,
        scale_check=None if tool == "Count" else used_check(sheet, stored),
        tool=tool,
        package=package,
        description=text,
        tag=tag.strip(),
        layer="" if layer == package else layer,
        tool_set=saved_tool[0],
        saved_tool=saved_tool[1],
        space=space_for(sheet, stored),
        geometry=stored,
        unit=quantity.unit,
        created_by=by,
    )
    setattr(row, "quantity", quantity.quantity)  # noqa: B010
    setattr(row, "gross", quantity.gross)  # noqa: B010
    setattr(row, "deducted", quantity.deducted)  # noqa: B010
    setattr(row, "depth", depth_value)  # noqa: B010
    row.save()
    return row


def _tracked_json(t: Tracked) -> dict[str, str | None]:
    return {"value": None if t.value is None else str(t.value), "marker": t.marker.value}


def as_json(row: Measurement) -> dict[str, Any]:
    """A saved measurement for the viewer: enough to highlight it again on its sheet."""
    return {
        "item_id": row.item_id,
        "tool": row.tool,
        "package": row.package,
        "description": row.description,
        "tag": row.tag,
        "layer": row.layer or row.package,
        "geometry": row.geometry,
        "unit": row.unit,
        **{n: _tracked_json(getattr(row, n)) for n in ("quantity", "gross", "deducted", "depth")},
        "has_line": _has_line(row),  # B109a: False for a measurement saved before B109a
    }


def _has_line(row: Measurement) -> bool:
    return DetailLine.objects.filter(measurement=row).exists()
