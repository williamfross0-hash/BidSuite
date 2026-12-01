"""Row helpers shared by the Bid Raw Data sheets (design 7.9a, 5.1; blocks B26c1, B26c2).

Moved out of rawdata.py by B26c2 so the sheet modules (rawdatarecords, rawdataforms) can
use them without importing rawdata. Every value keeps its marker: a blank value is the
word "Unknown" with a reason, never blank and never 0 (5.1, 7.9a).
"""

from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from app.estimating.typedsnapshots import say
from app.exports.contracts import Sheet
from app.rules.tracked import STORE, Tracked

UNKNOWN = "Unknown"
MARKERS = ("Unknown", "Not verified", "Not applicable", "Known zero")
FIELDS = ("Item", "Value", "Marker", "Reason", "Source", "As of")
NOT_HELD = "BidSuite holds no record of this yet"
LEFT_BLANK = "Always left blank: signature, certification and bond-execution fields (7.10)"
PERCENT_PLACES = Decimal("0.000001")  # a fraction shown as a percent to 4 places

Line = tuple[str, ...]


def marker_of(value: str) -> str:
    return next((m for m in MARKERS if value.startswith(m)), "")


def field(item: str, value: str, reason: str = "", source: str = "", as_of: str = "") -> Line:
    """One Item/Value row; a blank value is Unknown, never blank or zero (5.1)."""
    value = value or UNKNOWN
    if value == UNKNOWN and not reason:
        reason = NOT_HELD
    return (item, value, marker_of(value), reason, source, as_of)


def not_applicable(item: str, reason: str, source: str = "") -> Line:
    """A 7.9a item that does not apply to the bid yet, with its reason."""
    return (item, "Not applicable", "Not applicable", reason, source, "")


def left_blank(item: str, source: str = "") -> Line:
    """A signature, certification or bond-execution field: the Value cell stays empty
    (CLAUDE.md 5, 7.9a "always shown as left blank"); the reason says why."""
    return (item, "", "", LEFT_BLANK, source, "")


def show(t: Tracked, percent: bool = False) -> str:
    """A Tracked value in words, rounded for display, with its marker."""
    shown = t.rounded(PERCENT_PLACES if percent else STORE) if t.value is not None else t
    return say(shown, percent)


def tracked(item: str, t: Tracked, source: str = "BidSuite", percent: bool = False) -> Line:
    return field(
        item,
        show(t, percent),
        t.reason or "",
        t.source_ref or source,
        t.as_of.isoformat() if t.as_of else "",
    )


def yes(flag: bool | None) -> str:
    return UNKNOWN if flag is None else ("Yes" if flag else "No")


def iso_day(d: date | None) -> str:
    return d.isoformat() if d else ""


def text_sheet(key: str, name: str, headers: tuple[str, ...], rows: Iterable[Line]) -> Sheet:
    return Sheet(key=key, name=name, headers=headers, rows=tuple(rows))
