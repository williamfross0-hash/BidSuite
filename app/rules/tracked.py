"""Tracked values, totals and dates, exactly as design 5.1 defines them (block B07).

The 5.1 code is copied unchanged except for formatting. Marker, CALC, STORE, CENT and
NotApplicableFactor are defined once in app.rules.contracts and re-exported here.

TODO(design): 5.1 refuses binary floats but not bool ("if isinstance(self.value, int) and
not isinstance(self.value, bool)"), so Tracked(True, Marker.NONE) is accepted as written.
TODO(design): 5.1 "a duration in working days needs the calendar the source names and is
Unknown without one": no calendar is defined; nothing here counts working days.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext

from app.rules.contracts import CALC, CENT, STORE, Marker, NotApplicableFactor

__all__ = [
    "CALC",
    "CENT",
    "STORE",
    "Marker",
    "NotApplicableFactor",
    "Total",
    "Tracked",
    "TrackedDate",
    "total",
]

_HAS_VALUE = (Marker.NONE, Marker.NOT_VERIFIED, Marker.KNOWN_ZERO)
_NO_VALUE = (Marker.UNKNOWN, Marker.NOT_APPLICABLE)


@dataclass(frozen=True)
class Tracked:
    """A quantity, price, rate, percentage or duration (durations in the unit their column
    names)."""

    value: Decimal | None
    marker: Marker
    source_ref: str | None = None
    as_of: date | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.value, float):
            raise TypeError("binary floats are not allowed; use Decimal")
        if isinstance(self.value, int) and not isinstance(self.value, bool):
            object.__setattr__(self, "value", Decimal(self.value))
        if self.marker in _HAS_VALUE and self.value is None:
            raise ValueError(f"{self.marker or 'a plain value'} needs a value")
        if self.marker in _NO_VALUE and self.value is not None:
            raise ValueError(f"{self.marker} must not carry a value")
        if self.marker is Marker.KNOWN_ZERO and self.value != 0:
            raise ValueError("Known zero must be 0")
        if self.marker in (Marker.NOT_APPLICABLE, Marker.KNOWN_ZERO) and not self.reason:
            raise ValueError(f"{self.marker} requires a reason")

    # ---- constructors ----
    @classmethod
    def unknown(cls, reason: str) -> Tracked:
        return cls(None, Marker.UNKNOWN, reason=reason)

    @classmethod
    def not_applicable(cls, reason: str) -> Tracked:
        return cls(None, Marker.NOT_APPLICABLE, reason=reason)

    @classmethod
    def known_zero(cls, reason: str) -> Tracked:
        return cls(Decimal(0), Marker.KNOWN_ZERO, reason=reason)

    # ---- state ----
    @property
    def usable(self) -> bool:
        """True only for a confirmed value: plain or Known zero (Not verified is not usable for
        approval)."""
        return self.marker in (Marker.NONE, Marker.KNOWN_ZERO)

    def _weakest(self, other: Tracked) -> Marker:
        return (
            Marker.NOT_VERIFIED
            if Marker.NOT_VERIFIED in (self.marker, other.marker)
            else Marker.NONE
        )

    def _calc(self, v: Decimal, other: Tracked) -> Tracked:
        return Tracked(v, self._weakest(other), source_ref="calculated")

    # ---- arithmetic: Unknown never becomes zero ----
    def _additive(
        self, other: Tracked, op: Callable[[Decimal, Decimal], Decimal], sign: int
    ) -> Tracked:
        na = Marker.NOT_APPLICABLE
        if self.marker is na and other.marker is na:
            return Tracked.not_applicable("all components not applicable")
        if other.marker is na:  # Not applicable adds nothing
            return self
        if self.marker is na:
            return other if sign > 0 else other.negate()
        if self.value is None or other.value is None:
            return Tracked.unknown("an operand is Unknown")
        with localcontext(CALC):
            return self._calc(op(self.value, other.value), other)

    def _multiplicative(self, other: Tracked, op: Callable[[Decimal, Decimal], Decimal]) -> Tracked:
        if Marker.NOT_APPLICABLE in (self.marker, other.marker):
            raise NotApplicableFactor("a Not applicable value cannot be a factor or divisor")
        if self.value is None or other.value is None:
            return Tracked.unknown("an operand is Unknown")
        with localcontext(CALC):
            return self._calc(op(self.value, other.value), other)

    def negate(self) -> Tracked:
        if self.value is None:
            return self
        return Tracked(-self.value, self.marker, self.source_ref, self.as_of, self.reason)

    def __add__(self, o: Tracked) -> Tracked:
        return self._additive(o, lambda a, b: a + b, +1)

    def __sub__(self, o: Tracked) -> Tracked:
        return self._additive(o, lambda a, b: a - b, -1)

    def __mul__(self, o: Tracked) -> Tracked:
        return self._multiplicative(o, lambda a, b: a * b)

    def __truediv__(self, o: Tracked) -> Tracked:
        if Marker.NOT_APPLICABLE in (self.marker, o.marker):
            raise NotApplicableFactor("a Not applicable value cannot be a factor or divisor")
        if o.value is not None and o.value == 0:
            return Tracked.unknown("division by zero")  # matches Product 3 T5 labor hours
        return self._multiplicative(o, lambda a, b: a / b)

    # ---- comparison: an Unknown answer is None, and a check treats None as failed ----
    def ge(self, o: Tracked) -> bool | None:
        if Marker.NOT_APPLICABLE in (self.marker, o.marker):
            raise NotApplicableFactor("a Not applicable value cannot be compared")
        if self.value is None or o.value is None:
            return None
        return self.value >= o.value

    # ---- rounding (half-up, as Excel ROUND) ----
    def rounded(self, places: Decimal = STORE) -> Tracked:
        if self.value is None:
            return self
        return Tracked(
            self.value.quantize(places, rounding=ROUND_HALF_UP),
            self.marker,
            self.source_ref,
            self.as_of,
            self.reason,
        )

    def to_cents(self) -> Tracked:
        return self.rounded(CENT)


@dataclass(frozen=True)
class Total:
    """Result of total(): never a complete total while any component is Unknown."""

    known_subtotal: Decimal
    unknown_count: int
    not_verified_count: int
    component_count: int
    not_applicable_count: int

    @property
    def complete(self) -> bool:
        return self.unknown_count == 0

    def as_tracked(self) -> Tracked:
        if self.unknown_count:
            return Tracked.unknown(f"{self.unknown_count} component(s) Unknown")
        if self.component_count == self.not_applicable_count:
            if self.component_count == 0:
                return Tracked.known_zero("no components")
            return Tracked.not_applicable("all components not applicable")
        marker = Marker.NOT_VERIFIED if self.not_verified_count else Marker.NONE
        return Tracked(self.known_subtotal, marker, source_ref="calculated")


def total(values: Iterable[Tracked]) -> Total:
    """Sums tracked values. Use this, never Python's sum(), for any total shown or checked."""
    s, unk, nv, n, na = Decimal(0), 0, 0, 0, 0
    with localcontext(CALC):
        for v in values:
            n += 1
            if v.marker is Marker.NOT_APPLICABLE:
                na += 1
            elif v.value is None:
                unk += 1
            else:
                s += v.value
                nv += v.marker is Marker.NOT_VERIFIED
    return Total(s, unk, nv, n, na)


@dataclass(frozen=True)
class TrackedDate:
    """A date or a time-zone-aware date and time that can be Unknown. Known zero does not apply."""

    value: date | datetime | None
    marker: Marker
    source_ref: str | None = None
    as_of: date | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.marker is Marker.KNOWN_ZERO:
            raise ValueError("Known zero does not apply to a date")
        if self.marker in (Marker.NONE, Marker.NOT_VERIFIED) and self.value is None:
            raise ValueError("a date with this marker needs a value")
        if self.marker in _NO_VALUE and self.value is not None:
            raise ValueError(f"{self.marker} must not carry a value")
        if self.marker is Marker.NOT_APPLICABLE and not self.reason:
            raise ValueError("Not applicable requires a reason")
        if isinstance(self.value, datetime) and self.value.tzinfo is None:
            raise ValueError("a date and time must carry its time zone")

    @classmethod
    def unknown(cls, reason: str) -> TrackedDate:
        return cls(None, Marker.UNKNOWN, reason=reason)

    def days_until(self, later: TrackedDate) -> Tracked:
        """Calendar days from this date to a later one; Unknown if either is Unknown."""
        if Marker.NOT_APPLICABLE in (self.marker, later.marker):
            raise NotApplicableFactor("a Not applicable date cannot be used in a calculation")
        if self.value is None or later.value is None:
            return Tracked.unknown("a date is Unknown")
        a = self.value.date() if isinstance(self.value, datetime) else self.value
        b = later.value.date() if isinstance(later.value, datetime) else later.value
        weak = (
            Marker.NOT_VERIFIED
            if Marker.NOT_VERIFIED in (self.marker, later.marker)
            else Marker.NONE
        )
        return Tracked(Decimal((b - a).days), weak, source_ref="calculated")

    def plus_days(self, days: Tracked) -> TrackedDate:
        """Moves the date by a whole number of calendar days; Unknown if either is Unknown."""
        if Marker.NOT_APPLICABLE in (self.marker, days.marker):
            raise NotApplicableFactor("a Not applicable value cannot be used in a calculation")
        if self.value is None or days.value is None:
            return TrackedDate.unknown("a date or day count is Unknown")
        if days.value != days.value.to_integral_value():
            raise ValueError("calendar days must be whole")
        weak = (
            Marker.NOT_VERIFIED
            if Marker.NOT_VERIFIED in (self.marker, days.marker)
            else Marker.NONE
        )
        return TrackedDate(
            self.value + timedelta(days=int(days.value)), weak, source_ref="calculated"
        )
