"""Frozen contracts for app.takeoff (design Section 8).

Written by B34 (sheet register, PDF analyzer, scale check; design 8.1 steps 3 and 4).
Typed Protocols, enums, dataclasses and signatures only, no logic. Later blocks import
them and never change them (CLAUDE.md 4).

Geometry is in PDF points (8.1 step 6: "Geometry is stored in PDF points"), 72 to the inch.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from app.rules.tracked import Tracked

POINTS_PER_INCH = Decimal(72)


class SheetKind(StrEnum):
    """8.1 step 3: "vector or raster (text layer and vector paths)"."""

    VECTOR = "Vector"
    RASTER = "Raster"


class ScaleResult(StrEnum):
    """8.1 step 4: "The program records pass or fail against the bid's tolerance"."""

    PASS = "Pass"  # noqa: S105 (a result, not a password)
    FAIL = "Fail"


class ScaledTool(StrEnum):
    """8.1 step 4: the tools a failed or not-to-scale sheet locks. Count is never locked."""

    LENGTH = "Length"
    AREA = "Area"
    VOLUME = "Volume"


@dataclass(frozen=True)
class PageText:
    """What the PDF reader gives for one page (page numbers count from 1)."""

    page: int
    text: str
    text_layer: bool
    vector_paths: bool
    width_pt: Decimal
    height_pt: Decimal


@dataclass(frozen=True)
class PageAnalysis:
    """The analyzer's register facts for one page (8.1 step 3).

    not_to_scale_line is the text line that set not_to_scale ("" when not set).
    Sheet number, title, discipline, revision and date come from TKO-01 or the user.
    """

    page: int
    kind: SheetKind
    scales_found: tuple[str, ...]
    not_to_scale: bool
    not_to_scale_line: str
    label: str


@dataclass(frozen=True)
class Point:
    """One end of a written dimension, in PDF points."""

    x: Decimal
    y: Decimal


@dataclass(frozen=True)
class ScaleCheckInput:
    """8.1 step 4: the two picked ends, the stated scale and the written value.

    metric: the bid's units are Metric (8.2), so the written value is in m or mm.
    tolerance: a fraction of the written value (TODO(design), see BLOCKNOTES B34).
    """

    first: Point
    second: Point
    stated_scale: str
    written_value: str
    metric: bool
    tolerance: Tracked


@dataclass(frozen=True)
class ScaleCheckOutcome:
    """The measured and written lengths (feet, or metres on a metric bid) and the result."""

    measured: Tracked
    written: Tracked
    difference: Tracked
    result: ScaleResult


class PdfReader(Protocol):
    """Reads the pages of a stored PDF file."""

    def pages(self, path: Path) -> Iterator[PageText]: ...


class PdfAnalyzer(Protocol):
    """Turns one stored drawing file into register facts, one per page."""

    def analyze(self, path: Path, file_name: str) -> list[PageAnalysis]: ...


class ScaleChecker(Protocol):
    """Works out a scale check; raises ValueError for an unreadable scale or value."""

    def check(self, entry: ScaleCheckInput) -> ScaleCheckOutcome: ...


class ScaleLock(Protocol):
    """Whether the scaled tools are open on a sheet (8.1 step 4, 8.7a). sheet_id is the
    register row's primary key."""

    def scaled_tools_allowed(self, sheet_id: int) -> bool: ...
