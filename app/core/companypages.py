"""Administration -> Company settings: Business units and Work types pages (1A, 4B, 4D.3; B15b).

Administrators only (B15b plan Q8); everyone else gets 403, signed-out visitors go to
sign-in. A saved change applies at once and is logged (app.core.companysettings).
"""

from collections.abc import Callable
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import companysettings as cs
from app.core.access import is_administrator
from app.core.models import WorkType

View = Callable[..., HttpResponse]


def administrator_required(view: View) -> View:
    """As app.core.access.administrator_required, for views with URL arguments."""

    @wraps(view)
    def guarded(request: HttpRequest, *args: str, **kwargs: str) -> HttpResponse:
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not is_administrator(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return guarded


def _units_context() -> dict[str, object]:
    return {"units": cs.business_units(include_inactive=True), "default_prefix": cs.SERVICE_PREFIX}


@require_http_methods(["GET", "POST"])
@administrator_required
def business_units_page(request: HttpRequest) -> HttpResponse:
    context = _units_context()
    if request.method == "GET":
        return render(request, "core/business_units.html", context)
    p = request.POST
    try:
        cs.add_unit(
            request.user,
            p.get("code", ""),
            p.get("name", ""),
            p.get("location", ""),
            p.get("item_id_prefix", ""),
            p.get("reason", ""),
        )
    except cs.SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, p
        return render(request, "core/business_units.html", context, status=refused.status)
    return redirect("business_units")


@require_http_methods(["GET", "POST"])
@administrator_required
def business_unit_detail(request: HttpRequest, code: str) -> HttpResponse:
    try:
        history = cs.unit_history(code)
    except cs.SettingRefused as refused:
        return HttpResponse(refused.reason, status=404, content_type="text/plain; charset=utf-8")
    context: dict[str, object] = {"current": history[0], "history": history}
    if request.method == "GET":
        return render(request, "core/business_unit_detail.html", context)
    p = request.POST
    try:
        cs.change_unit(
            request.user,
            code,
            p.get("name", ""),
            p.get("location", ""),
            p.get("item_id_prefix", ""),
            p.get("active") == "yes",
            p.get("reason", ""),
        )
    except cs.SettingRefused as refused:
        context["error"] = refused.reason
        return render(request, "core/business_unit_detail.html", context, status=refused.status)
    return redirect("business_unit_detail", code=code)


def _work_types_context() -> dict[str, object]:
    current = cs.work_types()
    rows = [(wt, current[wt], cs.work_type_history(wt)) for wt in WorkType]
    return {"rows": rows}


@require_http_methods(["GET", "POST"])
@administrator_required
def work_types_page(request: HttpRequest) -> HttpResponse:
    context = _work_types_context()
    if request.method == "GET":
        return render(request, "core/work_types.html", context)
    p = request.POST
    try:
        work_type = WorkType(p.get("work_type", ""))
    except ValueError:
        context["error"] = "no such work type"
        return render(request, "core/work_types.html", context, status=400)
    try:
        cs.switch_work_type(request.user, work_type, p.get("enabled") == "yes", p.get("reason", ""))
    except cs.SettingRefused as refused:
        context["error"] = refused.reason
        return render(request, "core/work_types.html", context, status=refused.status)
    return redirect("work_types")
