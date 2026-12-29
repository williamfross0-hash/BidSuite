"""Look-only checks on a sheet (design 8.9.2; block T6): Angle, Diameter, Radius and
3-point radius.

Each shows a value in the viewer and saves nothing. "Keep as a note" saves a markup of kind
Check whose text holds the value, worked out here again in Decimal from the kept points
(8.9.0 rule 5). A check is never a quantity and never makes a Takeoff Detail line. Diameter
and both radii are read through a passing scale check (8.1 step 4); an angle needs none.
"""

from collections.abc import Sequence
from decimal import Decimal, localcontext

from app.rules.contracts import CALC
from app.takeoff import measure
from app.takeoff.contracts import Point
from app.takeoff.measure import PI, GeometryRefused

POINTS = {"Angle": 3, "Diameter": 2, "Radius": 2, "3-point radius": 3}
TWO_PLACES = Decimal("0.01")


def _arctan(x: Decimal) -> Decimal:
    """atan of x >= 0 in radians, in Decimal (no binary floats, 5.1): the argument is halved
    three times, atan(x) = 2 atan(x / (1 + sqrt(1 + x^2))), then the series is summed."""
    for _ in range(3):
        x = x / (1 + (1 + x * x).sqrt())
    total, power, n = Decimal(0), x, 0
    while abs(power) > Decimal(10) ** -30:
        total += power / (2 * n + 1) if n % 2 == 0 else -power / (2 * n + 1)
        power, n = power * x * x, n + 1
    return total * 8


def angle(a: Point, at: Point, b: Point) -> Decimal:
    """The angle at `at` between the lines to a and to b, in degrees to two places."""
    with localcontext(CALC) as ctx:
        ctx.prec += 10
        ux, uy, vx, vy = a.x - at.x, a.y - at.y, b.x - at.x, b.y - at.y
        if (ux == 0 and uy == 0) or (vx == 0 and vy == 0):
            raise GeometryRefused("an angle needs three different points")
        cross, dot = abs(ux * vy - uy * vx), ux * vx + uy * vy
        if dot == 0:
            found = Decimal(90)
        else:
            found = _arctan(cross / abs(dot)) * 180 / PI
            if dot < 0:
                found = 180 - found
        return found.quantize(TWO_PLACES)


def _span(a: Point, b: Point) -> Decimal:
    return ((b.x - a.x) ** 2 + (b.y - a.y) ** 2).sqrt()


def three_point_radius(a: Point, b: Point, c: Point) -> Decimal:
    """The radius, in points, of the circle through three points on its edge."""
    with localcontext(CALC) as ctx:
        ctx.prec += 10
        twice_area = abs((b.x - a.x) * (c.y - a.y) - (c.x - a.x) * (b.y - a.y))
        sides = _span(a, b) * _span(b, c) * _span(c, a)
        if sides == 0 or twice_area / sides < Decimal("1e-9"):
            raise GeometryRefused("the three points lie on a line: no circle goes through them")
        return sides / (2 * twice_area)


def value_text(kind: str, pts: Sequence[Point], stated_scale: str | None, metric: bool) -> str:
    """The words kept in a Check markup, e.g. "Angle 90.00°" or "Radius 2.00 LF"."""
    if kind not in POINTS:
        raise GeometryRefused(f"{kind!r} is not a check: choose {', '.join(POINTS)}")
    if len(pts) != POINTS[kind]:
        raise GeometryRefused(f"{kind} takes {POINTS[kind]} points")
    if kind == "Angle":
        return f"Angle {angle(pts[0], pts[1], pts[2])}°"
    if stated_scale is None:
        raise GeometryRefused(f"{kind} needs a passing scale check on this sheet (8.1 step 4)")
    with localcontext(CALC):
        if kind == "3-point radius":
            size = three_point_radius(pts[0], pts[1], pts[2])
        else:
            size = _span(pts[0], pts[1])
        if size <= 0:
            raise GeometryRefused(f"the two points of a {kind.lower()} are the same")
        real = (size * measure.real_per_point(stated_scale, metric)).quantize(TWO_PLACES)
    unit = "M" if metric else "LF"
    if kind == "Diameter":
        return f"Diameter {real} {unit}"
    return f"Radius {real} {unit}" + (" (3 points)" if kind == "3-point radius" else "")
