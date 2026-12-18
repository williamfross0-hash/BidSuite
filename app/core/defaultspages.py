"""Administration -> Company settings -> Defaults pages (design 4D.3, Appendix B; B15a).

Open to Administrators and to Users holding the Compliance Officer designation (plan Q5);
only Administrators change values; protected changes wait on the approvals page.
"""

from collections.abc import Callable
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import configreview, costcodes, defaults, licences, markupbonding, rom, timing
from app.core.access import is_administrator
from app.core.models import DefaultChangeRequest, DefaultKind, TimingKey

View = Callable[..., HttpResponse]


def _viewers_only(view: View) -> View:
    @wraps(view)
    def guarded(request: HttpRequest, *args: str, **kwargs: str) -> HttpResponse:
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not defaults.can_view(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return guarded


@require_http_methods(["GET"])
@_viewers_only
def defaults_page(request: HttpRequest) -> HttpResponse:
    cost_codes = costcodes.cost_code_system()
    context = {
        "rows": defaults.listing(),
        "no_default": defaults.no_default(),
        "cost_code_state": cost_codes.describe(),  # B15e plan Q5
        "cost_code_assumed": cost_codes.assumed,
        "bonding": markupbonding.bonding_in_effect(),  # B15c3b plan Q10
        "licences": licences.licence_state(),  # B15c4a plan Q8
        "thresholds_state": timing.thresholds_state(),  # B15c6a plan Q7
        "rates_state": timing.rates_state(),
        "sam_recheck": timing.setting(TimingKey.SAM_RECHECK),  # B15c6a plan Q1
        "late_change": timing.setting(TimingKey.LATE_CHANGE),
        "supplier_rating": timing.setting(TimingKey.SUPPLIER_RATING),  # B76b, 9.10
        "bands_state": rom.bands_state(),  # B15c6b plan Q6
        "waiting": len(defaults.pending_requests()),
        "is_admin": is_administrator(request.user),  # B111: Users get no admin-only links
    }
    return render(request, "core/defaults.html", context)


@require_http_methods(["GET", "POST"])
@_viewers_only
def default_detail(request: HttpRequest, key: str) -> HttpResponse:
    try:
        entry = defaults.lookup(key)
    except defaults.DefaultRefused as refused:
        return HttpResponse(refused.reason, status=404, content_type="text/plain; charset=utf-8")
    context: dict[str, object] = {
        "entry": entry,
        "same_as": defaults.same_as(key),
        "current": defaults.current(key),
        "history": defaults.history(key),
        "can_change": entry.kind != DefaultKind.BUILD_RULE and is_administrator(request.user),
    }
    if request.method == "GET":
        return render(request, "core/default_detail.html", context)
    try:
        result = defaults.change(
            request.user, key, request.POST.get("value", ""), request.POST.get("reason", "")
        )
    except defaults.DefaultRefused as refused:
        context["error"] = refused.reason
        return render(request, "core/default_detail.html", context, status=refused.status)
    if isinstance(result, DefaultChangeRequest):
        return redirect("default_requests")
    return redirect("default_detail", key=key)


@require_http_methods(["GET"])
@_viewers_only
def requests_page(request: HttpRequest) -> HttpResponse:
    context = {"requests": defaults.pending_requests(), "me": str(request.user.pk)}
    return render(request, "core/default_requests.html", context)


@require_http_methods(["POST"])
@_viewers_only
def request_action(request: HttpRequest, request_id: str, action: str) -> HttpResponse:
    try:
        if action == "approve":
            defaults.approve(request.user, int(request_id))
        elif action == "decline":
            defaults.decline(request.user, int(request_id), request.POST.get("reason", ""))
        else:
            defaults.withdraw(request.user, int(request_id))
    except defaults.DefaultRefused as refused:
        context = {
            "requests": defaults.pending_requests(),
            "me": str(request.user.pk),
            "error": refused.reason,
        }
        return render(request, "core/default_requests.html", context, status=refused.status)
    return redirect("default_requests")


@require_http_methods(["GET"])
@_viewers_only
def config_review_page(request: HttpRequest) -> HttpResponse:
    """B89: Administration -> Configuration review (read-only index; app.core.configreview)."""
    return render(request, "core/config_review.html", configreview.summary())
