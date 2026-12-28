"""Reading typed amounts on the after-award pages (blocks B157 and B158; design 5.1).

amount() reads what a person typed: a number of at most four places, "Not applicable: why",
"Known zero: why", or blank for Unknown. zero names the reason kept when a person types 0 on a
page where 0 is an everyday entry (no work billed this month), so 0 is a Known zero with a
reason and blank still means Unknown (5.1).
"""

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from app.estimating.reconcile import tracked
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

PLACES = Decimal("0.0001")
LIMIT = Decimal(10) ** 14


class EntryRefused(ValueError):
    """A typed value or an action was refused; the message says why and what to do."""


def number(text: str, label: str) -> Decimal:
    try:
        value = Decimal(text.replace(",", "").replace("$", "").strip())
    except ArithmeticError:
        raise EntryRefused(f"{label}: give a number, or leave it blank for Unknown") from None
    if not value.is_finite() or abs(value) >= LIMIT:
        raise EntryRefused(f"{label}: the number is too large")
    if value != value.quantize(PLACES):
        raise EntryRefused(f"{label}: use at most 4 decimal places")
    return value


def amount(
    text: str, label: str, source: str, *, zero: str = "", negative: bool = False, na: bool = True
) -> Tracked:
    text = text.strip()
    if not text:
        return Tracked.unknown("not entered")
    head, _, why = text.partition(":")
    makers = {"not applicable": Tracked.not_applicable, "known zero": Tracked.known_zero}
    if head.strip().lower() in makers:
        if not na and head.strip().lower() == "not applicable":
            raise EntryRefused(f"{label}: give an amount; type 0 when there is none")
        if not why.strip():
            raise EntryRefused(f"{label}: give a reason after the colon")
        return makers[head.strip().lower()](why.strip())
    value = number(text, label)
    if value < 0 and not negative:
        raise EntryRefused(f"{label}: it cannot be negative")
    if value == 0:
        if not zero:
            raise EntryRefused(f'{label}: 0 needs a reason: type "Known zero: why"')
        return Tracked.known_zero(zero)
    return Tracked(value, Marker.NONE, source_ref=source)


def percent(text: str, label: str, source: str, *, zero: str = "") -> Tracked:
    """A percentage typed as 10 or 10 %, kept as a fraction."""
    found = amount(text.replace("%", ""), label, source, zero=zero, na=False)
    if found.value is None or found.marker is Marker.KNOWN_ZERO:
        return found
    if found.value > 100:
        raise EntryRefused(f"{label}: a percentage is at most 100")
    return amount(f"{found.value / 100:f}", label, source)


def put(row: Any, values: Mapping[str, Tracked]) -> None:
    for name, value in values.items():
        setattr(row, name, value)


def usable(row: Any, name: str) -> bool:
    return tracked(row, name).usable


def shown(value: Tracked) -> str:
    """The text for an input box: what amount() would read back."""
    if value.marker is Marker.UNKNOWN or value.value is None:
        why = f"Not applicable: {value.reason}" if value.marker is Marker.NOT_APPLICABLE else ""
        return why
    return "0" if value.marker is Marker.KNOWN_ZERO else f"{value.value.normalize():f}"
