"""A parallel copy of a drawn shape (design 8.9.2 Offset; block T8), in Decimal PDF points.

Corners are mitred up to 4 times the distance and bevelled beyond it. A shape the distance
does not fit is refused, never repaired: a side that would vanish or turn round, or a closed
shape that would cross itself, has no parallel copy that measures right.
"""

from collections.abc import Sequence
from decimal import Decimal, localcontext

from app.rules.contracts import CALC
from app.takeoff import measure
from app.takeoff.contracts import Point
from app.takeoff.measure import GeometryRefused

MITRE_LIMIT = 4
_PLACES = Decimal("0.000001")
COLLAPSES = "the offset is too far for this shape: a side of it would disappear"

Vector = tuple[Decimal, Decimal]


def _dedupe(pts: Sequence[Point]) -> list[Point]:
    out: list[Point] = []
    for p in pts:
        if not out or p != out[-1]:
            out.append(p)
    return out


def _unit(a: Point, b: Point) -> Vector:
    dx, dy = b.x - a.x, b.y - a.y
    size = (dx * dx + dy * dy).sqrt()
    return dx / size, dy / size


def _corner(p: Point, u: Vector, v: Vector, s: Decimal) -> list[Point]:
    """The corner at p between sides along u and v, moved s to the left (right when < 0)."""
    dot, cross = u[0] * v[0] + u[1] * v[1], u[0] * v[1] - u[1] * v[0]
    n, m = (-u[1], u[0]), (-v[1], v[0])
    outer = cross * s <= 0  # the side on which the corner opens up
    # the mitre is distance x sqrt(2 / (1 + dot)); over the limit when 2 > limit^2 (1 + dot)
    if dot <= Decimal("-0.999999999") or (outer and 2 > MITRE_LIMIT**2 * (1 + dot)):
        if not outer:
            raise GeometryRefused(COLLAPSES)
        return [Point(p.x + s * n[0], p.y + s * n[1]), Point(p.x + s * m[0], p.y + s * m[1])]
    k = s / (1 + dot)
    return [Point(p.x + k * (n[0] + m[0]), p.y + k * (n[1] + m[1]))]


def _turn(a: Point, b: Point, c: Point) -> Decimal:
    return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)


def _crosses_itself(ring: Sequence[Point]) -> bool:
    n = len(ring)
    sides = [(ring[i], ring[(i + 1) % n]) for i in range(n)]
    for i, (a, b) in enumerate(sides):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue  # neighbours round the start
            c, d = sides[j]
            if max(a.x, b.x) < min(c.x, d.x) or max(c.x, d.x) < min(a.x, b.x):
                continue
            if max(a.y, b.y) < min(c.y, d.y) or max(c.y, d.y) < min(a.y, b.y):
                continue
            if _turn(a, b, c) * _turn(a, b, d) <= 0 and _turn(c, d, a) * _turn(c, d, b) <= 0:
                return True
    return False


def holds(ring: Sequence[Point], p: Point) -> bool:
    """Whether a closed outline holds a point; a point on a side counts as inside."""
    inside = False
    for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
        if (
            _turn(a, b, p) == 0
            and min(a.x, b.x) <= p.x <= max(a.x, b.x)
            and min(a.y, b.y) <= p.y <= max(a.y, b.y)
        ):
            return True
        if (a.y > p.y) != (b.y > p.y) and p.x < a.x + (p.y - a.y) * (b.x - a.x) / (b.y - a.y):
            inside = not inside
    return inside


def parallel(pts: Sequence[Point], distance: Decimal, *, closed: bool, side: str) -> list[Point]:
    """The points moved `distance` (PDF points, above 0). side: outward or inward of a closed
    shape (given without its closing point), left or right of an open run as it was drawn."""
    allowed = ("outward", "inward") if closed else ("left", "right")
    if side not in allowed:
        raise GeometryRefused(f"offset this shape {' or '.join(allowed)}")
    if distance <= 0:
        raise GeometryRefused("the offset distance is above 0")
    with localcontext(CALC):
        shape = _dedupe(pts)
        if closed and len(shape) > 1 and shape[0] == shape[-1]:
            shape.pop()
        if len(shape) < (3 if closed else 2):
            raise GeometryRefused("the shape has too few points to offset")
        s = distance if side == "left" else -distance
        if closed:
            twice = sum(
                (a.x * b.y - b.x * a.y for a, b in zip(shape, [*shape[1:], shape[0]], strict=True)),
                Decimal(0),
            )
            if twice == 0:
                raise GeometryRefused("the shape has no area to offset")
            s = distance if (twice > 0) == (side == "inward") else -distance
        n = len(shape)
        ends = range(n) if closed else range(n - 1)
        along = [_unit(shape[i], shape[(i + 1) % n]) for i in ends]
        moved: list[list[Point]] = []  # the new point or points at each old corner
        for i, p in enumerate(shape):
            if closed or 0 < i < n - 1:
                moved.append(_corner(p, along[i - 1], along[i % len(along)], s))
            else:  # an end of an open run
                u = along[0] if i == 0 else along[-1]
                moved.append([Point(p.x - s * u[1], p.y + s * u[0])])
        for i, u in enumerate(along):  # every side keeps its direction, or it has collapsed
            a, b = moved[i][-1], moved[(i + 1) % n][0]
            if (b.x - a.x) * u[0] + (b.y - a.y) * u[1] <= _PLACES:
                raise GeometryRefused(COLLAPSES)
        out = [Point(p.x.quantize(_PLACES), p.y.quantize(_PLACES)) for c in moved for p in c]
        if closed and _crosses_itself(out):
            raise GeometryRefused("the offset is too far for this shape: it would cross itself")
        return out


def points_of(opening: measure.Opening) -> list[Point]:
    """An opening's points; an ellipse or circle by the ends of its axes."""
    if not isinstance(opening, measure.Round):
        return list(opening)
    return measure.round_ends(opening)
