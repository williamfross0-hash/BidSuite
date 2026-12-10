"""Dimension calculator for manual takeoff lines (design 8.7a, 8.1 step 6; B39b).

work_out(expression, unit, metric=) reads the line's Formula or Dimensions text and gives
the quantity in the line's unit, with Decimal arithmetic in the 5.1 CALC context:

- dimensions: feet and inches (12'-6", 12' 6 1/2", 6", 12.5', 12.5 ft, 6 in) on an
  imperial bid; m and mm (3.5 m, 450 mm) on a metric bid;
- products with x, × or * (length × width, length × width × depth, a count times a length);
- sums of these with +;
- Unknown (or ?) for a dimension that is not known: the quantity is then Unknown (5.1).

Each term's number of dimensions must fit the unit: LF and M a length, SF and M2 an area,
CY a volume in cubic feet ÷ 27 (8.1 step 6), M3 a volume in m³. A term with no dimension
mark is a count times numbers already in the line's unit (for example "4 x 25" on an LF
line, or "12.5 + 3.25"). Anything else is refused with the reason (FormulaRefused).

TODO(design): 8.7a names no subtraction, brackets or fractions of a foot; built: + only,
no brackets; inch fractions such as 6 1/2" are read. A term without marks is read in the
line's unit; SY and the weight and count units take no dimension conversion.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, localcontext

from app.rules.contracts import CALC, Marker
from app.rules.tracked import Tracked

CUBIC_FEET_PER_CY = Decimal(27)  # 8.1 step 6 "÷ 27 for CY"
DEGREE = {"LF": 1, "SF": 2, "CY": 3, "M": 1, "M2": 2, "M3": 3}
METRIC_UNITS = frozenset({"M", "M2", "M3"})
UNKNOWN_WORDS = frozenset({"unknown", "?"})

_NUM = r"\d+(?:\.\d+)?"
_FEET_INCH = re.compile(
    rf"^(?:(?P<ft>{_NUM})\s*(?:'|ft\b))?\s*-?\s*"
    rf"(?:(?P<inch>{_NUM})?\s*(?:(?P<top>\d+)/(?P<bottom>\d+))?\s*(?:\"|in\b))?$",
    re.IGNORECASE,
)
_METRIC = re.compile(rf"^(?P<n>{_NUM})\s*(?P<u>mm|m)$", re.IGNORECASE)
_PLAIN = re.compile(rf"^{_NUM}$")
_TIMES = re.compile(r"\s*(?:[×*]|\bx\b|(?<=[\d'\"])x(?=[\s\d]))\s*", re.IGNORECASE)
_QUOTES = str.maketrans({"′": "'", "’": "'", "″": '"', "”": '"', "“": '"'})


class FormulaRefused(ValueError):
    """The expression cannot be read; the message says why (8.7a)."""


@dataclass(frozen=True)
class Factor:
    value: Decimal | None  # None = Unknown
    dimension: bool  # a length (feet or metres), not a count
    metric: bool | None  # None for a count or Unknown


def _factor(text: str) -> Factor:
    t = text.strip()
    if t.lower() in UNKNOWN_WORDS:
        return Factor(None, dimension=False, metric=None)
    if _PLAIN.match(t):
        return Factor(Decimal(t), dimension=False, metric=None)
    if m := _METRIC.match(t):
        n = Decimal(m["n"])
        return Factor(n / 1000 if m["u"].lower() == "mm" else n, dimension=True, metric=True)
    m = _FEET_INCH.match(t)
    if m and (m["ft"] or m["inch"] or m["top"]):
        if m["top"] and Decimal(m["bottom"]) == 0:
            raise FormulaRefused(f"{t!r}: an inch fraction cannot divide by 0")
        inches = Decimal(m["inch"] or 0)
        if m["top"]:
            inches += Decimal(m["top"]) / Decimal(m["bottom"])
        return Factor(Decimal(m["ft"] or 0) + inches / 12, dimension=True, metric=False)
    raise FormulaRefused(
        f"cannot read {t!r}: use feet and inches (12'-6\"), decimal feet (12.5'), "
        "m or mm on a metric bid, plain numbers, x for times, + for sums, or Unknown"
    )


@dataclass(frozen=True)
class Worked:
    """The quantity and the expression as stored on the line."""

    quantity: Tracked
    formula: str


def work_out(expression: str, unit: str, *, metric: bool) -> Worked:
    """Work out a manual line's quantity from its Formula or Dimensions text (8.7a)."""
    formula = " ".join(expression.translate(_QUOTES).split())
    if not formula:
        raise FormulaRefused("the formula is empty")
    if any(c in formula for c in "()/-") and not _only_inch_marks(formula):
        raise FormulaRefused("only + and x are read (no brackets, minus or division)")
    want = DEGREE.get(unit, 0)
    unknown = False
    terms: list[Decimal] = []
    with localcontext(CALC):
        for term_text in formula.split("+"):
            parts = _TIMES.split(term_text.strip())
            if not all(p.strip() for p in parts):
                raise FormulaRefused("a + or x has nothing on one side")
            factors = [_factor(p) for p in parts]
            dims = [f for f in factors if f.dimension]
            for f in dims:
                if f.metric != metric:
                    raise FormulaRefused(
                        "m and mm are for a metric bid" if f.metric else
                        "this is a metric bid: enter m or mm, not feet and inches"
                    )  # fmt: skip
            if dims and unit not in DEGREE:
                raise FormulaRefused(f"{unit} takes no dimensions: type numbers only")
            if dims and (unit in METRIC_UNITS) != metric:
                raise FormulaRefused(f"{unit} does not match the bid's units")
            missing = any(f.value is None for f in factors)
            if dims and not missing and len(dims) != want:
                raise FormulaRefused(
                    f"{term_text.strip()!r} has {len(dims)} dimension(s); {unit} needs {want}"
                )
            if missing:
                unknown = True
                continue
            value = Decimal(1)
            for known in (f.value for f in factors if f.value is not None):
                value *= known  # every factor is known here (missing is False)
            if dims and unit == "CY":
                value /= CUBIC_FEET_PER_CY
            terms.append(value)
        if unknown:
            return Worked(Tracked.unknown(f"a dimension is Unknown in: {formula}"), formula)
        result = Decimal(0)
        for v in terms:
            result += v
    quantity = Tracked(result, Marker.NONE, source_ref=f"Manual entry, formula: {formula}")
    return Worked(quantity.rounded(), formula)


def _only_inch_marks(formula: str) -> bool:
    """The dash in 12'-6" and the slash in 6 1/2" are part of a dimension, not operators."""
    stripped = re.sub(r"'\s*-\s*(?=\d)", "' ", formula)
    stripped = re.sub(r"\d+/\d+\s*(?:\"|in\b)", '1"', stripped, flags=re.IGNORECASE)
    return not any(c in stripped for c in "()/-")
