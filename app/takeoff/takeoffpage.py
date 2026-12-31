"""The bid's Takeoff page (design 8.7, 8.7a, 11.2a; B39c).

    /bids/<bid_id>/takeoff/    GET

Laid out as 11.2a asks: title and label (READY FOR QUOTING or DRAFT, from the QA runner, 8.4
and 8.5), then what keeps the takeoff from READY FOR QUOTING, then the one main action, then
the content: the three paths that feed the same Takeoff Detail (8.7) and the Takeoff Detail
lines, each with how it was entered and its source reference (8.7a).

- Measure on screen (8.1): every sheet of the Sheet Register with its viewer and, when the
  scaled tools are locked, the reason (8.1 step 4).
- Enter by hand (8.7a): the line form (B39b) and the grid (B39c).
- Takeoff workbook (8.7): Download (B38b) and Upload (B39a), moved here from the QA Checks
  page now that the Takeoff page exists.

B135: the lines work like the other grids: every line opens its line page in the side panel
(any line can be changed there since B109b), its Item ID leads to the item's page, and the list
can be searched and shown for one package. Long lists of open points are folded.

T14c (8.9.4 Group by): ?group= puts the lines in groups by one column, each group headed by
the subtotals of all its lines, by unit, with total() (5.1). A measured line's source opens
its sheet with the line highlighted.

TODO(design): 11.2a "one main action per page", but 8.7 offers three equal paths; built: the
main action is Measure on screen (the first register sheet's viewer) when the bid has
register sheets, otherwise Enter lines by hand (the grid).
TODO(design): 8.7a "Manual lines ... cannot be highlighted on a sheet; the line shows its
source reference instead": a measured line's reference is its sheet and detail; lines saved
before B39b have no LineEntry and show "Not recorded".
"""

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, cast

from django.core.paginator import Paginator
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from app.core.templatetags.ui import number
from app.estimating.pages import _open_bid
from app.rules.tracked import Tracked
from app.takeoff import aids, columnvalues, customcolumns, qa, valuepages
from app.takeoff.manual import SOURCE
from app.takeoff.models import DetailLine, LineEntry, Sheet
from app.takeoff.register import lock_reason
from app.takeoff.takeoffexports import TotalRow, layer_of, sheet_of, totals_by

NOT_RECORDED = "Not recorded"
PAGE_LINES = 200  # BS-070: lines on one page of the list


@dataclass(frozen=True)
class ListedLine:
    line: DetailLine
    quantity: str
    entered: str
    source: str
    manual: bool
    known: bool  # the Raw Quantity has a value (else its marker is shown)


def source_reference(line: DetailLine, entry: LineEntry | None) -> str:
    """The sheet (and detail) a line cites, or its other bid document and short reason."""
    if line.sheet_ref or line.sheet_id:
        ref = f"Sheet {line.sheet_ref or line.sheet}"
        return f"{ref}, detail {line.detail}" if line.detail else ref
    if entry is not None and entry.source_document:
        return f"{entry.source_document} ({entry.source_reason})"
    return NOT_RECORDED


def _quantity(line: DetailLine) -> str:
    raw: Tracked = getattr(line, "raw_quantity")  # noqa: B009
    return f"{raw.marker.value}" if raw.value is None else f"{number(raw.value)} {line.unit}"


def _known(line: DetailLine) -> bool:
    return cast(Tracked, getattr(line, "raw_quantity")).value is not None  # noqa: B009


def matching(rows: list[ListedLine], query: str, package: str) -> list[ListedLine]:
    """The lines of one package, and those that hold every word looked for (B135)."""
    words = query.casefold().split()
    return [
        r
        for r in rows
        if (not package or r.line.package == package)
        and all(
            w
            in f"{r.line.item_id} {r.line.description} {r.line.system} {r.line.size} "
            f"{r.line.location} {r.source}".casefold()
            for w in words
        )
    ]


GROUPS: dict[str, Callable[[DetailLine], str]] = {
    "Package": lambda ln: ln.package,
    "Description": lambda ln: ln.description,
    "Location": lambda ln: ln.location,
    "Size": lambda ln: ln.size,
    "System": lambda ln: ln.system,
    "Layer": layer_of,
    "Tag": lambda ln: ln.measurement.tag if ln.measurement else "",
    "Sheet": sheet_of,
    "Confidence": lambda ln: ln.confidence,
    "Unit": lambda ln: ln.unit,
}


@dataclass(frozen=True)
class GroupHead:
    name: str
    lines: int
    subtotals: tuple[TotalRow, ...]  # one for each unit


def grouped(rows: list[ListedLine], by: str) -> tuple[list[ListedLine], dict[str, GroupHead]]:
    """The rows in group order, and each group's head by its first line's Item ID."""
    read = GROUPS[by]
    held: dict[str, list[ListedLine]] = {}
    for row in rows:
        held.setdefault(read(row.line), []).append(row)
    out, heads = [], {}
    for name in sorted(held, key=lambda n: (n == "", n.casefold(), n)):  # not given: last
        mine = held[name]
        out += mine
        heads[mine[0].line.item_id] = GroupHead(
            name or f"No {by.lower()} given",
            len(mine),
            tuple(totals_by((r.line for r in mine), lambda ln: "")),
        )
    return out, heads


def current(bid_id: uuid.UUID) -> QuerySet[DetailLine]:
    return DetailLine.objects.filter(bid_id=bid_id, superseded__isnull=True).order_by("item_id")


def listed(bid_id: uuid.UUID, lines: Iterable[DetailLine] | None = None) -> list[ListedLine]:
    """The rows for the lines given (BS-070: one page of them), else for every line."""
    lines = list(current(bid_id) if lines is None else lines)
    entries = (
        {e.line_id: e for e in LineEntry.objects.filter(line__in=[ln.pk for ln in lines])}
        if len(lines) <= PAGE_LINES
        else {e.line_id: e for e in LineEntry.objects.filter(line__bid_id=bid_id)}
    )
    rows = []
    for line in lines:
        entry = entries.get(line.pk)
        way = entry.way if entry else NOT_RECORDED
        rows.append(ListedLine(line, _quantity(line), way, source_reference(line, entry),
                               way == SOURCE, _known(line)))  # fmt: skip
    return rows


@require_GET
def takeoff_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    _user, bid = opened
    sheets = [(s, lock_reason(s)) for s in aids.register_sheets(bid.bid_id)]
    if sheets:
        first = reverse("takeoff_sheet_viewer", args=[bid.bid_id, sheets[0][0].pk])
        main = ("Measure on screen", first)
    else:
        main = ("Enter lines by hand", reverse("takeoff_grid", args=[bid.bid_id]))
    revised = set(  # B91a: sheets that replaced another have a change list
        Sheet.objects.filter(bid=bid, replaced_by__isnull=False).values_list(
            "replaced_by", flat=True
        )
    )
    query, package = request.GET.get("q", "").strip(), request.GET.get("package", "")
    held = current(bid.bid_id)
    packages = sorted(set(held.order_by().values_list("package", flat=True).distinct()))
    count = held.count()
    group = request.GET.get("group", "")
    group = group if group in GROUPS else ""
    heads: dict[str, GroupHead] = {}
    found: Any
    if group:  # every line is read: a subtotal is of the whole group, not of one page
        every = held.select_related("measurement", "sheet")
        found, heads = grouped(matching(listed(bid.bid_id, every), query, package), group)
    elif query:  # the words are looked for in the source reference too, so every line is read
        found = matching(listed(bid.bid_id), query, package)
    else:
        found = held.filter(package=package) if package else held
    lines = Paginator(found, PAGE_LINES).get_page(request.GET.get("page"))
    shown = lines.object_list if query or group else listed(bid.bid_id, lines.object_list)
    shown = list(shown)
    custom = columnvalues.rows_for(bid, [r.line for r in shown])
    context = {"bid": bid, "report": qa.run(bid), "sheets": sheets, "main": main,
               "columns": customcolumns.of_bid(bid), "lacks": valuepages.lacks(bid),
               "groups": list(GROUPS), "group": group, "width": 9 + len(customcolumns.of_bid(bid)),
               "lines": [(r, custom[r.line.pk], heads.get(r.line.item_id)) for r in shown],
               "all_lines": count, "page": lines,
               "query": query, "package": package,
               "packages": packages, "revised": revised}  # fmt: skip
    return render(request, "takeoff/takeoff.html", context)
