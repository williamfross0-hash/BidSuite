"""The bid's own takeoff columns in a grid (design 8.9.4; block T13b).

    /bids/<bid_id>/takeoff/columns/    GET, POST

One row per current line, one input per custom column; a Formula column is worked out and
shown, not typed. ?item= shows one line, ?package= one package. Only the bid team opens it.
POST action "get" adds the company's columns and saved tool sets that the bid lacks.
"""

import uuid
from typing import Any
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.takeoff import columnvalues, customcolumns, toolsets
from app.takeoff.columnvalues import Typed, ValueRefused
from app.takeoff.customcolumns import ColumnRefused
from app.takeoff.detail import LineRefused, current_lines
from app.takeoff.models import TakeoffIntake
from app.takeoff.takeoffexports import quantity_text

PAGE_LINES = 50


def _typed(request: HttpRequest, columns: list[dict[str, Any]]) -> list[Typed]:
    """The cells on the posted page: v-<line>-<column number> and, as o-…, what it showed."""
    out = []
    for raw in request.POST.getlist("line")[:PAGE_LINES]:
        if not (raw.isascii() and raw.isdigit()):
            continue
        for i, c in enumerate(columns):
            if c["kind"] != "Formula" and f"o-{raw}-{i}" in request.POST:
                was, now = request.POST[f"o-{raw}-{i}"], request.POST.get(f"v-{raw}-{i}", "")
                out.append(Typed(int(raw), c["name"], was, now))
    return out


def _table(bid: Bid, lines: list[Any], typed: list[Typed],
           refused: dict[tuple[int, str], str]) -> list[dict[str, Any]]:  # fmt: skip
    again = {(t.line, t.column): t for t in typed}
    cells = columnvalues.rows_for(bid, lines)
    out = []
    for line in lines:
        row = []
        for i, cell in enumerate(cells[line.pk]):
            kept, error = again.get((line.pk, cell.column["name"])), None
            if kept is not None:
                error = refused.get((line.pk, cell.column["name"]))
            items: list[str] = []
            text = kept.now if kept else cell.text
            if cell.column["kind"] == "Choice":
                items = [c["item"] for c in columnvalues.choices_for(cell.column, line.package)]
                if text and text not in items:  # kept from before, or typed: still shown
                    items = [text, *items]
            row.append({
                "name": f"{line.pk}-{i}", "column": cell.column, "text": text, "was": cell.text,
                "shown": cell.shown, "why": cell.value.reason if cell.value else "",
                "error": error, "items": items,
            })  # fmt: skip
        out.append({"line": line, "quantity": quantity_text(line), "cells": row})
    return out


def lacks(bid: Bid) -> dict[str, list[str]]:
    """What the company has that this bid does not; empty until its intake is completed, which
    copies them by itself."""
    if not TakeoffIntake.objects.filter(bid=bid, completed_at__isnull=False).exists():
        return {}
    found = {
        "columns": [c["name"] for c in customcolumns.missing(bid)],
        "sets": toolsets.missing(bid),
    }
    return found if any(found.values()) else {}


def _get_company(bid: Bid, user: User) -> HttpResponse:
    if not lacks(bid):
        raise LineRefused("this bid already has the company's columns and saved tools")
    with transaction.atomic():
        names = customcolumns.add_missing(bid, by=user)
        with audit_context(person=str(user.pk), reason="Company tool sets added to this bid"):
            names += [s.name for s in toolsets.copy_to_bid(bid, by=user)]
    query = urlencode({"done": f"Added to this bid: {', '.join(names)}."})
    return redirect(f"{reverse('takeoff_values', args=[bid.bid_id])}?{query}")


@require_http_methods(["GET", "POST"])
def values_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    columns = customcolumns.of_bid(bid)
    item, package = request.GET.get("item", ""), request.GET.get("package", "")
    typed: list[Typed] = []
    refused: dict[tuple[int, str], str] = {}
    error = ""
    if request.method == "POST" and request.POST.get("action") == "get":
        try:
            return _get_company(bid, user)
        except (ColumnRefused, LineRefused) as e:
            error = str(e)
    elif request.method == "POST":
        typed = _typed(request, columns)
        try:
            count, refused = columnvalues.save(bid, typed, by=user)
        except ValueRefused as e:
            count, error = 0, str(e)
        if not refused and not error:
            done = f"{count} value{'' if count == 1 else 's'} saved." if count else "No change."
            query = {"item": item, "package": package, "page": request.GET.get("page", "")}
            kept = {k: v for k, v in query.items() if v} | {"done": done}
            return redirect(
                f"{reverse('takeoff_values', args=[bid.bid_id])}?{urlencode(kept)}"
            )  # fmt: skip
    held = current_lines(bid).select_related("measurement").order_by("item_id")
    packages = sorted(set(held.order_by().values_list("package", flat=True).distinct()))
    found = held.filter(item_id=item) if item else held
    found = found.filter(package=package) if package else found
    page = Paginator(found, PAGE_LINES).get_page(request.GET.get("page"))
    context = {
        "bid": bid, "columns": columns, "page": page, "item": item, "package": package,
        "packages": packages, "done": request.GET.get("done", ""), "error": error,
        "refused": len(refused), "lacks": lacks(bid), "yes": columnvalues.YES,
        "table": _table(bid, list(page.object_list), typed, refused) if columns else [],
    }  # fmt: skip
    status = 400 if refused or error else 200
    return render(request, "takeoff/column_values.html", context, status=status)
