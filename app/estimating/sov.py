"""Schedule of values (block B49c; design 7.12 "Schedule of values: generated from T10 for
pay applications (AIA G702/G703 data or the owner's form)", 7.4c T10, 5.1).

The schedule is read from the T10 bid-form lines of the version the award names (the award
setup's version, B49a): one line per bid line, in bid-line order, with its scheduled value =
the line's extended price rounded half-up to the cent (5.1). Every total is the program's
total(): an Unknown line keeps the contract sum Unknown (the known subtotal and the Unknown
count are shown), and Not verified stays Not verified. Nothing is estimated or filled in.

TODO(design): 7.12 names "AIA G702/G703 data or the owner's form" but no columns. Built: the
columns T10 holds (bid line, bid item, description, quantity, unit, unit price, scheduled
value, line type); the pay-application columns (work completed, stored materials,
retainage, balance) are filled per application, not at award. Recommended: list the
G703 / owner's-form columns in 7.12 and map them with the 7.10 form mapper.
TODO(design): 7.12 does not say which T10 line types make the contract sum. Built: Base lines
make the "Contract sum (Base lines)"; Option and Alternate lines are listed with their own
total, since the options exercised at award are recorded as award differences (7.12), not
on T10. Recommended: confirm in 7.12, or add an "exercised at award" flag on T10 lines.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from app.core.models import User
from app.estimating import award
from app.estimating.grids import tracked_text
from app.estimating.models import Bid, BidformLine, BidVersion
from app.estimating.reconcile import tracked
from app.estimating.reports import (
    BidReport,
    ReportRefused,
    ReportTable,
    money_text,
    register_bid,
    total_text,
)
from app.rules.tracked import Total, Tracked, total

KEY = "SOV"
HEADERS = (
    "Bid line",
    "Bid item",
    "Description of work",
    "Quantity",
    "Unit",
    "Unit price",
    "Scheduled value",
    "Line type",
)
NO_COLUMNS_NOTE = (
    "Scheduled values from T10 of the awarded version. Pay-application columns (work "
    "completed, stored materials, retainage, balance) are filled per application; the "
    "G702/G703 or owner's-form layout is not set by the design."
)


@dataclass(frozen=True)
class SovLine:
    bid_line: str
    bid_item: str
    description: str
    quantity: Tracked
    unit: str
    unit_price: Tracked
    value: Tracked  # extended price, cents half-up (5.1)
    line_type: str


@dataclass(frozen=True)
class Schedule:
    version: BidVersion
    lines: tuple[SovLine, ...]
    contract_sum: Total  # Base lines
    other: Total  # Option and Alternate lines


def awarded_version(bid: Bid) -> BidVersion:
    """The version the award names (the award setup's), or ReportRefused."""
    setup = award.setup_of(bid)
    if setup is None:
        raise ReportRefused("The bid has no award setup: record the award first (7.12).")
    return setup.version


def schedule(bid: Bid) -> Schedule:
    """The 7.12 schedule of values from the awarded version's T10 lines."""
    version = awarded_version(bid)
    rows = BidformLine.objects.filter(bid=bid, version=version).order_by("bid_line")
    lines = tuple(
        SovLine(
            r.bid_line,
            r.bid_item,
            r.description,
            tracked(r, "owner_qty"),
            r.unit,
            tracked(r, "unit_price"),
            tracked(r, "extended").to_cents(),
            r.line_type,
        )
        for r in rows
    )
    base = total(ln.value for ln in lines if ln.line_type == "Base")
    other = total(ln.value for ln in lines if ln.line_type != "Base")
    return Schedule(version, lines, base, other)


def rows(s: Schedule) -> list[tuple[str, ...]]:
    """The schedule as text cells in HEADERS order (markers kept, 5.1)."""
    return [
        (
            ln.bid_line,
            ln.bid_item,
            ln.description,
            tracked_text(ln.quantity),
            ln.unit or "Unknown",
            money_text(ln.unit_price),
            money_text(ln.value),
            ln.line_type,
        )
        for ln in s.lines
    ]


def build(user: User, bid: Bid, filters: Mapping[str, str]) -> ReportTable:
    """The schedule of values as a bid report (Excel and PDF, logged, bid banner)."""
    s = schedule(bid)
    return ReportTable(
        KEY,
        "Schedule of values",
        f"{bid.bid_no} awarded version {s.version.seq}",
        HEADERS,
        tuple(rows(s)),
        (
            ("Contract sum (Base lines)", total_text(s.contract_sum)),
            ("Option and Alternate lines", total_text(s.other)),
        ),
        notes=(NO_COLUMNS_NOTE,),
    )


register_bid(BidReport(KEY, "Schedule of values (7.12)", build, ()))
