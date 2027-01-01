"""Sheet register and scale lock (design 8.1 steps 3 and 4; B34).

register_file() runs the analyzer on a stored drawing file (already through the 4C upload:
data gate, per-file attestation and malware scan, B13a) and adds one Sheet per page.
record_scale_check() records a scale verification. The Length, Area and Volume tools are
open on a sheet only when its newest scale check passed and it is not marked not to scale
(8.1 step 4: "A failed or not-to-scale sheet locks the Length, Area and Volume tools; only
written dimensions are allowed there"; 8.7a "Scaled only on a sheet whose scale check
passed"). A sheet with no check yet is locked too.

TODO(design): 8.1 gives no way to clear a not-to-scale mark set by a note; none is built.
TODO(design): 8.1 step 3 "AI task TKO-01 reads title blocks to propose register rows": the
TKO-01 task and the register page are later blocks; sheet number, title, discipline and
revision stay blank and the date Unknown until then.
"""

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from pathlib import Path

from django.db import transaction
from pypdfium2 import PdfiumError  # type: ignore[import-untyped]

from app.core.files import files_root
from app.core.models import BidFile, User
from app.estimating.models import Bid
from app.rules.tracked import TrackedDate
from app.takeoff.analyzer import Analyzer
from app.takeoff.contracts import (
    PdfAnalyzer,
    ScaleChecker,
    ScaleCheckInput,
    ScaledTool,
    ScaleResult,
)
from app.takeoff.models import ScaleCheck, Sheet
from app.takeoff.scale import Checker


class RegisterRefused(Exception):
    """A drawing file cannot be registered."""


class ScaledToolLocked(Exception):
    """A Length, Area or Volume tool on a locked sheet."""


_READ: ContextVar[dict[int, Path] | None] = ContextVar("takeoff_files_read", default=None)


@contextmanager
def files_read_once() -> Iterator[None]:
    """T16e: inside, each stored file is checked against its register hash once, not once a
    sheet (a set is many sheets of one large file)."""
    token = _READ.set({})
    try:
        yield
    finally:
        _READ.reset(token)


def _stored_path(row: BidFile) -> Path:
    read = _READ.get()
    if read is None:
        return _checked_path(row)
    if row.pk not in read:
        read[row.pk] = _checked_path(row)
    return read[row.pk]


def _checked_path(row: BidFile) -> Path:
    root = files_root().resolve()
    path = (root / row.path).resolve()
    if root not in path.parents or not path.is_file():
        raise RegisterRefused(f"{row.name}: the stored file is missing")
    if hashlib.sha256(path.read_bytes()).hexdigest() != row.sha256:
        raise RegisterRefused(f"{row.name}: the stored file differs from the register")
    return path


@transaction.atomic
def register_file(
    bid: Bid, bid_file: BidFile, by: User, analyzer: PdfAnalyzer | None = None
) -> list[Sheet]:
    """Add one register row per page of a current PDF on this bid."""
    if bid_file.bid_ref != str(bid.bid_id):
        raise RegisterRefused(f"{bid_file.name} is not a file of bid {bid.bid_no}")
    if bid_file.superseded:
        raise RegisterRefused(f"{bid_file.name} revision {bid_file.revision} is superseded")
    if not bid_file.name.lower().endswith(".pdf"):
        raise RegisterRefused(f"{bid_file.name} is not a PDF")
    if Sheet.objects.filter(bid_file=bid_file).exists():
        raise RegisterRefused(f"{bid_file.name} revision {bid_file.revision} is registered")
    try:
        pages = (analyzer or Analyzer()).analyze(_stored_path(bid_file), bid_file.name)
    except PdfiumError as exc:  # BS-065: a damaged or locked PDF
        raise RegisterRefused(f"{bid_file.name} cannot be read as a PDF") from exc
    sheets = []
    for page in pages:
        sheet = Sheet(
            bid=bid,
            bid_file=bid_file,
            page=page.page,
            label=page.label,
            kind=page.kind.value,
            scales_found=list(page.scales_found),
            not_to_scale=page.not_to_scale,
            not_to_scale_line=page.not_to_scale_line,
            created_by=by,
        )
        unknown = TrackedDate.unknown("not read yet (TKO-01 or the user)")
        setattr(sheet, "sheet_date", unknown)  # noqa: B010
        sheet.save()
        sheets.append(sheet)
    return sheets


def record_scale_check(
    sheet: Sheet,
    entry: ScaleCheckInput,
    by: User,
    checker: ScaleChecker | None = None,
    view: str = "",
    region: tuple[Decimal, Decimal, Decimal, Decimal] | None = None,
) -> ScaleCheck:
    """Work out and record a scale check (8.1 step 4). ValueError when it cannot be read.
    region is a named detail's rectangle (8.9.1); a new check of a detail that sends none
    keeps the rectangle the detail has."""
    view = view.strip()[:60]
    if region is not None and not view:
        raise ValueError("a rectangle belongs to a detail: enter the detail's name")
    if region is None and view and (before := latest_check(sheet, view)) is not None:
        region = before.region
    x0, y0, x1, y1 = region or (None, None, None, None)
    outcome = (checker or Checker()).check(entry)
    row = ScaleCheck(
        sheet=sheet,
        first_x=entry.first.x,
        first_y=entry.first.y,
        second_x=entry.second.x,
        second_y=entry.second.y,
        stated_scale=entry.stated_scale,
        written_text=entry.written_value,
        metric=entry.metric,
        result=outcome.result.value,
        created_by=by,
        view=view,
        region_x0=x0,
        region_y0=y0,
        region_x1=x1,
        region_y1=y1,
    )
    setattr(row, "tolerance", entry.tolerance)  # noqa: B010
    setattr(row, "measured_length", outcome.measured)  # noqa: B010
    setattr(row, "written_length", outcome.written)  # noqa: B010
    setattr(row, "difference", outcome.difference)  # noqa: B010
    row.save()
    return row


def latest_check(sheet: Sheet, view: str = "") -> ScaleCheck | None:
    """The newest scale check of the sheet (view ""), which decides the 8.1 step 4 lock, or
    of one named detail view on it (B167)."""
    return sheet.scale_checks.filter(view=view).order_by("-created_at", "-pk").first()


def detail_checks(sheet: Sheet) -> list[ScaleCheck]:
    """B167: the newest check of each detail view on the sheet, by name."""
    newest: dict[str, ScaleCheck] = {}
    for row in sheet.scale_checks.exclude(view="").order_by("created_at", "pk"):
        newest[row.view] = row
    return [newest[name] for name in sorted(newest)]


def lock_reason(sheet: Sheet) -> str:
    """Why the scaled tools are locked on this sheet; "" when they are open."""
    if sheet.not_to_scale:
        return f"not to scale: {sheet.not_to_scale_line}"
    check = latest_check(sheet)
    if check is None:
        return "no scale check yet"
    if check.result != ScaleResult.PASS:
        return "the scale check failed"
    return ""


class Lock:
    """ScaleLock."""

    def scaled_tools_allowed(self, sheet_id: int) -> bool:
        return lock_reason(Sheet.objects.get(pk=sheet_id)) == ""


def require_scaled_tool(sheet: Sheet, tool: ScaledTool) -> None:
    """Refuse a Length, Area or Volume measurement on a locked sheet."""
    if reason := lock_reason(sheet):
        raise ScaledToolLocked(f"{tool.value} is locked on {sheet}: {reason}")
