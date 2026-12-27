"""How a grid cell is shown on the page (block B133; design 11.2a, 5.1; bsbugs BS-UI-1 phases
UI-4 and UI-5, BS-004).

- Numbers get thousands separators; money also gets at least two decimals. No digit is ever
  dropped or rounded: 0.0375 stays 0.0375 (5.1 stores four places). The export, the edit form
  and the value typed in a cell keep the plain number (grids.cell, grids.raw).
- An Item ID is a link to the item's page (itempage.py).
- totals(): the total of each column that adds up, over every row the filter selects, with
  total() (5.1): a known subtotal and the count of Unknown values, never zero for Unknown.
- SETS: a few columns for one task ("Prices"), so a wide grid need not be scrolled. They are
  the grid's own ?cols= and every column stays one click away.

TODO(design): 11.2a gives person and shared views but no ready-made ones: SETS is the owner's
request (BS-UI-1). Prices per unit, quotes to be compared and bid lines with options do not add
up, so only ADDS columns are totalled.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.urls import reverse
from django.utils.http import urlencode

from app.estimating.grids import NUMBER_KINDS, Column, Grid, cell, item_ids_text, rows
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

MONEY = frozenset(
    "base_rate fringe labor_cost mat_unit_cost mat_cost equip_rate equip_cost sub_cost odc "
    "direct_cost original_amount freight tax bond leveled_amount base_amount amount low likely "
    "high carried impact_price cost_impact unit_price extended cost_rollup alloc_indirects "
    "alloc_markup selling_price evaluated_amount difference".split()
)
ADDS: dict[str, tuple[str, ...]] = {
    "estimate": ("labor_hours", "labor_cost", "mat_cost", "equip_hours", "equip_cost", "sub_cost",
                 "odc", "direct_cost"),
    "markups": ("amount",),
    "allowances": ("amount",),
}  # fmt: skip
SETS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "estimate": (
        ("Prices", ("description", "qty", "unit", "labor_cost", "mat_cost", "equip_cost",
                    "sub_cost", "odc", "direct_cost")),
        ("Labor", ("description", "qty", "unit", "prod_rate", "labor_hours", "base_rate",
                   "fringe", "burden_pct", "labor_cost")),
    ),
    "quotes": (
        ("Compare prices", ("bidder", "item_id", "original_amount", "freight", "tax", "bond",
                            "leveled_amount", "selected")),
    ),
    "compliance": (
        ("Reading the solicitation", ("section_page_clause", "obligation",
                                      "responsible_person", "due_date", "status")),
    ),
}  # fmt: skip


@dataclass(frozen=True)
class Shown:
    """A cell on the page: its text, the items it links to and whether it is a number."""

    text: str
    links: tuple[tuple[str, str], ...] = ()
    number: bool = False


def number_text(value: Decimal, money: bool = False) -> str:
    """1234.5 as 1,234.5, or as money 1,234.50. Every stored digit is kept."""
    text = f"{value.normalize():,f}"
    if money:
        whole, _, places = text.partition(".")
        text = f"{whole}.{places.ljust(2, '0')}"
    return text


def tracked_shown(t: Tracked, money: bool = False) -> str:
    """The marker in words when there is no value; else the number with its marker (5.1)."""
    if t.value is None:
        return str(t.marker.value)
    text = number_text(t.value, money)
    marked = t.marker in (Marker.NOT_VERIFIED, Marker.KNOWN_ZERO)
    return f"{text} ({t.marker.value})" if marked else text


def item_url(bid: Bid, item_id: str) -> str:
    return reverse("bid_item", args=[bid.bid_id, item_id])


def shown(bid: Bid, row: Any, col: Column) -> Shown:
    text = cell(row, col)
    if col.kind == "items" and col.read is None:
        ids = [i for i in item_ids_text(row).split("; ") if i]
        return Shown(text, tuple((i, item_url(bid, i)) for i in ids))
    if col.name == "item_id" and text:
        return Shown(text, ((text, item_url(bid, text)),))
    if col.read is None and col.kind in ("money", "tracked", "formula", "days"):
        value = getattr(row, col.name, None)
        if isinstance(value, Tracked):
            money = col.name in MONEY
            return Shown(tracked_shown(value, money), number=value.value is not None)
    return Shown(text, number=col.kind in NUMBER_KINDS and text[:1].isdigit())


@dataclass(frozen=True)
class ColumnTotal:
    text: str
    unknown: int  # values not known: the text is then a known subtotal


def totals(
    grid: Grid, bid: Bid, params: Mapping[str, str], cols: list[Column]
) -> list[ColumnTotal | None]:
    """One entry per shown column, or [] when no shown column adds up."""
    adds = [c for c in cols if c.name in ADDS.get(grid.key, ())]
    if not adds:
        return []
    found = list(rows(grid, bid, params))
    if not found:
        return []
    done = {}
    for col in adds:
        t = total(getattr(row, col.name) for row in found)
        text = number_text(t.known_subtotal, col.name in MONEY)
        done[col.name] = ColumnTotal(text, t.unknown_count)
    return [done.get(c.name) for c in cols]


def column_sets(grid: Grid, state: Mapping[str, str]) -> list[tuple[str, str, bool]]:
    """(name, query, chosen) of the grid's ready-made column sets; filters and sort stay."""
    found = []
    for name, wanted in SETS.get(grid.key, ()):
        cols = ",".join(n for n in wanted if grid.column(n) is not None)
        kept = {k: v for k, v in state.items() if k != "cols"}
        found.append((name, urlencode(kept | {"cols": cols}), state.get("cols") == cols))
    return found
