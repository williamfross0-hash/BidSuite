"""A measurement on screen becomes its Takeoff Detail line (design 8.1 step 6, 8.2, 8.3a,
8.7 "measure on screen"; B109a).

Before B109a the viewer saved only the measurement (B35a measuring.save_measurement): its
Item ID and geometry, but no Takeoff Detail line, so hand measurements never reached the
workbook, the estimate links, the Takeoff page or the quantity QA checks. The standalone
BidSuite Takeoff V1 app (design 8.8, which shares its takeoff rules with BidSuite) saves the
line with the measurement. save_measured_line() now does both in one transaction: the
measurement (same Item ID, geometry kept for re-highlighting) and its line through
detail.line_from_measurement, with the T4 columns typed in the viewer's save panel.
line_for() makes the line of a measurement saved before B109a.

Formula or Dimensions is written by the program from the geometry (the standalone app's
wording): "5 counted on M-101", "Scaled polyline, 4 points at 1/4" = 1'-0"", "Scaled
polygon, 6 points at ..., gross X - deductions Y", plus "x depth D" for a volume.

TODO(design): 8.2 confidence has no default. The viewer's list starts at Medium, as the
standalone app's does (8.8); the person changes it before saving, and a raster sheet still
caps it at Medium (detail._confidence).
"""

from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import columnvalues, typedshape
from app.takeoff.detail import LineRefused, current_lines, line_from_measurement
from app.takeoff.lineedit import mark_superseded
from app.takeoff.measure import slope_words
from app.takeoff.measuring import MeasurementRefused, save_measurement
from app.takeoff.models import DetailLine, Measurement, Sheet
from app.takeoff.waste import SOURCE as WASTE_TABLE

SOURCE = "Measured on screen"
# The T4 columns typed in the viewer's save panel (8.2); package and description come with
# the measurement, sheet, revision and formula from the program.
LINE_FIELDS = (
    "cost_code", "system", "size", "material_spec", "schedule_class", "detail", "location",
    "purchase_unit", "linked_rfi_id", "notes",
)  # fmt: skip


def _tracked(m: Measurement, name: str) -> Tracked:
    value: Tracked = getattr(m, name)
    return value


def _shown(t: Tracked) -> str:
    return t.marker.value if t.value is None else f"{t.value.normalize():f}"


def _drawn(geo: dict[str, Any], what: str, points: list[Any]) -> str:
    if geo.get("typed"):  # 8.9.2 Type the size
        return typedshape.words(geo["typed"], points)
    return f"Scaled {what}, {len(points)} points"


def formula_text(m: Measurement) -> str:
    """Formula or Dimensions for a measured line (the standalone app's wording)."""
    geo = m.geometry
    if m.tool == "Count":
        return f"{len(geo.get('marks', []))} counted on {m.sheet}"
    scale = m.scale_check.stated_scale if m.scale_check is not None else "Unknown scale"
    if geo.get("scale_view"):  # B167: measured at a detail's own scale
        scale += f" (detail {geo['scale_view']})"
    gross = _shown(_tracked(m, "gross"))
    if m.tool == "Length":
        text = f"{_drawn(geo, 'polyline', geo.get('points', []))} at {scale}"
        if geo.get("slope") or geo.get("vertical"):
            text += f", plan {gross}"
    elif geo.get("wall"):  # B167: a run drawn in plan x a height
        return (
            f"Scaled polyline, {len(geo.get('points', []))} points at {scale}, "
            f"run x height {geo['wall']['height'] or 'Unknown'}"
        )
    else:
        text = (
            f"{_drawn(geo, 'polygon', geo.get('outline', []))} at {scale}, "
            f"gross {gross} - deductions {_shown(_tracked(m, 'deducted'))}"
        )
    if geo.get("slope"):  # B167
        text += f", x slope {slope_words(geo['slope'])}"
    if geo.get("vertical"):  # B166: drops and risers added to the run
        text += f", + {geo['vertical']['count']} drops or risers x {geo['vertical']['each']}"
    if m.tool == "Volume":
        text += f", x depth {_shown(_tracked(m, 'depth'))}"
    return text


def _per_purchase(raw: object) -> Tracked | None:
    text = str(raw or "").strip()
    if not text:
        return None  # save_line stores Unknown "not entered"
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal("NaN")
    if not value.is_finite() or value <= 0:
        raise MeasurementRefused(
            "Units per Purchase Unit: enter a number above 0, or leave it blank"
        )
    return Tracked(value, Marker.NONE, source_ref="typed in the viewer")


def _waste(raw: object) -> Tracked | None:
    """Waste % typed in the viewer, kept as a fraction; blank = the bid's waste table (8.2)."""
    text = str(raw or "").strip().rstrip("%").strip()
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal("NaN")
    if not value.is_finite() or value < 0:
        raise MeasurementRefused("Waste %: enter a number of 0 or more, or leave it blank")
    if value == 0:
        return Tracked.known_zero("0 % typed in the viewer")
    return Tracked(value.scaleb(-2), Marker.NONE, source_ref="typed in the viewer")


def typed_waste(line: DetailLine) -> str:
    """The line's waste as a percentage when a person entered it; "" when it is blank or came
    from the bid's waste table, which then decides again for a line made from this one."""
    waste: Tracked = getattr(line, "waste")  # noqa: B009
    if waste.value is None or (waste.source_ref or "").startswith(WASTE_TABLE):
        return ""
    return f"{waste.value.scaleb(2).normalize():f}"


def tool_of(line: DetailLine) -> tuple[str, str]:
    """The tool set and saved tool a line was measured with, for a line made from it."""
    m = line.measurement
    return (m.tool_set, m.saved_tool) if m else ("", "")


def carried_fields(line: DetailLine) -> dict[str, Any]:
    """The line's columns for a new line made from it. A Location that came from its space is
    left out: the new line takes the space its own points lie in (8.9.3)."""
    out: dict[str, Any] = {f: getattr(line, f) for f in LINE_FIELDS if getattr(line, f, "")}
    space = line.measurement.space if line.measurement else None
    if space is not None and out.get("location") == space.full_name:
        del out["location"]
    per: Tracked = getattr(line, "units_per_purchase")  # noqa: B009
    if per.value is not None and per.value > 0:  # BS-118
        out["units_per_purchase"] = f"{per.value.normalize():f}"
    return out


def line_settings(line: DetailLine) -> dict[str, Any]:
    """BS-117: what "Measure again", "Add or remove marks" and "Add a cutout" put back in the
    side panel: the line's own values, as they stand now, in place of what the panel was left at."""
    return {
        "description": line.description, "confidence": line.confidence,
        "waste": typed_waste(line), "columns": carried_fields(line),
    }  # fmt: skip


def _texts(fields: dict[str, Any]) -> dict[str, str]:
    unknown = set(fields) - {*LINE_FIELDS, "units_per_purchase", "waste"}
    if unknown:
        raise MeasurementRefused(f"not a takeoff line field: {', '.join(sorted(unknown))}")
    return {n: str(fields.get(n, "") or "").strip() for n in LINE_FIELDS if fields.get(n)}


def line_for(m: Measurement, *, confidence: str, by: User, fields: dict[str, Any] | None = None,
             parent: str = "") -> DetailLine:  # fmt: skip
    """The Takeoff Detail line of a saved measurement (same Item ID). parent = the Item ID of
    the line this one is derived from (8.9.0 rule 3)."""
    fields = dict(fields or {})
    if DetailLine.objects.filter(measurement=m).exists():
        raise MeasurementRefused(f"{m.item_id} already has its takeoff line")
    per = _per_purchase(fields.pop("units_per_purchase", ""))
    waste = _waste(fields.pop("waste", ""))
    texts = _texts(fields) | {"formula": formula_text(m)}
    if m.space is not None and not texts.get("location"):  # 8.9.3: a typed Location is kept
        texts["location"] = m.space.full_name
    if parent:
        texts["parent_item_id"] = parent
    with audit_context(person=str(by.pk), source=SOURCE, reason=f"measured on {m.sheet}"):
        try:
            line = line_from_measurement(m, confidence=confidence, by=by, waste=waste, **texts)
        except LineRefused as e:
            raise MeasurementRefused(str(e)) from None
        if per is not None:
            setattr(line, "units_per_purchase", per)  # noqa: B010
            line.save()
    return line


@transaction.atomic
def save_measured_line(
    sheet: Sheet,
    *,
    tool: str,
    geometry: object,
    package: str,
    description: str,
    by: User,
    confidence: str,
    tag: str = "",
    depth: object = None,
    fields: dict[str, Any] | None = None,
    replaces: str = "",
    parent: str = "",
    layer: str = "",
    saved_tool: tuple[str, str] = ("", ""),
) -> tuple[Measurement, DetailLine]:
    """Save the measurement and its line together; nothing is kept when either is refused.
    B167: replaces = the Item ID of a line on this sheet that this measurement was drawn to
    replace. A saved measurement is never changed (8.1 step 6), so the old line is marked
    superseded and the new one takes a new Item ID."""
    if sheet.replaced_by_id is not None:
        raise MeasurementRefused(f"{sheet} has been replaced by a revision; measure the new sheet")
    old = None
    if replaces:
        old = current_lines(sheet.bid).filter(sheet=sheet, item_id=replaces).first()
        if old is None:
            raise MeasurementRefused(f"{replaces} is not a current line on this sheet")
        if not saved_tool[0]:
            saved_tool = tool_of(old)
        parent = parent or old.parent_item_id  # BS-118: it is still derived from that line
    m = save_measurement(sheet, tool=tool, geometry=geometry, package=package,
                         description=description, by=by, tag=tag, depth=depth,
                         layer=layer, saved_tool=saved_tool)  # fmt: skip
    line = line_for(m, confidence=confidence, by=by, fields=fields, parent=parent)
    if old is not None:
        columnvalues.carry(old, line, by=by)
        try:
            mark_superseded(old, reason=f"Measured again as {m.item_id}", by=by)
        except LineRefused as e:
            raise MeasurementRefused(f"{replaces} cannot be replaced: {e}") from e
    return m, line
