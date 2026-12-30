"""Scale regions (design 8.9.1; block T2): a detail scale check may carry a rectangle on the
sheet. A measurement that starts inside it is read at that detail's scale without being asked.

region_for() finds the detail check that applies to a geometry from every point it stores:
the smallest rectangle holding the first point (edges count as inside). Points under more
than one scale are refused. The newest check of each named detail decides, passed or failed:
a shape in a region whose newest check failed is refused by used_check(), never read at the
sheet's scale instead.

TODO(design): 8.9.1 speaks of a shape's points; a line whose ends are both outside a region
but which passes over it is read at the sheet's scale.
TODO(design): 8.9.0 rule 3 names "the sheet or scale region"; a region does not open the
scaled tools on a sheet whose own check is missing or failed (8.1 step 4 stays as it was).
"""

from collections.abc import Iterator, Sequence
from decimal import Decimal, localcontext
from typing import Any

from app.rules.contracts import CALC
from app.takeoff import measure
from app.takeoff.contracts import Point
from app.takeoff.measure import GeometryRefused
from app.takeoff.models import ScaleCheck, Sheet
from app.takeoff.register import detail_checks

Region = tuple[Decimal, Decimal, Decimal, Decimal]
CROSSES = "This shape crosses two scales. Measure each part on its own."


def corners(first: Point, second: Point) -> Region:
    """Two opposite corners as left, bottom, right, top."""
    left, right = sorted((first.x, second.x))
    bottom, top = sorted((first.y, second.y))
    if left == right or bottom == top:
        raise GeometryRefused("the detail's rectangle has no size: click two opposite corners")
    return left, bottom, right, top


def _holds(check: ScaleCheck, p: Point) -> bool:
    x0, y0, x1, y1 = check.region  # type: ignore[misc]
    return x0 <= p.x <= x1 and y0 <= p.y <= y1


def _size(check: ScaleCheck) -> Decimal:
    x0, y0, x1, y1 = check.region  # type: ignore[misc]
    return (x1 - x0) * (y1 - y0)


def region_at(checks: Sequence[ScaleCheck], p: Point) -> ScaleCheck | None:
    """The smallest region holding a point; None under the sheet's own scale."""
    return min((c for c in checks if _holds(c, p)), key=_size, default=None)


def _points(geometry: dict[str, Any]) -> Iterator[Point]:
    """Every point of a geometry; an ellipse or circle deduction by the ends of its axes."""
    for name in ("points", "outline"):
        if geometry.get(name):
            yield from measure.points(geometry[name], 1, "a shape")
    raw = geometry.get("deductions") or []
    for item in raw if isinstance(raw, list) else []:
        found = measure.opening(item)
        if not isinstance(found, measure.Round):
            yield from found
            continue
        a, b = found.a, found.b
        if found.kind == "circle":  # its centre and a point on the edge
            with localcontext(CALC):
                r = ((b.x - a.x) ** 2 + (b.y - a.y) ** 2).sqrt()
            a, b = Point(a.x - r, a.y - r), Point(a.x + r, a.y + r)
        x, y = (a.x + b.x) / 2, (a.y + b.y) / 2
        yield from (Point(a.x, y), Point(b.x, y), Point(x, a.y), Point(x, b.y))


def region_for(sheet: Sheet, geometry: dict[str, Any]) -> ScaleCheck | None:
    """The region a geometry lies in; None for the sheet's scale. Refused when it is in two."""
    checks = [c for c in detail_checks(sheet) if c.region is not None]
    if not checks:
        return None
    found = [region_at(checks, p) for p in _points(geometry)]
    if len({None if c is None else c.pk for c in found}) > 1:
        raise GeometryRefused(CROSSES)
    return found[0] if found else None
