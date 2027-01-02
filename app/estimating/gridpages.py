"""Grid pages (B19a; design 7.4c T2 and T3, 11.6 grids, 11.2a page rules).

    /bids/<bid_id>/grids/<key>/              list: page, sort, filter (GET)
    /bids/<bid_id>/grids/<key>/new/          add a row (GET form, POST)
    /bids/<bid_id>/grids/<key>/rows/<id>/    edit a row (GET form, POST)
    /bids/<bid_id>/grids/<key>/export/       CSV of the filtered, sorted rows
    /bids/<bid_id>/grids/<key>/cell/         save one cell (POST; B83b)
    /bids/<bid_id>/grids/<key>/draft/        keep or discard a row form's draft (POST; B83b)
    /undo/                                   undo the person's last grid save (POST; B83b)
    /bids/<bid_id>/grids/<key>/views/        save a view or a copy of one (POST; B83d2a)

B83d2a (11.2a "Grids", 6.3 grid_view): ?cols=<names> (or col=<name> repeated) chooses the
columns shown, the row ID (key) column always first; ?view=<id> opens a saved view (the
person's own or one shared with a designation they hold) with its columns, filters and sort,
for the page and the export. Header rows and the key column stay in view (bidsuite.css).

Only the bid's creator and team open these pages (B17b _open_bid); Administrators get 403
until the 4A read-only view. Every export, allowed or refused, is one download-log row.

B83b (11.2a "Autosave and undo", 11.6 Concurrent editing): a grid cell is saved when the person
leaves it or presses Enter, as an ordinary save checked against the row version; the row form
keeps a draft in user_draft while the person types ("Draft saved") and Save runs the normal
checks; a save or a draft against a changed row opens the side-by-side conflict screen; Undo
saves the remembered values back as a new logged change (app/core/drafts.py).
TODO(design): a row-form post that carries no row_version (no page sends one without it) is not
version-checked, so earlier pages and tests keep working. Adding a row is not undoable: a row
is never deleted and an issued ID is never taken back (11.2a). Cells of key, formula, derived,
file, person, unit, reference and Item ID columns are edited on the row form only.
"""

import csv
import json
import re
import uuid
from collections.abc import Iterator
from typing import Any

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse, StreamingHttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from app.core import drafts, gridviews, splitview
from app.core.audit import audit_context, record_download
from app.core.fixes import grid_fix, grid_fixes, row_fix
from app.core.models import User
from app.estimating import pricetoolpages
from app.estimating.grids import (
    GRIDS,
    Grid,
    GridInputError,
    cell,
    export_lines,
    options,
    page,
    raw,
    save_row,
    source,
)
from app.estimating.gridshow import column_sets, shown, totals
from app.estimating.models import Bid
from app.estimating.pages import _open_bid, _signed_in_user

# Cells typed in on the grid itself (B83b); every other column is edited on the row form.
TYPED_KINDS = frozenset(
    {"text", "choice", "date", "time", "tz", "rank", "days", "money", "tracked"}
)


def _grid(key: str) -> Grid:
    grid = GRIDS.get(key)
    if grid is None:
        raise Http404
    return grid


def _params(request: HttpRequest) -> dict[str, str]:
    keep = (k for k in request.GET if k in ("sort", "page", "cols", "view") or k.startswith("f_"))
    params = {k: request.GET.get(k, "") for k in keep}
    if "col" in request.GET:  # the column chooser's ticked boxes (B83d2a)
        params["cols"] = ",".join(request.GET.getlist("col"))
    return params


def view_params(request: HttpRequest, grid: Grid, user: User) -> tuple[dict[str, str], Any]:
    """The page's query, or a saved view's columns, filters and sort when ?view= names one
    the person may open (404 otherwise). Returns (params, view or None)."""
    params = _params(request)
    if not params.get("view"):
        return params, None
    view = gridviews.find(user, grid.key, params["view"])
    if view is None:
        raise Http404
    kept = {k: v for k, v in params.items() if k in ("page", "view")}
    return gridviews.params_of(view) | kept, view


# 11.2a split view: quote leveling and compliance (B83d2b2); the estimate since B133 (BS-UI-1)
SPLIT = ("quotes", "compliance", "estimate")


def filterable(col: Any) -> bool:
    """A column the grid filters on (B19a; items: a shown reader, B21b)."""
    return (col.read is None or col.kind == "items") and col.kind in (
        "text",
        "tz",
        "ref",
        "choice",
        "unit",
        "items",
    )


def filter_choices(grid: Grid, bid: Bid, col: Any) -> list[tuple[str, str]]:
    """BS-119: a filter starts at "Any" for every choice column. options() leaves the blank out
    of a required column, which is right in the row form, but here the first choice was then
    sent with every other filter and hid rows nobody asked to hide."""
    if col.kind != "choice":
        return []
    return [("", "Any"), *(pair for pair in options(grid, bid, col) if pair[0])]


def shown_columns(grid: Grid, cols: str) -> list[Any]:
    """The listed columns the person chose (all when none), the key column(s) always kept."""
    listed = [c for c in grid.columns if c.listed]  # row-form-only inputs are not columns
    wanted = {n for n in cols.split(",") if n}
    if not wanted:
        return listed
    return [c for c in listed if c.name in wanted or c.name in grid.key_names]


@require_GET
def grid_page(request: HttpRequest, bid_id: uuid.UUID, key: str) -> HttpResponse:
    grid = _grid(key)
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    params, view = view_params(request, grid, user)
    return render_grid(request, grid, bid, user, params, view)


def render_grid(
    request: HttpRequest,
    grid: Grid,
    bid: Bid,
    user: User,
    params: dict[str, str],
    view: Any,
    status: int = 200,
    **extra: Any,
) -> HttpResponse:
    """The grid page (B19a), with the saved views of B83d2a."""
    rows = page(grid, bid, params)
    rows.object_list = list(rows.object_list)  # one read, kept for preload and the cells
    grid.preload(rows.object_list)
    sort = params.get("sort", "")
    query = request.GET.copy()
    query.pop("page", None)
    cols = shown_columns(grid, params.get("cols", ""))
    state = {k: v for k, v in params.items() if k not in ("page", "view") and v}
    base = {k: v for k, v in state.items() if k != "sort"}
    typed = [c for c in cols if _typed(grid, c)]
    versions = drafts.row_versions(grid.model, [r.pk for r in rows.object_list])
    split = None
    if grid.key in SPLIT:  # the picker keeps what the grid shows (filters, sort, columns, view)
        keep = splitview.query_pairs(request.GET)
        split = splitview.split_view(str(bid.bid_id), request.GET.get("doc", ""), keep)
    return render(
        request,
        "estimating/grid.html",
        {
            "bid": bid,
            "grid": grid,
            "page": rows,
            "headers": [
                {
                    "col": c,
                    "sort": c.name if sort != c.name else f"-{c.name}",
                    "filterable": filterable(c),
                    "filter": params.get(f"f_{c.name}", ""),
                    "options": filter_choices(grid, bid, c),
                }
                for c in cols
            ],
            "cells": [
                (
                    grid.ident(r),
                    [shown(bid, r, c) for c in cols],
                    versions[str(r.pk)],
                    json.dumps({c.name: raw(r, c) for c in typed}),
                )
                for r in rows
            ],
            "totals": totals(grid, bid, params, cols),
            "column_sets": column_sets(grid, state),
            "typed": {c.name for c in typed},
            "undo": _own_undo(request, bid, grid),
            "query": query.urlencode(),
            "sort": sort,
            "notices": grid.notices(bid),
            "tools": pricetoolpages.tools(bid, grid.key),
            "base": urlencode(base),
            "state": state,
            "views": gridviews.visible(user, grid.key),
            "view": view,
            "read_only": view is not None and gridviews.read_only(user, view),
            "choices": [(c, c in cols, c.name in grid.key_names) for c in grid.columns if c.listed],
            "split": split,
        }
        | extra,
        status=status,
    )


def _own_undo(request: HttpRequest, bid: Bid, grid: Grid) -> drafts.UndoEntry | None:
    """The person's last save, offered on the list it was made on (BS-022): on another list
    "Undo my last save – Estimate, row X" read as if it were about the list shown."""
    entry = drafts.last(request.session)
    here = entry is not None and (entry.page, entry.bid_id) == (grid.key, str(bid.bid_id))
    return entry if here else None


def _form(
    request: HttpRequest,
    bid: Bid,
    grid: Grid,
    values: dict[str, str],
    row: Any,
    errors: dict[str, str],
    status: int = 200,
    version: str = "",
    draft: Any = None,
) -> HttpResponse:
    def shown(c: Any) -> str:  # a formula cell shows the saved row, never posted text (B20b)
        if c.kind == "formula":
            return cell(row, c) if row is not None else "worked out when the row is saved"
        return values.get(c.name, "")

    def fix(c: Any, listed: list[tuple[str, str]]) -> str:  # 11.2a "Errors that say the fix"
        return grid_fix(c, errors[c.name], listed) if c.name in errors else ""

    fields = []
    for c in grid.columns:
        listed = options(grid, bid, c)
        fields.append(
            {
                "col": c,
                "value": shown(c),
                "source": source(row, c) if row is not None and c.kind == "formula" else "",
                "options": listed,
                "error": fix(c, listed),
                "locked": row is not None and c.name in grid.key_names,
            }
        )
    context = {
        "bid": bid,
        "grid": grid,
        "row": row,
        "fields": fields,
        "row_error": row_fix(errors[""]) if "" in errors else "",
        "row_id": grid.ident(row) if row is not None else "",
        "row_version": version,
        "draft": draft,
    }
    return render(request, "estimating/grid_row.html", context, status=status)


def _row(grid: Grid, bid: Bid, row_id: str) -> Any:
    found = grid.lookup(row_id)
    row = None if found is None else grid.of(bid).filter(**found).first()
    if row is None:
        raise Http404
    return row


def _typed(grid: Grid, col: Any) -> bool:
    return col.kind in TYPED_KINDS and col.read is None and col.name not in grid.key_names


def _values(grid: Grid, row: Any) -> dict[str, str]:
    return {c.name: raw(row, c) for c in grid.columns}


def _conflict(
    request: HttpRequest, bid: Bid, grid: Grid, row: Any, mine: dict[str, str], why: str
) -> HttpResponse:
    """The side-by-side conflict screen (11.6, as the workbook import's, 8.7): nothing is
    overwritten; the person keeps their values (a new ordinary save) or the saved ones."""
    saved = _values(grid, row)
    fields = [
        {
            "col": c,
            "saved": saved[c.name],
            "mine": mine.get(c.name, saved[c.name]),
            "differs": saved[c.name] != mine.get(c.name, saved[c.name]),
        }
        for c in grid.columns
        if c.kind != "formula" and c.name not in grid.key_names
    ]
    context = {
        "bid": bid,
        "grid": grid,
        "row_id": grid.ident(row),
        "fields": fields,
        "why": why,
        "row_version": drafts.row_version(row),
    }
    return render(request, "estimating/grid_conflict.html", context, status=409)


def _save(
    request: HttpRequest, bid: Bid, grid: Grid, user: User, row: Any, data: dict[str, str]
) -> Any:
    """An ordinary save: checked against the row version the page sent, remembered for Undo
    (edits only), and the person's draft of the row is then discarded. Raises StaleRow and
    GridInputError."""
    before = _values(grid, row) if row is not None else {}
    base = request.POST.get("row_version")
    with transaction.atomic():
        if row is not None and base is not None:
            drafts.check_version(row, base)
        start = drafts.row_version(row) if row is not None else ""
        saved = save_row(grid, bid, user, data, row)
    label = grid.model._meta.label
    if row is not None:
        ident = grid.ident(saved)
        drafts.remember(
            request.session,
            drafts.UndoEntry(
                record_type=label,
                bid_id=str(bid.bid_id),
                page=grid.key,
                row=ident,
                label=f"{grid.title}, row {ident}",
                before=before,
                version=drafts.row_version(saved),
                base=start,
            ),
        )
    drafts.discard(user, label, grid.ident(row) if row is not None else "", str(bid.bid_id))
    return saved


@require_http_methods(["GET", "POST"])
def grid_row(
    request: HttpRequest, bid_id: uuid.UUID, key: str, row_id: str | None = None
) -> HttpResponse:
    grid = _grid(key)
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    row = None if row_id is None else _row(grid, bid, row_id)
    version = "" if row is None else drafts.row_version(row)
    if request.method == "POST":
        data = {c.name: request.POST.get(c.name, "") for c in grid.columns}
        try:
            _save(request, bid, grid, user, row, data)
        except drafts.StaleRow:
            why = "Someone saved this row after you opened it."
            return _conflict(request, bid, grid, row, data, why)
        except GridInputError as exc:
            base = request.POST.get("row_version", version)
            return _form(request, bid, grid, data, row, exc.errors, status=400, version=base)
        return redirect("bid_grid", bid_id=bid.bid_id, key=grid.key)
    values = grid.initial(bid) if row is None else _values(grid, row)
    if row is None:  # B138: a page that made the row's ID may name it, and what follows from it
        values |= {c.name: request.GET[c.name] for c in grid.columns if c.name in request.GET}
    ident = "" if row is None else grid.ident(row)
    draft = drafts.draft_for(user, grid.model._meta.label, ident, str(bid.bid_id))
    if draft is not None:
        if row is not None and draft.base_row_version != version:
            why = "Your draft began before someone saved this row."
            return _conflict(request, bid, grid, row, draft.field_values, why)
        values |= draft.field_values
        version = draft.base_row_version
    return _form(request, bid, grid, values, row, {}, version=version, draft=draft)


@require_POST
def grid_cell(request: HttpRequest, bid_id: uuid.UUID, key: str) -> HttpResponse:
    """One cell saved when the person leaves it or presses Enter (11.2a): an ordinary save of
    the row with that one value changed, checked against the row version."""
    grid = _grid(key)
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    row = _row(grid, bid, request.POST.get("row", ""))
    col = grid.column(request.POST.get("column", ""))
    if col is None or not col.listed or not _typed(grid, col):
        return JsonResponse({"error": "This cell is changed on the row's Edit page."}, status=400)
    data = _values(grid, row) | {col.name: request.POST.get("value", "")}
    try:
        saved = _save(request, bid, grid, user, row, data)
    except drafts.StaleRow:
        why = "Someone saved this row after you opened the grid."
        return _conflict(request, bid, grid, row, data, why)
    except GridInputError as exc:  # said as its fix, beside the cell (11.2a; B83d2b1)
        if col.name in exc.errors:
            error = grid_fix(col, exc.errors[col.name], options(grid, bid, col))
        else:
            error = " ".join(grid_fixes(grid.columns, exc.errors).values())
        return JsonResponse({"error": error, "column": col.name}, status=400)
    return JsonResponse({"version": drafts.row_version(saved), "text": shown(bid, saved, col).text})


@require_POST
def grid_draft(request: HttpRequest, bid_id: uuid.UUID, key: str) -> HttpResponse:
    """Keep the row form's values as the person's draft (6.3), or discard it. A draft changes
    no record, gate, status or log."""
    grid = _grid(key)
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    ident = request.POST.get("row", "")
    row = _row(grid, bid, ident) if ident else None
    label = grid.model._meta.label
    if request.POST.get("action") == "discard":
        drafts.discard(user, label, ident, str(bid.bid_id))
        if row is None:
            return redirect("bid_grid_new", bid_id=bid.bid_id, key=grid.key)
        return redirect("bid_grid_row", bid_id=bid.bid_id, key=grid.key, row_id=ident)
    names = {c.name for c in grid.columns if c.kind != "formula"} - {"row", "row_version"}
    values = {n: request.POST.get(n, "") for n in request.POST if n in names}
    base = request.POST.get("row_version", "")
    draft = drafts.save_draft(user, label, ident, str(bid.bid_id), base, values)
    return JsonResponse({"status": drafts.DRAFT_SAVED, "last_saved": draft.last_saved.isoformat()})


@require_POST
def undo(request: HttpRequest) -> HttpResponse:
    """Undo the person's newest remembered save in this session (11.2a): its fields are saved
    back as a new logged change; nothing leaves the logs."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    entry = drafts.last(request.session)
    if entry is None:
        messages.info(request, "There is nothing of yours to undo in this session.")
        back = request.POST.get("next", "")
        safe = url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()})
        return redirect(back if back.startswith("/") and safe else "home")
    grid = _grid(entry.page)
    opened = _open_bid(request, uuid.UUID(entry.bid_id))
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    drafts.pop(request.session)
    row = _row(grid, bid, entry.row)
    if drafts.row_version(row) != entry.version:
        why = "Someone saved this row after your save, so Undo would overwrite their change."
        return _conflict(request, bid, grid, row, entry.before, why)
    try:
        with audit_context(reason=f"Undo of {entry.label}"):
            save_row(grid, bid, user, entry.before, row)
    except GridInputError as exc:
        messages.error(request, f"Undo refused: {'; '.join(exc.errors.values())}")
    else:
        drafts.undone(request.session, entry, drafts.row_version(row))
        messages.success(request, f"Undone: {entry.label}")
    return redirect("bid_grid", bid_id=bid.bid_id, key=grid.key)


@require_GET
def grid_export(request: HttpRequest, bid_id: uuid.UUID, key: str) -> HttpResponseBase:
    grid = _grid(key)
    file_ref = f"grid:{grid.template}:{bid_id}"
    try:
        opened = _open_bid(request, bid_id)
    except PermissionDenied:
        user = request.user
        record_download(getattr(user, "pk", ""), file_ref, allowed=False, bid_id=str(bid_id),
                        detail={"grid": grid.key, "reason": "not on the bid team"})  # fmt: skip
        raise
    if isinstance(opened, HttpResponse):
        record_download("", file_ref, allowed=False, bid_id=str(bid_id),
                        detail={"grid": grid.key, "reason": "signed out"})  # fmt: skip
        return opened
    user, bid = opened
    params, _ = view_params(request, grid, user)
    params.pop("page", None)
    detail = {"grid": grid.key, "template": grid.template, "filter": params}
    record_download(user.pk, file_ref, allowed=True, bid_id=str(bid.bid_id), detail=detail)
    writer = csv.writer(_Echo())

    def lines() -> Iterator[str]:
        for line in export_lines(grid, bid, params):
            yield writer.writerow(line)

    response = StreamingHttpResponse(lines(), content_type="text/csv; charset=utf-8")
    name = re.sub(r"[^A-Za-z0-9._-]", "_", f"{bid.bid_no}_{grid.template}_{grid.key}.csv")
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


class _Echo:
    def write(self, value: str) -> str:
        return value
