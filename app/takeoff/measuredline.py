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
from app.takeoff.detail import LineRefused, line_from_measurement
from app.takeoff.measuring import MeasurementRefused, save_measurement
from app.takeoff.models import DetailLine, Measurement, Sheet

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


def formula_text(m: Measurement) -> str:
    """Formula or Dimensions for a measured line (the standalone app's wording)."""
    geo = m.geometry
    if m.tool == "Count":
        return f"{len(geo.get('marks', []))} counted on {m.sheet}"
    scale = m.scale_check.stated_scale if m.scale_check is not None else "Unknown scale"
    if m.tool == "Length":
        return f"Scaled polyline, {len(geo.get('points', []))} points at {scale}"
    text = (
        f"Scaled polygon, {len(geo.get('outline', []))} points at {scale}, "
        f"gross {_shown(_tracked(m, 'gross'))} - deductions {_shown(_tracked(m, 'deducted'))}"
    )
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


def _texts(fields: dict[str, Any]) -> dict[str, str]:
    unknown = set(fields) - {*LINE_FIELDS, "units_per_purchase"}
    if unknown:
        raise MeasurementRefused(f"not a takeoff line field: {', '.join(sorted(unknown))}")
    return {n: str(fields.get(n, "") or "").strip() for n in LINE_FIELDS if fields.get(n)}


def line_for(m: Measurement, *, confidence: str, by: User, fields: dict[str, Any] | None = None
             ) -> DetailLine:  # fmt: skip
    """The Takeoff Detail line of a saved measurement (same Item ID)."""
    fields = dict(fields or {})
    if DetailLine.objects.filter(measurement=m).exists():
        raise MeasurementRefused(f"{m.item_id} already has its takeoff line")
    per = _per_purchase(fields.pop("units_per_purchase", ""))
    texts = _texts(fields) | {"formula": formula_text(m)}
    with audit_context(person=str(by.pk), source=SOURCE, reason=f"measured on {m.sheet}"):
        try:
            line = line_from_measurement(m, confidence=confidence, by=by, **texts)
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
) -> tuple[Measurement, DetailLine]:
    """Save the measurement and its line together; nothing is kept when either is refused."""
    if sheet.replaced_by_id is not None:
        raise MeasurementRefused(f"{sheet} has been replaced by a revision; measure the new sheet")
    m = save_measurement(sheet, tool=tool, geometry=geometry, package=package,
                         description=description, by=by, tag=tag, depth=depth)  # fmt: skip
    return m, line_for(m, confidence=confidence, by=by, fields=fields)
