"""Tools that make new lines from a measurement (design 8.9.2, 8.9.0 rules 2 and 3; block T4).

- also_save(): with an Area, its Perimeter, Wall area and Volume, each its own measurement
  and Takeoff Detail line with a new Item ID and the area as Parent Item ID (rule 3). A
  blank height or depth gives an Unknown quantity, never zero (rule 1).
- split(): a saved Length split at an inner point into two new lines; the old line is
  superseded, never changed (rule 2). Vertical runs do not carry over (8.9.2).
- segments(): each segment's real length of a saved Length, for the Split choice.
"""

from __future__ import annotations

from decimal import Decimal, localcontext
from typing import Any

from django.db import transaction

from app.core.models import User
from app.rules.contracts import CALC
from app.takeoff import columnvalues, measure
from app.takeoff.detail import LineRefused, current_lines
from app.takeoff.lineedit import mark_superseded
from app.takeoff.measuredline import carried_fields, save_measured_line, tool_of, typed_waste
from app.takeoff.measuring import MeasurementRefused
from app.takeoff.models import DetailLine, Measurement

ALSO = ("perimeter", "wall", "volume")


def _closed(outline: list[Any]) -> list[Any]:
    return [*outline, outline[0]]


@transaction.atomic
def also_save(
    area: Measurement, also: object, *, confidence: str, by: User,
    fields: dict[str, Any] | None = None,
) -> list[tuple[Measurement, DetailLine]]:  # fmt: skip
    """The lines derived from a saved Area. also = {"perimeter": true, "wall": {"height":
    "9"}, "volume": {"depth": "0.5"}}; a key left out is not saved."""
    if not isinstance(also, dict) or set(also) - set(ALSO):
        raise MeasurementRefused("also save: perimeter, wall and volume only")
    geo = area.geometry
    if area.tool != "Area" or "outline" not in geo:
        raise MeasurementRefused("only an Area can also save a perimeter, wall area or volume")
    more = {"scale_view": geo["scale_view"]} if geo.get("scale_view") else {}
    # The waste typed for the area is not taken for another kind of quantity: each of these
    # lines takes the bid's waste table. TODO(design): 8.9.2 does not say.
    fields = {k: v for k, v in (fields or {}).items() if k != "waste"}
    common: dict[str, Any] = {
        "package": area.package, "tag": area.tag, "confidence": confidence, "by": by,
        "fields": fields, "parent": area.item_id, "layer": area.layer,
    }  # fmt: skip
    made = []
    if also.get("perimeter"):
        made.append(save_measured_line(
            area.sheet, tool="Length", geometry={"points": _closed(geo["outline"]), **more},
            description=f"{area.description} – perimeter", **common,
        ))  # fmt: skip
    if "wall" in also:
        wall = also["wall"] if isinstance(also["wall"], dict) else {}
        made.append(save_measured_line(
            area.sheet, tool="Area", description=f"{area.description} – wall area",
            geometry={"points": _closed(geo["outline"]), "also_of": area.item_id,
                      "wall": {"height": str(wall.get("height") or "").strip()}, **more},
            **common,
        ))  # fmt: skip
    if "volume" in also:
        vol = also["volume"] if isinstance(also["volume"], dict) else {}
        made.append(save_measured_line(
            area.sheet, tool="Volume", description=f"{area.description} – volume",
            geometry={"outline": geo["outline"], "deductions": geo.get("deductions", []), **more},
            depth=str(vol.get("depth") or "").strip() or None, **common,
        ))  # fmt: skip
    return made


def segments(m: Measurement) -> list[Decimal]:
    """Each segment's real length (LF or M) of a saved Length, to 2 places; empty for any
    other measurement or a Length with no scale check."""
    if m.tool != "Length" or m.scale_check is None:
        return []
    pts = measure.points(m.geometry.get("points"), 2, "a length")
    check = m.scale_check
    out = []
    for a, b in zip(pts, pts[1:], strict=False):
        value = measure.length([a, b], check.stated_scale, check.metric).quantity.value
        with localcontext(CALC):
            out.append((value or Decimal(0)).quantize(Decimal("0.01")))
    return out


@transaction.atomic
def split(sheet_line: DetailLine, at: object, *, by: User) -> list[tuple[Measurement, DetailLine]]:
    """Split a saved Length after its segment number `at` (1 = after the first segment)."""
    m = sheet_line.measurement
    if m is None or m.tool != "Length":
        raise MeasurementRefused("only a measured Length can be split")
    if not current_lines(sheet_line.bid).filter(pk=sheet_line.pk).exists():
        raise MeasurementRefused(f"{sheet_line.item_id} is not a current line")
    pts = m.geometry.get("points") or []
    try:
        n = int(str(at))
    except ValueError:
        n = 0
    if len(pts) < 3 or not 1 <= n <= len(pts) - 2:
        raise MeasurementRefused("choose a point between the ends of the run to split at")
    keep = {k: m.geometry[k] for k in ("scale_view", "slope") if m.geometry.get(k)}
    fields = carried_fields(sheet_line)
    fields["waste"] = typed_waste(sheet_line)
    common: dict[str, Any] = {
        "tool": "Length", "package": m.package, "description": m.description, "tag": m.tag,
        "confidence": sheet_line.confidence, "by": by, "fields": fields,
        "layer": m.layer, "saved_tool": tool_of(sheet_line),
        "parent": sheet_line.parent_item_id,
    }  # fmt: skip
    first = save_measured_line(m.sheet, geometry={"points": pts[: n + 1], **keep}, **common)
    second = save_measured_line(m.sheet, geometry={"points": pts[n:], **keep}, **common)
    for _, line in (first, second):
        columnvalues.carry(sheet_line, line, by=by)
    try:
        mark_superseded(
            sheet_line, reason=f"Split into {first[0].item_id} and {second[0].item_id}", by=by
        )
    except LineRefused as e:
        raise MeasurementRefused(f"{sheet_line.item_id} cannot be split: {e}") from e
    return [first, second]
