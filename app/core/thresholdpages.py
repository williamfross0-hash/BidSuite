"""Administration -> Company settings: Approval thresholds and Production mode pages (4D.3).

B15c1. The threshold pages open to Administrators and Compliance Officers (the approvers,
plan Q3); only an Administrator asks for a change, and the change takes effect when the
Compliance Officer or another Administrator approves it. The production-mode page is for
Administrators only (plan Q1). Logic and logging live in app.core.thresholds.
"""

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from app.core import thresholds as th
from app.core.companypages import administrator_required
from app.core.companysettings import SettingRefused, business_units, unit_history
from app.core.contracts import Designation


def _guard(request: HttpRequest) -> HttpResponse | None:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if not th.can_view(request.user):
        raise PermissionDenied
    return None


def _overview_context() -> dict[str, object]:
    units = [(u, th.tiers_in_effect(u.unit_id)) for u in business_units(include_inactive=True)]
    return {"units": units, "pending": th.pending_sets()}


@require_http_methods(["GET"])
def thresholds_page(request: HttpRequest) -> HttpResponse:
    if (refused := _guard(request)) is not None:
        return refused
    context = _overview_context()
    context["me"] = str(request.user.pk)
    return render(request, "core/threshold_tiers.html", context)


@require_http_methods(["GET", "POST"])
def threshold_unit(request: HttpRequest, code: str) -> HttpResponse:
    if (refused := _guard(request)) is not None:
        return refused
    try:
        unit = unit_history(code)[0]
    except SettingRefused, IndexError:
        raise Http404 from None
    context: dict[str, object] = {
        "unit": unit,
        "tiers": th.tiers_in_effect(code),
        "history": th.history(code),
        "designations": [d.value for d in Designation],
        "rows": range(1, th.MAX_TIERS + 1),
    }
    if request.method == "GET":
        return render(request, "core/threshold_unit.html", context)
    try:
        tiers = th.tiers_from_form(request.POST)
        th.request_tiers(request.user, code, tiers, request.POST.get("reason", ""))
    except SettingRefused as refused_change:
        context["error"], context["entered"] = refused_change.reason, request.POST
        return render(request, "core/threshold_unit.html", context, status=refused_change.status)
    return redirect("thresholds")


@require_POST
def threshold_action(request: HttpRequest, set_id: str, action: str) -> HttpResponse:
    if (refused := _guard(request)) is not None:
        return refused
    try:
        if action == "approve":
            th.approve(request.user, int(set_id))
        elif action == "decline":
            th.decline(request.user, int(set_id), request.POST.get("reason", ""))
        else:
            th.withdraw(request.user, int(set_id))
    except SettingRefused as refused_action:
        context = _overview_context()
        context["me"], context["error"] = str(request.user.pk), refused_action.reason
        return render(request, "core/threshold_tiers.html", context, status=refused_action.status)
    return redirect("thresholds")


@require_http_methods(["GET", "POST"])
@administrator_required
def production_mode(request: HttpRequest) -> HttpResponse:
    context: dict[str, object] = {
        "mode": th.instance_mode(),
        "tasks": th.blocking_tasks(),
        "history": th.mode_history(),
    }
    if request.method == "GET":
        return render(request, "core/production_mode.html", context)
    try:
        th.switch_to_production(request.user, request.POST.get("reason", ""))
    except SettingRefused as refused:
        context["error"] = refused.reason
        return render(request, "core/production_mode.html", context, status=refused.status)
    return redirect("production_mode")
