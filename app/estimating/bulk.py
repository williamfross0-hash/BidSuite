"""Fewer saves (block B161; bsbugs BS-086): several rows, all release checks or every ready step
in one go. Each row, check and step passes exactly the rules it passes when saved alone.

- paste_rows(): rows copied from a spreadsheet (tab-separated, a heading row first) added to a
  grid. All of them are saved or none is; every problem is listed with its row.
- record_checks(): the T12 results chosen on one page. Every result is picked by the person; a
  result left blank is not touched. Those that pass their rule are saved, the others listed.
- start_ready(): every step whose start conditions hold now.

TODO(design): 11.6 grids and 7.9 describe one row at a time, and 7.9 names the estimate
workbook round trip as the only Excel import. Pasted text is typed input, not a file import.
"""

import csv
import io
from collections.abc import Mapping
from typing import Any

from django.db import transaction

from app.core.access import person_id
from app.core.models import BidFile, User
from app.estimating import release, steps
from app.estimating.grids import Column, Grid, GridInputError, options, save_row
from app.estimating.models import Bid, ReleaseCheck

MOST = 200  # rows in one paste
BY_WORDS = ("person", "file", "unit")  # a pasted cell names these; the form sends their number


def columns(grid: Grid) -> list[Column]:
    """The columns a pasted table may have: those a person types on the row form."""
    return [c for c in grid.columns if c.kind != "formula"]


def _heading(grid: Grid, text: str) -> Column | None:
    wanted = " ".join(text.split()).casefold()
    return next(
        (c for c in columns(grid) if wanted in (c.header.casefold(), c.name.casefold())), None
    )


def _table(grid: Grid, text: str) -> tuple[list[Column], list[tuple[int, dict[str, str]]]]:
    rows = [r for r in csv.reader(io.StringIO(text.strip("\r\n")), delimiter="\t")]
    if len(rows) < 2:
        raise GridInputError({"": "paste the heading row and at least one row under it"})
    heads = [_heading(grid, h) for h in rows[0]]
    unknown = [h or "(blank)" for h, c in zip(rows[0], heads, strict=True) if c is None]
    if unknown:
        raise GridInputError({"": f"no column named {', '.join(unknown)} on this grid"})
    found = [c for c in heads if c is not None]
    if len({c.name for c in found}) != len(found):
        raise GridInputError({"": "a heading is there twice"})
    out = []
    for n, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) > len(found) and any(c.strip() for c in row[len(found) :]):
            raise GridInputError({"": f"row {n} has more cells than there are headings"})
        cells = row + [""] * (len(found) - len(row))
        out.append((n, {c.name: v.strip() for c, v in zip(found, cells, strict=False)}))
    if len(out) > MOST:
        raise GridInputError({"": f"paste at most {MOST} rows at a time"})
    return found, out


def _number_of(words: list[tuple[str, str]], text: str) -> str:
    """The form value for what a cell names: the exact words, or the one file of that name."""
    exact = [v for v, w in words if text in (v, w)]
    named = exact or [v for v, w in words if w.rsplit(" (revision ", 1)[0] == text]
    return named[-1] if named else text


def paste_rows(grid: Grid, bid: Bid, user: User, text: str) -> int:
    """Add the pasted rows; returns how many. Raises GridInputError listing every problem."""
    found, rows = _table(grid, text)
    words = {c.name: options(grid, bid, c) for c in found if c.kind in BY_WORDS}
    problems: list[str] = []
    with transaction.atomic():
        for n, given in rows:
            data = {**grid.initial(bid), **given}
            for name, choices in words.items():
                data[name] = _number_of(choices, data[name]) if data[name] else ""
            try:
                with transaction.atomic():
                    save_row(grid, bid, user, data)
            except GridInputError as exc:
                for name, why in exc.errors.items():
                    column = grid.column(name)
                    problems.append(f"row {n}, {column.header if column else 'the row'}: {why}")
        if problems:
            transaction.set_rollback(True)
    if problems:
        raise GridInputError({str(i): p for i, p in enumerate(problems)})
    return len(rows)


def open_checks(bid: Bid) -> list[ReleaseCheck]:
    return list(release.rows(bid))


def record_checks(bid: Bid, user: User, data: Mapping[str, str]) -> tuple[int, dict[str, str]]:
    """Record every result picked on the page: (saved, {check: why not})."""
    files = {str(f.file_id): f for f in BidFile.objects.filter(bid_ref=str(bid.bid_id))}
    shared = files.get(data.get("evidence", ""))
    saved, refused = 0, {}
    for row in open_checks(bid):
        key = row.check_id
        result = data.get(f"result_{key}", "")
        if not result:
            continue
        evidence = files.get(data.get(f"evidence_{key}", "")) or shared
        try:
            release.record_check(
                bid, key, result=result, by=user, evidence=evidence,
                na_reason=data.get(f"reason_{key}", ""),
            )  # fmt: skip
            saved += 1
        except GridInputError as exc:
            refused[key] = "; ".join(exc.errors.values())
    return saved, refused


def start_ready(bid: Bid, user: User) -> list[int]:
    """Start every step that can start now; returns their numbers."""
    started: list[int] = []
    me: Any = person_id(user)
    for number, why in steps.start_offers(bid, me).items():
        if why:
            continue
        steps.start_step(bid.bid_id, number, by=me)
        started.append(number)
    return started
