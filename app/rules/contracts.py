"""Frozen contracts for app.rules (design Section 5).

Written by block B07 (design 5.1). Later blocks import these names and never
change them (CLAUDE.md 4). This file holds types, constants and signatures only;
the 5.1 classes that implement them live in app.rules.tracked, the database
fields in app.rules.fields.
"""

from collections.abc import Iterable
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Context, Decimal
from enum import StrEnum
from typing import Protocol, Self

# ---- 5.1 constants ----
# Every calculation uses this context: 28 significant digits, halves rounded up (as Excel does).
CALC = Context(prec=28, rounding=ROUND_HALF_UP)
STORE = Decimal("0.0001")  # numeric(18,4): stored values are rounded half-up to 4 places
CENT = Decimal("0.01")


class NotApplicableFactor(ValueError):
    """A Not applicable value was used as a factor, divisor or comparison."""


class Marker(StrEnum):
    NONE = ""
    UNKNOWN = "Unknown"
    NOT_VERIFIED = "Not verified"
    NOT_APPLICABLE = "Not applicable"
    KNOWN_ZERO = "Known zero"


# ---- 5.1 database layout ----
# A Tracked or TrackedDate field named <name> creates the column <name> plus these four
# companion columns (design 5.1). In Python the column <name> is the model attribute
# <name> + VALUE_ATTR_SUFFIX; the attribute <name> itself reads and writes a Tracked or
# TrackedDate, so model code never handles a bare number or date.
COMPANION_SUFFIXES: tuple[str, str, str, str] = ("_m", "_source", "_asof", "_reason")
VALUE_ATTR_SUFFIX = "_value"
MARKER_MAX_LENGTH = 14  # len("Not applicable"), the longest Marker value


# ---- signatures of the 5.1 classes (implemented in app.rules.tracked) ----
class TrackedValue(Protocol):
    """A quantity, price, rate, percentage or duration (5.1 Tracked)."""

    @property
    def value(self) -> Decimal | None: ...
    @property
    def marker(self) -> Marker: ...
    @property
    def source_ref(self) -> str | None: ...
    @property
    def as_of(self) -> date | None: ...
    @property
    def reason(self) -> str | None: ...
    @property
    def usable(self) -> bool: ...

    def negate(self) -> Self: ...
    def __add__(self, o: Self, /) -> Self: ...
    def __sub__(self, o: Self, /) -> Self: ...
    def __mul__(self, o: Self, /) -> Self: ...
    def __truediv__(self, o: Self, /) -> Self: ...
    def ge(self, o: Self) -> bool | None: ...
    def rounded(self, places: Decimal = ...) -> Self: ...
    def to_cents(self) -> Self: ...


class TotalResult(Protocol):
    """Result of total() (5.1 Total)."""

    @property
    def known_subtotal(self) -> Decimal: ...
    @property
    def unknown_count(self) -> int: ...
    @property
    def not_verified_count(self) -> int: ...
    @property
    def component_count(self) -> int: ...
    @property
    def not_applicable_count(self) -> int: ...
    @property
    def complete(self) -> bool: ...

    def as_tracked(self) -> TrackedValue: ...


class TotalFunction[T: TrackedValue](Protocol):
    """Signature of 5.1 total(): use it, never Python's sum(). T is the Tracked class."""

    def __call__(self, values: Iterable[T], /) -> TotalResult: ...


class TrackedDateValue[T: TrackedValue](Protocol):
    """A date, or a time-zone-aware date and time, that can be Unknown (5.1 TrackedDate).

    T is the Tracked class used for day counts.
    """

    @property
    def value(self) -> date | datetime | None: ...
    @property
    def marker(self) -> Marker: ...
    @property
    def source_ref(self) -> str | None: ...
    @property
    def as_of(self) -> date | None: ...
    @property
    def reason(self) -> str | None: ...

    def days_until(self, later: Self) -> T: ...
    def plus_days(self, days: T) -> Self: ...


# ---- signatures of the 5.1 database fields (implemented in app.rules.fields) ----
class TrackedFieldGroup(Protocol):
    """A model attribute that adds <name> and its four companion columns and their CHECK.

    Implemented by TrackedField() and TrackedDateField(*, with_time: bool = False).
    """

    def contribute_to_class(self, cls: type, name: str) -> None: ...
    def column_names(self, name: str) -> tuple[str, str, str, str, str]: ...
