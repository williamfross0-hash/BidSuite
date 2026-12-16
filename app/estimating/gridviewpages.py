"""Saved grid views: the grid page's Save and Save a copy, and the Administrator's Shared grid
views page (block B83d2a; design 11.2a "Grids", 6.3 grid_view).

    /bids/<bid_id>/grids/<key>/views/    POST action=save (the person's own view of what the
                                         grid shows now) or action=copy (a copy of view=<id>)
    /administration/grid-views/          GET the shared views, POST share one (Administrators)

The service is app.core.gridviews; this module checks a view against its register grid's
columns. Every refusal sits next to its field and says what to enter (11.2a).
TODO(design): 11.2a lets an Administrator "share views by designation", but Administrators
open no bid grid (4A), so they build a shared view on this page by naming its grid, columns,
filters and sort; a shared view is changed by sharing it again under the same name.
"""

import uuid
from collections.abc import Mapping
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from app.core import gridviews
from app.core.access import administrator_required
from app.core.models import GridView, User
from app.estimating.gridpages import _grid, filterable, render_grid
from app.estimating.grids import GRIDS, Grid
from app.estimating.pages import _open_bid


def check(grid: Grid, cols: list[str], filters: Mapping[str, str], sort: str) -> dict[str, str]:
    """Each refused part of a view, with its fix; {} when the view fits the grid."""
    listed = [c for c in grid.columns if c.listed]
    names = [c.name for c in listed]
    errors: dict[str, str] = {}
    unknown = [n for n in cols if n not in names]
    if unknown:
        errors["columns"] = (
            f"{', '.join(unknown)} is not a column of the {grid.title}. "
            f"Use these names, separated by commas: {', '.join(names)}."
        )
    can = [c.name for c in listed if filterable(c)]
    bad = [n for n, v in filters.items() if v.strip() and n not in can]
    if bad:
        errors["filters"] = (
            f"{', '.join(bad)} cannot be filtered on the {grid.title}. "
            f"Filter only these columns: {', '.join(can) or 'none'}."
        )
    if sort.strip() and sort.strip().lstrip("-") not in names:
        errors["sort"] = (
            f"{sort.strip()} is not a column of the {grid.title}. Enter a column "
            'name, with "-" in front to sort from the highest down.'
        )
    return errors


def _filters(post: Mapping[str, str]) -> dict[str, str]:
    return {k[2:]: v for k, v in post.items() if k.startswith("f_") and v.strip()}


@require_POST
def grid_views(request: HttpRequest, bid_id: uuid.UUID, key: str) -> HttpResponse:
    """Save what the grid shows as the person's own view, or save a copy of a view."""
    grid = _grid(key)
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    post = request.POST
    action = "copy" if post.get("action") == "copy" else "save"
    source = gridviews.find(user, grid.key, post.get("view", "")) if action == "copy" else None
    try:
        if action == "copy":
            if source is None:
                raise Http404
            view = gridviews.copy_view(user, source, post.get("name", ""))
        else:
            cols = [n for n in post.get("cols", "").split(",") if n]
            filters, sort = _filters(post), post.get("sort", "")
            if errors := check(grid, cols, filters, sort):
                raise gridviews.ViewRefused(errors)
            view = gridviews.save_view(user, grid.key, post.get("name", ""), cols, filters, sort)
    except gridviews.ViewRefused as refused:
        if source is not None:  # the copy's fix is shown on the view it copies
            params = gridviews.params_of(source)
        else:
            keep = [k for k in post if k in ("cols", "sort") or k.startswith("f_")]
            params = {k: post.get(k, "") for k in keep}
        return render_grid(
            request,
            grid,
            bid,
            user,
            params,
            source,
            status=400,
            view_errors=refused.errors,
            view_name=post.get("name", ""),
            view_action=action,
        )
    url = reverse("bid_grid", args=[bid.bid_id, grid.key])
    return redirect(f"{url}?view={view.view_id}")


def _shared_context(values: Mapping[str, str], errors: Mapping[str, str]) -> dict[str, Any]:
    return {
        "grids": sorted(
            ((g.key, f"{g.title} ({g.template})") for g in GRIDS.values()), key=lambda p: p[1]
        ),
        "designations": gridviews.DESIGNATIONS,
        "shared": GridView.objects.filter(owner__isnull=True).order_by("page", "name"),
        "v": values,
        "errors": errors,
    }


def _filter_lines(text: str) -> tuple[dict[str, str], str]:
    """Lines "column = text" -> {column: text}; the first unreadable line, or ""."""
    found: dict[str, str] = {}
    for line in (x.strip() for x in text.splitlines()):
        if not line:
            continue
        name, sep, value = line.partition("=")
        if not sep or not name.strip():
            return found, line
        found[name.strip()] = value.strip()
    return found, ""


@require_http_methods(["GET", "POST"])
@administrator_required
def shared_views(request: HttpRequest) -> HttpResponse:
    """The Administrator's Shared grid views page: each shared view and the form to share
    one with every holder of a designation (6.3: read-only for them)."""
    if request.method == "GET":
        return render(request, "estimating/grid_views_shared.html", _shared_context({}, {}))
    post = request.POST
    values = {
        k: post.get(k, "") for k in ("page", "name", "designation", "columns", "filters", "sort")
    }
    errors = gridviews.share_errors(values["name"], values["designation"])
    grid = GRIDS.get(values["page"])
    filters, unread = _filter_lines(values["filters"])
    cols: list[str] = []
    if grid is None:
        errors["page"] = "Choose the grid the view is for from the list."
    else:
        cols = [n.strip() for n in values["columns"].split(",") if n.strip()]
        errors = check(grid, cols, filters, values["sort"]) | errors
    if unread:
        errors["filters"] = (
            f'"{unread}" is not a filter line. Write one filter per line as '
            '"column = text", for example "status = Open".'
        )
    if not errors and grid is not None:
        admin = request.user
        if not isinstance(admin, User):  # administrator_required let only an account in
            raise Http404
        try:
            gridviews.share_view(
                admin,
                grid.key,
                values["name"],
                values["designation"],
                cols,
                filters,
                values["sort"],
            )
        except gridviews.ViewRefused as refused:
            errors |= refused.errors
        else:
            return redirect("grid_views_shared")
    context = _shared_context(values, errors)
    return render(request, "estimating/grid_views_shared.html", context, status=400)
