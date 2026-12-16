"""Grid pages (B19a; design 7.4c T2 and T3, 11.6 grids, 11.2a page rules).

    /bids/<bid_id>/grids/<key>/              list: page, sort, filter (GET)
    /bids/<bid_id>/grids/<key>/new/          add a row (GET form, POST)
    /bids/<bid_id>/grids/<key>/rows/<id>/    edit a row (GET form, POST)
    /bids/<bid_id>/grids/<key>/export/       CSV of the filtered, sorted rows

Only the bid's creator and team open these pages (B17b _open_bid); Administrators get 403
until the 4A read-only view. Every export, allowed or refused, is one download-log row.
"""

import csv
import re
import uuid
from collections.abc import Iterator
from typing import Any

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, StreamingHttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from app.core.audit import record_download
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
from app.estimating.models import Bid
from app.estimating.pages import _open_bid


def _grid(key: str) -> Grid:
    grid = GRIDS.get(key)
    if grid is None:
        raise Http404
    return grid


def _params(request: HttpRequest) -> dict[str, str]:
    keep = (k for k in request.GET if k in ("sort", "page") or k.startswith("f_"))
    return {k: request.GET.get(k, "") for k in keep}


@require_GET
def grid_page(request: HttpRequest, bid_id: uuid.UUID, key: str) -> HttpResponse:
    grid = _grid(key)
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    _, bid = opened
    params = _params(request)
    rows = page(grid, bid, params)
    rows.object_list = list(rows.object_list)  # one read, kept for preload and the cells
    grid.preload(rows.object_list)
    sort = params.get("sort", "")
    query = request.GET.copy()
    query.pop("page", None)
    cols = [c for c in grid.columns if c.listed]  # row-form-only inputs are not columns (B20b)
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
                    "filterable": (c.read is None or c.kind == "items")  # B21b
                    and c.kind in ("text", "tz", "ref", "choice", "unit", "items"),
                    "filter": params.get(f"f_{c.name}", ""),
                    "options": options(grid, bid, c) if c.kind == "choice" else [],
                }
                for c in cols
            ],
            "cells": [(grid.ident(r), [cell(r, c) for c in cols]) for r in rows],
            "query": query.urlencode(),
            "sort": sort,
            "notices": grid.notices(bid),
        },
    )


def _form(
    request: HttpRequest,
    bid: Bid,
    grid: Grid,
    values: dict[str, str],
    row: Any,
    errors: dict[str, str],
    status: int = 200,
) -> HttpResponse:
    def shown(c: Any) -> str:  # a formula cell shows the saved row, never posted text (B20b)
        if c.kind == "formula":
            return cell(row, c) if row is not None else "worked out when the row is saved"
        return values.get(c.name, "")

    fields = [
        {
            "col": c,
            "value": shown(c),
            "source": source(row, c) if row is not None and c.kind == "formula" else "",
            "options": options(grid, bid, c),
            "error": errors.get(c.name, ""),
            "locked": row is not None and c.name in grid.key_names,
        }
        for c in grid.columns
    ]
    context = {
        "bid": bid,
        "grid": grid,
        "row": row,
        "fields": fields,
        "row_error": errors.get("", ""),
    }
    return render(request, "estimating/grid_row.html", context, status=status)


@require_http_methods(["GET", "POST"])
def grid_row(
    request: HttpRequest, bid_id: uuid.UUID, key: str, row_id: str | None = None
) -> HttpResponse:
    grid = _grid(key)
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    row = None
    if row_id is not None:
        found = grid.lookup(row_id)
        row = None if found is None else grid.of(bid).filter(**found).first()
        if row is None:
            raise Http404
    if request.method == "POST":
        data = {c.name: request.POST.get(c.name, "") for c in grid.columns}
        try:
            save_row(grid, bid, user, data, row)
        except GridInputError as exc:
            return _form(request, bid, grid, data, row, exc.errors, status=400)
        return redirect("bid_grid", bid_id=bid.bid_id, key=grid.key)
    values = grid.initial(bid) if row is None else {c.name: raw(row, c) for c in grid.columns}
    return _form(request, bid, grid, values, row, {})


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
    params = _params(request)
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
