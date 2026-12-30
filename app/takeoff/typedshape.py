"""Type the size (design 8.9.2; block T7): a Length, Area or Volume given by numbers from a
start point, drawn at the scale in use.

The typed values are the source: expand() works the points out from them here, in Decimal, at
preview and again at save, so the saved quantity is the typed size and not the browser's
drawing. A rectangle starts at its lower left corner and a circle at its centre, on the sheet
as viewed; sides run one after another (0 degrees to the right, counter-clockwise positive).

TODO(design): 8.9.2 does not say which corner a rectangle starts from; the lower left is used.

A circle is kept as 72 short sides. Their distance from the centre is set so that the outline
has the circle's own area (an Area or Volume) or its circumference (a Length).
"""

from collections.abc import Sequence
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any

from app.rules.contracts import CALC
from app.takeoff import measure
from app.takeoff.contracts import Point
from app.takeoff.measure import PI, GeometryRefused
from app.takeoff.scale import written_length

TOOLS = ("Length", "Area", "Volume")
CIRCLE_SIDES = 72
MOST_SIDES = 200
_PLACES = Decimal("0.000001")
_CLOSE = Decimal("0.5")  # points: a last side that comes back this near the start closes there


def sine_cosine(degrees: Decimal) -> tuple[Decimal, Decimal]:
    """Sine and cosine of an angle in degrees, in Decimal (5.1); exact at the right angles."""
    turn = degrees % 360
    turn = turn + 360 if turn < 0 else turn
    exact = {0: (0, 1), 90: (1, 0), 180: (0, -1), 270: (-1, 0)}
    if turn in (0, 90, 180, 270):
        s, c = exact[int(turn)]
        return Decimal(s), Decimal(c)
    with localcontext(CALC) as ctx:
        ctx.prec += 6
        x = turn * PI / 180
        sine, cosine, term, n = Decimal(0), Decimal(0), Decimal(1), 0
        while abs(term) > Decimal(10) ** -(ctx.prec - 2):
            if n % 2 == 0:
                cosine += term if n % 4 == 0 else -term
            else:
                sine += term if n % 4 == 1 else -term
            n += 1
            term = term * x / n
        return sine, cosine


def _number(raw: object) -> Decimal | None:
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def size(raw: object, what: str, metric: bool) -> Decimal:
    """A typed size: a plain number of feet (metres on a metric sheet), or 12'-6"."""
    text = str(raw or "").strip()
    value = _number(text)
    if value is None:
        try:
            value = written_length(text, metric)
        except ValueError:
            unit = "metres, such as 3.5" if metric else "feet, such as 12.5 or 12'-6\""
            raise GeometryRefused(f"enter {what} in {unit}") from None
    if value <= 0:
        raise GeometryRefused(f"{what} is above 0")
    return value


def _sides(raw: object, metric: bool) -> list[tuple[Decimal, Decimal]]:
    if not isinstance(raw, list) or not raw:
        raise GeometryRefused("add at least one side")
    if len(raw) > MOST_SIDES:
        raise GeometryRefused(f"at most {MOST_SIDES} sides")
    out = []
    for n, side in enumerate(raw, start=1):
        if not isinstance(side, dict):
            raise GeometryRefused("a side is a length and an angle")
        angle = _number(side.get("angle"))
        if angle is None or abs(angle) > 360:
            raise GeometryRefused(f"side {n}: enter its angle in degrees, 0 to 360")
        out.append((size(side.get("length"), f"side {n}'s length", metric), angle))
    return out


def _outline(tool: str, typed: dict[str, Any], metric: bool) -> list[tuple[Decimal, Decimal]]:
    """The corners from the start, in real units, x to the right and y up as viewed."""
    zero, shape = Decimal(0), typed.get("shape")
    if shape == "rectangle":
        w = size(typed.get("width"), "the width", metric)
        h = size(typed.get("height"), "the height", metric)
        return [(zero, zero), (w, zero), (w, h), (zero, h)]
    if shape == "circle":
        r, n = size(typed.get("radius"), "the radius", metric), CIRCLE_SIDES
        if tool == "Length":
            reach = r * PI / (n * sine_cosine(Decimal(180) / n)[0])
        else:
            reach = r * (2 * PI / (n * sine_cosine(Decimal(360) / n)[0])).sqrt()
        turns = [sine_cosine(Decimal(360) * k / n) for k in range(n)]
        return [(reach * c, reach * s) for s, c in turns]
    if shape == "sides":
        at = [(zero, zero)]
        for length, angle in _sides(typed.get("sides"), metric):
            s, c = sine_cosine(angle)
            at.append((at[-1][0] + length * c, at[-1][1] + length * s))
        return at
    raise GeometryRefused("type a rectangle, a circle or sides")


def start_of(typed: object) -> list[Any]:
    """The start point as [[x, y]], to find the scale in use there."""
    if not isinstance(typed, dict):
        raise GeometryRefused("the typed size is an object")
    measure.points([typed.get("start")], 1, "the start")
    return [typed["start"]]


def corners(tool: str, typed: dict[str, Any], stated_scale: str, metric: bool) -> list[Point]:
    """The typed shape's points on the sheet; a closed Length ends where it began."""
    if tool not in TOOLS:
        raise GeometryRefused("only a Length, an Area or a Volume can be typed")
    start = measure.points(start_of(typed), 1, "the start")[0]
    turn = _number(typed.get("turn") or 0)
    if turn is None or turn not in (0, 90, 180, 270):
        raise GeometryRefused("the sheet is turned by 0, 90, 180 or 270 degrees")
    with localcontext(CALC):
        real = _outline(tool, typed, metric)
        per = measure.real_per_point(stated_scale, metric)
        s, c = sine_cosine(turn)  # viewed clockwise by `turn`: turn the shape back on the page
        out = [
            Point(
                (start.x + (x * c - y * s) / per).quantize(_PLACES),
                (start.y + (x * s + y * c) / per).quantize(_PLACES),
            )
            for x, y in real
        ]
        last = out[-1]
        gap = ((last.x - out[0].x) ** 2 + (last.y - out[0].y) ** 2).sqrt()
    comes_back = typed.get("shape") == "sides" and len(out) > 3 and gap <= _CLOSE
    if comes_back:
        out.pop()
    if tool == "Length" and (comes_back or typed.get("shape") != "sides"):
        out.append(out[0])
    return out


def kept(typed: dict[str, Any]) -> dict[str, Any]:
    """The typed values as stored with the measurement: as typed, nothing else."""
    out: dict[str, Any] = {"shape": typed["shape"], "start": [str(v) for v in typed["start"]]}
    out["turn"] = int(typed.get("turn") or 0)
    if typed["shape"] == "sides":
        out["sides"] = [{k: str(s[k]).strip() for k in ("length", "angle")} for s in typed["sides"]]
    else:
        names = ["width", "height"] if typed["shape"] == "rectangle" else ["radius"]
        out |= {k: str(typed[k]).strip() for k in names}
    return out


def words(typed: dict[str, Any], points: Sequence[object]) -> str:
    """The typed values for Formula or Dimensions."""
    if typed["shape"] == "rectangle":
        return f"Typed rectangle {typed['width']} x {typed['height']}"
    if typed["shape"] == "circle":
        return f"Typed circle, radius {typed['radius']}"
    sides = ", ".join(f"{s['length']} at {s['angle']}°" for s in typed["sides"])
    return f"Typed sides {sides} ({len(points)} points)"
