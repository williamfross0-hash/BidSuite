"""Scale verification (design 8.1 step 4; B34).

The user picks the two ends of a written dimension (PDF points) and enters the stated scale
and the written value: feet and inches, or m or mm on a metric bid. The distance between the
points, through the stated scale, is compared with the written value; the check passes when
the difference is within the tolerance. All arithmetic is Decimal in the 5.1 CALC context.

Stated scales read: 1/4" = 1'-0" (and 1 1/2" = 1'-0", 3" = 1'-0"), 1" = 20' and 1:50.
TODO(design): 8.1 "pass or fail against the bid's tolerance": the tolerance's form is not
stated; it is read as a fraction of the written value (0.02 = 2 %), passed by the caller
until the intake page (8.1 step 1) stores it. An Unknown tolerance refuses the check.
"""

import re
from decimal import Decimal, localcontext

from app.rules.contracts import CALC, Marker
from app.rules.tracked import Tracked
from app.takeoff.analyzer import normalise
from app.takeoff.contracts import (
    POINTS_PER_INCH,
    ScaleCheckInput,
    ScaleCheckOutcome,
    ScaleResult,
)

# 12, 12.5, 1/2, 1 1/2 or 1-1/2 (8.9.1: drawings and the presets write 1-1/2" = 1'-0")
_NUMBER = r"(\d+(?:\.\d+)?|\d+(?:\s+|\s*-\s*)\d+/\d+|\d+/\d+)"
_ARCH = re.compile(rf"^{_NUMBER}\s*\"\s*=\s*1\s*'\s*-?\s*0\s*\"$")
_ENG = re.compile(r"^1\s*\"\s*=\s*(\d+(?:\.\d+)?)\s*'$")
_RATIO = re.compile(r"^1\s*:\s*(\d+(?:\.\d+)?)$")
_FEET_INCHES = re.compile(rf"^(?:(\d+(?:\.\d+)?)\s*')?\s*-?\s*(?:{_NUMBER}\s*\")?$")
_METRIC = re.compile(r"^(\d+(?:\.\d+)?)\s*(mm|m)$", re.IGNORECASE)
_INCHES_PER_METRE = Decimal("39.37007874015748031496062992")  # 1 / 0.0254, 28 digits


def _number(text: str) -> Decimal:
    """12, 12.5, 1/2, 1 1/2 or 1-1/2 as a Decimal."""
    parts = re.split(r"[\s-]+", text.strip())
    whole = Decimal(parts[0]) if len(parts) == 2 else Decimal(0)
    frac = parts[-1]
    if "/" in frac:
        top, bottom = frac.split("/")
        if Decimal(bottom) == 0:
            raise ValueError(f"unreadable number {text!r}")
        return whole + Decimal(top) / Decimal(bottom)
    return whole + Decimal(frac)


def real_inches_per_paper_inch(stated_scale: str) -> Decimal:
    """How many real inches one inch on the sheet stands for. ValueError if unreadable."""
    text = normalise(stated_scale).strip()
    with localcontext(CALC):
        if m := _ARCH.match(text):
            paper = _number(m.group(1))
            if paper == 0:
                raise ValueError(f"unreadable scale {stated_scale!r}")
            return Decimal(12) / paper
        if m := _ENG.match(text):
            return Decimal(12) * Decimal(m.group(1))
        if m := _RATIO.match(text):
            return Decimal(m.group(1))
    raise ValueError(f"unreadable scale {stated_scale!r}")


def written_length(written_value: str, metric: bool) -> Decimal:
    """The written value in feet, or in metres on a metric bid. ValueError if unreadable or
    in the other unit system (8.1: "feet and inches, or m or mm on a metric bid")."""
    text = normalise(written_value).strip()
    with localcontext(CALC):
        if metric:
            if m := _METRIC.match(text):
                value = Decimal(m.group(1))
                return value / 1000 if m.group(2).lower() == "mm" else value
        elif text and (m := _FEET_INCHES.match(text)) and (m.group(1) or m.group(2)):
            feet = Decimal(m.group(1)) if m.group(1) else Decimal(0)
            inches = _number(m.group(2)) if m.group(2) else Decimal(0)
            return feet + inches / 12
    unit = "m or mm" if metric else "feet and inches"
    raise ValueError(f"unreadable written value {written_value!r} (expected {unit})")


class Checker:
    """ScaleChecker."""

    def check(self, entry: ScaleCheckInput) -> ScaleCheckOutcome:
        if entry.tolerance.value is None:
            raise ValueError("the bid's scale-check tolerance is Unknown")
        factor = real_inches_per_paper_inch(entry.stated_scale)
        written = written_length(entry.written_value, entry.metric)
        with localcontext(CALC):
            dx = entry.second.x - entry.first.x
            dy = entry.second.y - entry.first.y
            paper_inches = (dx * dx + dy * dy).sqrt() / POINTS_PER_INCH
            real_inches = paper_inches * factor
            measured = real_inches / _INCHES_PER_METRE if entry.metric else real_inches / 12
            difference = abs(measured - written)
            allowed = written * entry.tolerance.value
            result = ScaleResult.PASS if difference <= allowed else ScaleResult.FAIL
        source = "scale check (8.1 step 4)"
        return ScaleCheckOutcome(
            measured=Tracked(measured, Marker.NONE, source_ref=source).rounded(),
            written=Tracked(written, Marker.NONE, source_ref=source).rounded(),
            difference=Tracked(difference, Marker.NONE, source_ref=source).rounded(),
            result=result,
        )
