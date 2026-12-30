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
from decimal import ROUND_HALF_UP, Decimal, localcontext
from math import gcd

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


real_per_point = _real_per_point  # for the look-only checks (8.9.2)


def _plain(value: Decimal) -> Tracked:
    return Tracked(value, Marker.NONE, source_ref=SOURCE).rounded()


def feet_inches(feet: Decimal) -> str:
    """A length in feet as 20'-0 13/16", to the nearest 1/16 inch (8.9.1; shown only)."""
    total = int((feet * 192).to_integral_value(rounding=ROUND_HALF_UP))
    sixteenths, over = total % 192, total // 192
    inches, part = divmod(sixteenths, 16)
    if not part:
        return f"{over}'-{inches}\""
    step = gcd(part, 16)
    return f"{over}'-{inches} {part // step}/{16 // step}\""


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


MOST_VERTICAL_RUNS = 10_000


def with_vertical(plan: Quantity, raw: object) -> tuple[Quantity, dict[str, str]]:
    """B166: drops and risers on a length. The drawing shows a run in plan only, so each
    vertical run is entered as a count and a height (feet, or m on a metric sheet):
    quantity = plan length + count x height. Returns the quantity (gross = the plan length)
    and the stored {"count", "each"} text.
    TODO(design): 8.1 step 6 names no vertical runs; added at the owner's direction (2026-12-28)."""
    if not isinstance(raw, dict):
        raise GeometryRefused("drops and risers are a count and a height")
    try:
        number, each = Decimal(str(raw.get("count", ""))), Decimal(str(raw.get("each", "")))
    except ArithmeticError:
        raise GeometryRefused("drops and risers: enter a whole count and a height") from None
    whole = number.is_finite() and number == number.to_integral_value()
    if not whole or not 1 <= number <= MOST_VERTICAL_RUNS:
        raise GeometryRefused("drops and risers: the count is a whole number, 1 or more")
    if not each.is_finite() or each <= 0:
        raise GeometryRefused("drops and risers: the height is a number above 0")
    if plan.quantity.value is None:
        raise GeometryRefused("drops and risers need a measured length")
    with localcontext(CALC):
        value = plan.quantity.value + number * each
    stored = {"count": str(int(number)), "each": str(each)}
    return Quantity(_plain(value), plan.unit, plan.quantity, plan.deducted), stored


def _number(raw: object, what: str, *, zero_ok: bool = False) -> Decimal:
    try:
        value = Decimal(str(raw).strip())
    except ArithmeticError:
        raise GeometryRefused(f"{what} is a number") from None
    if not value.is_finite() or value < 0 or (value == 0 and not zero_ok):
        raise GeometryRefused(f"{what} is a number {'of 0 or more' if zero_ok else 'above 0'}")
    return value


PI = Decimal("3.14159265358979323846264338327950288")


def _tangent(degrees: Decimal) -> Decimal:
    """tan of an angle in degrees, in Decimal (no binary floats, 5.1): Taylor series of sine
    and cosine, which converge quickly below 90 degrees."""
    with localcontext(CALC) as ctx:
        ctx.prec += 6
        x = degrees * PI / Decimal(180)
        sine, cosine, term, n = Decimal(0), Decimal(0), Decimal(1), 0
        while abs(term) > Decimal(10) ** -(ctx.prec - 2):
            if n % 2 == 0:
                cosine += term if n % 4 == 0 else -term
            else:
                sine += term if n % 4 == 1 else -term
            n += 1
            term = term * x / n
        return sine / cosine


def slope_ratio(raw: object) -> tuple[Decimal, dict[str, str]]:
    """8.9.2 Slope: rise over run from one of the three ways to enter it, with the text kept
    on the measurement: {"rise", "run"}, {"degrees"} (0 < d < 90) or {"percent"} (g > 0)."""
    if not isinstance(raw, dict):
        raise GeometryRefused("the slope is a rise and a run, degrees or a percent grade")
    if str(raw.get("degrees", "")).strip():
        d = _number(raw["degrees"], "the slope in degrees")
        if d >= 90:
            raise GeometryRefused("the slope in degrees is below 90")
        return _tangent(d), {"degrees": str(d)}
    if str(raw.get("percent", "")).strip():
        g = _number(raw["percent"], "the slope in percent")
        return g / Decimal(100), {"percent": str(g)}
    rise = _number(raw.get("rise", ""), "the slope's rise", zero_ok=True)
    run = _number(raw.get("run", ""), "the slope's run")
    with localcontext(CALC):
        return rise / run, {"rise": str(rise), "run": str(run)}


def slope_words(stored: dict[str, str]) -> str:
    """The stored slope as the Estimator entered it."""
    if "degrees" in stored:
        return f"{stored['degrees']} degrees"
    if "percent" in stored:
        return f"{stored['percent']} percent"
    return f"{stored['rise']} in {stored['run']}"


def with_slope(flat: Quantity, raw: object) -> tuple[Quantity, dict[str, str]]:
    """B167, 8.9.2: a sloped run or surface drawn in plan:
    quantity = plan quantity x sqrt(1 + (rise/run)^2). gross keeps the plan quantity."""
    ratio, stored = slope_ratio(raw)
    if flat.quantity.value is None:
        raise GeometryRefused("a slope needs a measured quantity")
    with localcontext(CALC):
        value = flat.quantity.value * (Decimal(1) + ratio * ratio).sqrt()
    return Quantity(_plain(value), flat.unit, flat.gross, flat.deducted), stored


def wall(
    pts: Sequence[Point],
    raw_height: object,
    stated_scale: str,
    metric: bool,
    *,
    blank_unknown: bool = False,
) -> tuple[Quantity, str]:
    """B167: wall area = the length drawn in plan x a height (feet, or m on a metric sheet),
    in SF or M2. For duct wrap, insulation, wall finishes. gross = the area; no deductions.
    TODO(design): 8.1 step 6 names no wall area; added at the owner's direction (2026-12-28)."""
    run = length(pts, stated_scale, metric).quantity.value
    if run is None:
        raise GeometryRefused("the wall has no length")
    unit = (METRIC_UNITS if metric else IMPERIAL_UNITS)["Area"]
    if blank_unknown and not str(raw_height or "").strip():  # 8.9.2 Also save: never zero
        unknown = Tracked.unknown("wall height not entered")
        return Quantity(unknown, unit, unknown, _plain(Decimal(0))), ""
    height = _number(raw_height, "the wall height")
    with localcontext(CALC):
        q = _plain(run * height)
    return Quantity(q, unit, q, _plain(Decimal(0))), str(height)


MARK_SHAPES = ("circle", "square", "triangle", "diamond", "cross", "star", "hexagon", "tick")
# TODO(design): 8.9.2 says "one of the viewer's palette" and names no colours; these eight
# are the smallest set that tells eight tags apart (also labelled, so never colour alone).
MARK_COLOURS = ("blue", "orange", "green", "red", "purple", "brown", "pink", "grey")


HATCHES = ("solid", "diagonal", "cross", "dots", "horizontal", "vertical")


def hatch(raw: object) -> str:
    """An area's hatch (8.9.3); it is drawn only and changes no quantity."""
    if raw not in HATCHES:
        raise GeometryRefused(f"hatch: one of {', '.join(HATCHES)}")
    return str(raw)


def mark_style(raw: object) -> dict[str, str]:
    """A count's mark shape and colour (8.9.2), as entered; a blank colour is "by tag". size
    is the mark's real size in feet, or m on a metric sheet (8.9.3); it is drawn only."""
    if not isinstance(raw, dict):
        raise GeometryRefused("a mark is a shape and a colour")
    shape, colour = str(raw.get("shape") or "circle"), str(raw.get("colour") or "")
    if shape not in MARK_SHAPES:
        raise GeometryRefused(f"mark shape: one of {', '.join(MARK_SHAPES)}")
    if colour and colour not in MARK_COLOURS:
        raise GeometryRefused(f"mark colour: one of {', '.join(MARK_COLOURS)}")
    style = {"shape": shape, "colour": colour}
    if str(raw.get("size") or "").strip():
        style["size"] = f"{_number(raw['size'], "the mark's real size"):f}"
    return style


@dataclass(frozen=True)
class Round:
    """An ellipse (two opposite corners of its box) or a circle (centre, a point on the
    edge) taken out of an area (8.9.2)."""

    kind: str
    a: Point
    b: Point


Opening = Sequence[Point] | Round


def opening(raw: object) -> Opening:
    """One deduction as sent: a list of points, {"ellipse": [p, p]} or {"circle": [p, p]}."""
    if not isinstance(raw, dict):
        return points(raw, 3, "a deduction")
    kinds = [k for k in ("ellipse", "circle") if k in raw]
    if len(kinds) != 1 or len(raw) != 1:
        raise GeometryRefused("a round deduction is an ellipse or a circle")
    two = points(raw[kinds[0]], 2, f"a {kinds[0]} deduction")
    if len(two) != 2:
        raise GeometryRefused(f"a {kinds[0]} deduction is two points")
    return Round(kinds[0], two[0], two[1])


def round_ends(d: Round) -> list[Point]:
    """The four ends of an ellipse's or circle's axes."""
    a, b = d.a, d.b
    if d.kind == "circle":  # its centre and a point on the edge
        with localcontext(CALC):
            r = ((b.x - a.x) ** 2 + (b.y - a.y) ** 2).sqrt()
        a, b = Point(a.x - r, a.y - r), Point(a.x + r, a.y + r)
    x, y = (a.x + b.x) / 2, (a.y + b.y) / 2
    return [Point(a.x, y), Point(b.x, y), Point(x, a.y), Point(x, b.y)]


def opening_points(d: Opening) -> Decimal:
    """A deduction's area in square points: the polygon's, pi a b or pi r squared."""
    if not isinstance(d, Round):
        return area_points(d)
    with localcontext(CALC):
        dx, dy = d.b.x - d.a.x, d.b.y - d.a.y
        found = PI * (dx * dx + dy * dy) if d.kind == "circle" else PI * abs(dx) * abs(dy) / 4
    if found <= 0:
        raise GeometryRefused(f"the {d.kind} deduction has no area")
    return found


def _area_values(
    outline: Sequence[Point], deductions: Sequence[Opening], scale: str, metric: bool
) -> tuple[Decimal, Decimal, Decimal]:
    """Gross, deducted and net area in real units (unrounded)."""
    with localcontext(CALC):
        per = _real_per_point(scale, metric) ** 2
        gross = area_points(outline) * per
        less = sum((opening_points(d) * per for d in deductions), Decimal(0))
        net = gross - less
    if gross <= 0:
        raise GeometryRefused("the outline has no area")
    if net <= 0:
        raise GeometryRefused("the deductions are as large as the outline")
    return gross, less, net


def area(
    outline: Sequence[Point],
    deductions: Sequence[Opening],
    stated_scale: str,
    metric: bool,
) -> Quantity:
    """Net area = gross outline less each deduction (SF, or M2 on a metric sheet)."""
    gross, less, net = _area_values(outline, deductions, stated_scale, metric)
    unit = (METRIC_UNITS if metric else IMPERIAL_UNITS)["Area"]
    return Quantity(_plain(net), unit, _plain(gross), _plain(less))


def volume(
    outline: Sequence[Point],
    deductions: Sequence[Opening],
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
