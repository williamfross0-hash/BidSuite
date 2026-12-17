"""The manual takeoff grid page (design 8.7a "Grid", 11.2a; B39c).

    /bids/<bid_id>/takeoff/grid/    GET, POST

Rows of inputs in the grid columns (grid.HEADERS); Measurement Method, Unit, Confidence,
Package and Sheet offer the bid's dropdown lists (an HTML datalist, so a pasted value that
is not on a list stays visible and is marked by the row check). POST action "paste" fills
rows from tab-separated text and saves nothing; action "save" (the page's one main action)
checks every filled row, saves the correct ones and keeps the others with their bad cells
marked (status 400 while any row is kept). Only the bid team opens the page.

Split view (11.2a; B83d2b2): ?doc=<file ID> shows one of the bid's current files beside the
grid (app.core.splitview). B83e: the picker sits inside the grid form, so choosing a document
is POST action "show", which draws the typed rows again and saves nothing (no row is lost).
A POST takes the document from its own doc field (sent with every action); a POST without
one keeps ?doc= from its URL.
"""

import uuid
from collections.abc import Mapping

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.core import splitview
from app.core.fixes import takeoff_fix
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.takeoff import aids, grid
from app.takeoff.models import CONFIDENCE, METHODS, UNITS
from app.takeoff.pages import packages

MIN_ROWS, SPARE_ROWS, MAX_ROWS = 10, 5, 500
LISTS = {
    "Measurement Method": "methods", "Unit": "units", "Confidence": "confidences",
    "Package": "packages", "Sheet": "sheets",
}  # fmt: skip


def posted_rows(post: Mapping[str, str]) -> list[grid.GridRow]:
    """The grid rows in a POST (fields r<n>-c<i>, n counted from 1, up to MAX_ROWS)."""
    text = post.get("rows", "")
    count = min(int(text), MAX_ROWS) if text.isdigit() else 0
    cells = [[post.get(f"r{n}-c{i}", "") for i in range(len(grid.HEADERS))]
             for n in range(1, count + 1)]  # fmt: skip
    return [grid.row_of(n, c) for n, c in enumerate(cells, start=1) if any(x.strip() for x in c)]


def _padded(rows: list[grid.GridRow]) -> list[grid.GridRow]:
    shown = [grid.row_of(n, r.cells) for n, r in enumerate(rows, start=1)]
    for kept, row in zip(rows, shown, strict=True):
        row.marks = kept.marks
    total = max(MIN_ROWS, len(shown) + SPARE_ROWS)
    return shown + [grid.row_of(n, []) for n in range(len(shown) + 1, total + 1)]


def fixes(header: str, marks: list[str]) -> str:
    """A bad cell's marks, each said as its fix (11.2a "Errors that say the fix"; B83d2b1)."""
    return " ".join(takeoff_fix(header, m) for m in marks)


def _context(bid: Bid, rows: list[grid.GridRow], **extra: object) -> dict[str, object]:
    sheets = [s.sheet_number or s.label for s in aids.register_sheets(bid.bid_id)]
    lists = {
        "methods": METHODS, "units": UNITS, "confidences": CONFIDENCE,
        "packages": [p for p, _ in packages(bid)], "sheets": [s for s in sheets if s],
    }  # fmt: skip
    shown = _padded(rows)
    table = [(row, [(i + 1, h, c, row.marks.get(i + 1, []), LISTS.get(h, ""),
                     fixes(h, row.marks.get(i + 1, [])))
                    for i, (h, c) in enumerate(zip(grid.HEADERS, row.cells, strict=True))])
             for row in shown]  # fmt: skip
    return {"bid": bid, "headers": grid.HEADERS, "table": table, "rows": len(shown),
            "lists": lists, "saved": [], "kept": 0} | extra  # fmt: skip


@require_http_methods(["GET", "POST"])
def grid_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    doc = request.GET.get("doc", "")
    if request.method == "POST":
        doc = request.POST.get("doc", doc)
    split = splitview.split_view(str(bid.bid_id), doc, posted=True)
    if request.method == "GET":
        return render(request, "takeoff/grid.html", _context(bid, [], split=split))
    rows = posted_rows(request.POST)
    if request.POST.get("action") == "show":  # B83e: change the document, keep the rows
        return render(request, "takeoff/grid.html", _context(bid, rows[:MAX_ROWS], split=split))
    if request.POST.get("action") == "paste":
        rows += grid.paste(request.POST.get("paste", ""), start=len(rows) + 1)
        return render(request, "takeoff/grid.html", _context(bid, rows[:MAX_ROWS], split=split))
    checked = grid.save_rows(bid, rows, by=user)
    saved = [r.line for r in checked if r.line is not None]
    kept = [r for r in checked if r.line is None]
    context = _context(bid, kept, saved=saved, kept=len(kept), split=split)
    return render(request, "takeoff/grid.html", context, status=400 if kept else 200)
