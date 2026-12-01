"""Frozen contracts for app.exports (design 7.9, 7.9a, 7.9b, 8.5, 9.5).

Written by block B26a (the estimate workbook export and import, 7.9, 7.4b, 7.4c): the
module's first block. Typed dataclasses and signatures only, no logic. Later blocks
(B26b live formulas, B26c Bid Raw Data, the takeoff and purchasing workbooks) import them
and never change them (CLAUDE.md 4).

Every cell crosses this boundary as text, exactly as the grid shows or takes it, so a
marker (Unknown, Not verified, Not applicable: <reason>, Known zero: <reason>) is never
turned into a number or a zero (5.1). Rows are matched by header name and ID, never by
row number (6.2).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class WorkbookMeta:
    """What the hidden _bidsuite sheet records about a workbook (6.2, 7.9)."""

    kind: str  # for example "estimate-workbook"
    bid_ref: str  # str(bid_id)
    bid_no: str
    version: int | None  # the bid version seq the rows belong to; None = no version yet
    exported_at: datetime  # time-zone aware
    exported_by: str  # username


@dataclass(frozen=True)
class Sheet:
    """One sheet to write: a header row, then text rows in header order."""

    key: str  # what the sheet holds (a grid key); kept in the _bidsuite sheet
    name: str  # the tab name, at most 31 characters, unique in the workbook
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    choices: Mapping[int, tuple[str, ...]] = field(default_factory=dict)  # column → list
    read_only: frozenset[int] = frozenset()  # columns worked out by BidSuite (shaded)


@dataclass(frozen=True)
class ReadSheet:
    """One sheet as read back: the header row and every non-blank row, all text."""

    key: str
    name: str
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class ReadBook:
    """A workbook as read back: the _bidsuite values and the keyed sheets."""

    meta: Mapping[str, str]
    sheets: tuple[ReadSheet, ...]


class WorkbookUnreadable(Exception):
    """The file is not a BidSuite workbook, is damaged, or is over the size limits."""


class WriteWorkbook(Protocol):
    """Signature of write_workbook(): the .xlsx bytes for these sheets."""

    def __call__(self, meta: WorkbookMeta, sheets: tuple[Sheet, ...], /) -> bytes: ...


class ReadWorkbook(Protocol):
    """Signature of read_workbook(): raises WorkbookUnreadable."""

    def __call__(self, data: bytes, /) -> ReadBook: ...
