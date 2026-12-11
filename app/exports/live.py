"""Live parts of an exported workbook (design 7.4b, 7.9, 7.9a; block B26b).

Not a contract (app/exports/contracts.py is frozen): what write_live_workbook() adds to the
contract's text Sheets. A live formula is only ever a BidSuite-made template with cell
references filled in; text a person typed is never written as a formula.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from app.exports.contracts import Sheet


@dataclass(frozen=True)
class LiveCell:
    """One cell written as a live formula or a number instead of the Sheet's text."""

    formula: str = ""  # "=…", made by BidSuite from its own template
    number: Decimal | None = None
    note: str = ""  # a cell note, for example "Not verified" (11.6: never colour alone)


@dataclass(frozen=True)
class LiveSheet:
    """The live parts of one Sheet (rows and columns counted from 0 as in Sheet.rows)."""

    cells: Mapping[tuple[int, int], LiveCell] = field(default_factory=dict)
    blank_formulas: Mapping[int, str] = field(default_factory=dict)  # column → "…{r}…"
    blank_rows: int = 0  # empty rows below the data pre-filled with blank_formulas
    lists: Mapping[int, str] = field(default_factory=dict)  # column → Lists column name
    locked: frozenset[int] = frozenset()  # columns kept locked below the header (B38a)
    read_only: bool = False  # every cell locked when the book is protected (B38a)
    first_input: int = 0  # Sheet.rows before this index stay locked when protected (B64c)
    top: tuple[tuple[str, ...], ...] = ()  # text rows above the header row (B45c1)
    top_lists: Mapping[tuple[int, int], tuple[str, ...]] = field(default_factory=dict)
    # ^ a dropdown on one top cell (row, column), left unlocked (Vendors!B2; B45c1)


@dataclass(frozen=True)
class LiveBook:
    """Live parts of a whole workbook."""

    lists: tuple[tuple[str, tuple[str, ...]], ...] = ()  # Lists sheet columns, in order
    sheets: Mapping[str, LiveSheet] = field(default_factory=dict)  # by Sheet.key
    extra: tuple[tuple[Sheet, LiveSheet], ...] = ()  # read-only sheets, never imported
    front: tuple[Sheet, ...] = ()  # read-only text sheets before the keyed sheets (B26c1)
    banner: str = ""  # marking banner for every sheet's header and footer (4C, 7.9a; B26c1)
    protect: bool = False  # protect every sheet; only input cells stay unlocked (8.7; B38a)
    filters: bool = False  # a filter on every keyed sheet's header row (8.5; B38a)
    meta: tuple[tuple[str, str], ...] = ()  # more _bidsuite rows, after the sheet keys (B38a)
    hidden: tuple[Sheet, ...] = ()  # hidden read-only sheets after the extras, never imported
    hide_lists: bool = False  # the Lists sheet hidden (9.2a: exactly eight visible; B45c1)
