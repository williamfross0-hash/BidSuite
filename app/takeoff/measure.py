"""Measuring arithmetic for the viewer tools (design 8.1 step 6, 8.2, 8.3a; B35a).

Geometry is in PDF points (8.1 step 6), 72 to the paper inch. A scaled measurement goes
through the stated scale of the sheet's newest passing scale check (8.1 step 4):
Length in LF (feet) or M, Area in SF or M2, Volume = area x depth in CY ("÷ 27") or M3
(8.1 step 6, 8.2 "lengths, areas and volumes are measured in m, m² and m³", AT-T13).
Count is the number of marks, in EA. An area's quantity is its gross outline less each
deduction (8.2, 8.3a "Area deductions").

TODO(design): 8.1 step 6 does not state the unit of the Volume depth. Built: feet on an
Imperial sheet, m on a metric one (the units of the sheet's scale check).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext

from app.rules.contracts import CALC, Marker
from app.rules.tracked import Tracked
from app.takeoff.contracts import POINTS_PER_INCH, Point
from app.takeoff.scale import real_inches_per_paper_inch

METRES_PER_INCH = Decimal("0.0254")  # exact by definition of the inch
CUBIC_FEET_PER_CY = Decimal(27)  # 8.1 step 6 "÷ 27 for CY"
SOURCE = "measured on the sheet (8.1 step 6)"

IMPERIAL_UNITS = {"Count": "EA", "Length": "LF", "Area": "SF", "Volume": "CY"}
METRIC_UNITS = {"Count": "EA", "Length": "M", "Area": "M2", "Volume": "M3"}


class GeometryRefused(ValueError):
    """The drawn geometry cannot give a quantity."""


@dataclass(frozen=True)
class Quantity:
    """A measured quantity; for an area, gross and the deductions as well (8.2)."""

    quantity: Tracked
    unit: str
    gross: Tracked
    deducted: Tracked


def points(raw: object, least: int, what: str) -> list[Point]:
    """Read [[x, y], ...] (numbers or numeric text) into Decimal points."""
    if not isinstance(raw, list) or len(raw) < least:
        raise GeometryRefused(f"{what} needs at least {least} points")
    out = []
    for pair in raw:
        if not isinstance(pair, list | tuple) or len(pair) != 2:
            raise GeometryRefused(f"{what}: each point is [x, y]")
        try:
            x, y = (Decimal(str(v)) for v in pair)
        except ArithmeticError:
            raise GeometryRefused(f"{what}: {pair!r} is not a point") from None
        if not (x.is_finite() and y.is_finite()):
            raise GeometryRefused(f"{what}: {pair!r} is not a point")
        out.append(Point(x, y))
    return out


def path_points(pts: Sequence[Point]) -> Decimal:
    """Length of a polyline in PDF points."""
    with localcontext(CALC):
        return sum(
            (
                ((b.x - a.x) ** 2 + (b.y - a.y) ** 2).sqrt()
                for a, b in zip(pts, pts[1:], strict=False)
            ),
            Decimal(0),
        )


def area_points(pts: Sequence[Point]) -> Decimal:
    """Area of a closed outline in square PDF points (shoelace)."""
    with localcontext(CALC):
        twice = sum(
            (a.x * b.y - b.x * a.y for a, b in zip(pts, [*pts[1:], pts[0]], strict=True)),
            Decimal(0),
        )
        return abs(twice) / 2


def _real_per_point(stated_scale: str, metric: bool) -> Decimal:
    """Real feet (or metres on a metric sheet) per PDF point through the stated scale."""
    with localcontext(CALC):
        real_inches = real_inches_per_paper_inch(stated_scale) / POINTS_PER_INCH
        return real_inches * METRES_PER_INCH if metric else real_inches / 12


def _plain(value: Decimal) -> Tracked:
    return Tracked(value, Marker.NONE, source_ref=SOURCE).rounded()


def count(marks: Sequence[Point]) -> Quantity:
    """Count: the number of marks (EA)."""
    if not marks:
        raise GeometryRefused("a count needs at least one mark")
    n = _plain(Decimal(len(marks)))
    return Quantity(n, "EA", n, Tracked.not_applicable("not an area"))


def length(pts: Sequence[Point], stated_scale: str, metric: bool) -> Quantity:
    """Length along the drawn points (LF, or M on a metric sheet)."""
    with localcontext(CALC):
        value = path_points(pts) * _real_per_point(stated_scale, metric)
    if value <= 0:
        raise GeometryRefused("the length is zero")
    q = _plain(value)
    unit = (METRIC_UNITS if metric else IMPERIAL_UNITS)["Length"]
    return Quantity(q, unit, q, Tracked.not_applicable("not an area"))


def _area_values(
    outline: Sequence[Point], deductions: Sequence[Sequence[Point]], scale: str, metric: bool
) -> tuple[Decimal, Decimal, Decimal]:
    """Gross, deducted and net area in real units (unrounded)."""
    with localcontext(CALC):
        per = _real_per_point(scale, metric) ** 2
        gross = area_points(outline) * per
        less = sum((area_points(d) * per for d in deductions), Decimal(0))
        net = gross - less
    if gross <= 0:
        raise GeometryRefused("the outline has no area")
    if net <= 0:
        raise GeometryRefused("the deductions are as large as the outline")
    return gross, less, net


def area(
    outline: Sequence[Point],
    deductions: Sequence[Sequence[Point]],
    stated_scale: str,
    metric: bool,
) -> Quantity:
    """Net area = gross outline less each deduction (SF, or M2 on a metric sheet)."""
    gross, less, net = _area_values(outline, deductions, stated_scale, metric)
    unit = (METRIC_UNITS if metric else IMPERIAL_UNITS)["Area"]
    return Quantity(_plain(net), unit, _plain(gross), _plain(less))


def volume(
    outline: Sequence[Point],
    deductions: Sequence[Sequence[Point]],
    depth: Tracked,
    stated_scale: str,
    metric: bool,
) -> Quantity:
    """Volume = net area x depth; ÷ 27 for CY, or M3 on a metric sheet. An Unknown depth
    gives an Unknown volume (5.1)."""
    gross, less, net = _area_values(outline, deductions, stated_scale, metric)
    if depth.marker is Marker.NOT_APPLICABLE:
        raise GeometryRefused("a volume needs a depth")
    if depth.value is not None and depth.value <= 0:
        raise GeometryRefused("the depth must be above 0")
    with localcontext(CALC):
        value = Tracked(net, Marker.NONE, source_ref=SOURCE) * depth
        if not metric:
            value = value / Tracked(CUBIC_FEET_PER_CY, Marker.NONE, source_ref="8.1 step 6")
    unit = (METRIC_UNITS if metric else IMPERIAL_UNITS)["Volume"]
    return Quantity(value.rounded(), unit, _plain(gross), _plain(less))
