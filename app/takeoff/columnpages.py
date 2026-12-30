"""Administration -> Company settings: Takeoff columns (design 8.9.4; block T13a).

/administration/company/takeoff-columns/   add, change, move or remove a column

Administrators only. Every save is a new version with a reason (app.takeoff.customcolumns).
"""

from typing import Any
from urllib.parse import urlencode

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.core.companypages import administrator_required
from app.core.companysettings import SettingRefused
from app.takeoff import customcolumns, formulas
from app.takeoff.customcolumns import ColumnRefused
from app.takeoff.models import COLUMN_KINDS, TakeoffColumnsVersion


def _posted(request: HttpRequest) -> dict[str, Any]:
    """The column form as clean_column reads it. The choices of an uploaded file follow the
    typed ones. What another kind would hold is not sent on."""
    post, upload = request.POST, request.FILES.get("file")
    column: dict[str, Any] = {"name": post.get("name", ""), "kind": post.get("kind", "")}
    if column["kind"] == "Choice":
        typed = post.get("choices", "")
        column["choices"] = customcolumns.choices_from_csv(typed.encode()) if typed.strip() else []
        if upload is not None:
            data = upload.read(customcolumns.MOST_BYTES + 1)
            column["choices"] += customcolumns.choices_from_csv(data)
    if column["kind"] == "Formula":
        column["formula"] = post.get("formula", "")
    return column


def _changed(request: HttpRequest, held: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
    action, raw = request.POST.get("action", ""), request.POST.get("at", "")
    at = int(raw) if raw.isascii() and raw.isdigit() else -1
    if action != "add" and not 0 <= at < len(held):
        raise ColumnRefused("choose a column")
    columns = list(held)
    if action == "add":
        columns.append(customcolumns.clean_column(_posted(request)))
        return columns, f"{columns[-1]['name']} added."
    if action == "change":
        old, columns[at] = columns[at], customcolumns.clean_column(_posted(request))
        new = columns[at]["name"]
        for i, c in enumerate(columns):  # a renamed column keeps its place in the formulas
            if c["kind"] == "Formula" and new != old["name"]:
                columns[i] = c | {"formula": formulas.rename(c["formula"], old["name"], new)}
        return columns, f"{columns[at]['name']} changed."
    if action == "remove":
        return columns, f"{columns.pop(at)['name']} removed."
    if action in ("up", "down"):
        to = at + (1 if action == "down" else -1)
        if not 0 <= to < len(columns):
            raise ColumnRefused(f"{columns[at]['name']} cannot move further")
        columns[at], columns[to] = columns[to], columns[at]
        return columns, f"{columns[to]['name']} moved."
    raise ColumnRefused("unknown action")


@require_http_methods(["GET", "POST"])
@administrator_required
def columns_page(request: HttpRequest) -> HttpResponse:
    version, status = customcolumns.latest(), 200
    held = version.columns if version else []
    context: dict[str, Any] = {
        "columns": held,
        "version": version,
        "history": TakeoffColumnsVersion.objects.select_related("created_by").order_by("-version"),
        "kinds": COLUMN_KINDS,
        "built_in": formulas.BUILT_IN,
    }
    if request.method == "POST":
        post = request.POST
        try:
            columns, done = _changed(request, held)
            base = post.get("base", "")
            saved = customcolumns.save_columns(
                request.user, columns, reason=post.get("reason", ""),
                base=int(base) if base.isascii() and base.isdigit() else 0,
            )  # fmt: skip
            done = f"{done} Saved as version {saved.version}."
            return redirect(f"{reverse('takeoff_columns')}?{urlencode({'done': done})}")
        except (ColumnRefused, SettingRefused) as e:
            status = e.status if isinstance(e, SettingRefused) else 400
            context |= {"error": str(e), "reason": post.get("reason", "")}
            if post.get("action") in ("add", "change"):
                context |= {"column": post, "choices": post.get("choices", "")}
            if post.get("action") == "change":
                context["at"] = post.get("at")
    else:
        raw = request.GET.get("edit", "")
        at = int(raw) if raw.isascii() and raw.isdigit() else -1
        if 0 <= at < len(held):
            choices = customcolumns.choices_as_csv(held[at].get("choices", []))
            context |= {"at": at, "column": held[at], "choices": choices}
        context["done"] = request.GET.get("done", "")
    return render(request, "takeoff/custom_columns.html", context, status=status)
