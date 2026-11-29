"""Administration -> Company settings -> ROM settings (design 4D.3, 7.4g, PD-11; B15c6b).

Administrators and Compliance Officers open the page; only Administrators ask for a change
(POST with part band, allowance or required). A change waits for the Compliance Officer or
another Administrator (POST .../requests/<part>/<id>/approve|decline|withdraw/).
"""

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from app.core import rom
from app.core.companysettings import SettingRefused
from app.core.models import RomClass, RomScope


def _guard(request: HttpRequest) -> HttpResponse | None:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if not rom.can_view(request.user):
        raise PermissionDenied
    return None


def _context(request: HttpRequest) -> dict[str, object]:
    return {
        "now": rom.rom_settings(),
        "classes": RomClass.values,
        "scopes": RomScope.values,
        "pending": rom.pending(),
        "history": [(part, rom.history(part)) for part in rom.PARTS],
        "me": str(request.user.pk),
    }


@require_http_methods(["GET", "POST"])
def rom_settings_page(request: HttpRequest) -> HttpResponse:
    if (refused := _guard(request)) is not None:
        return refused
    if request.method == "GET":
        return render(request, "core/rom_settings.html", _context(request))
    post = request.POST
    reason, part = post.get("reason", ""), post.get("part", "")
    try:
        if part == "band":
            rom.ask_band(
                request.user,
                post.get("rom_class", ""),
                post.get("mapped_class", ""),
                post.get("low", ""),
                post.get("high", ""),
                reason,
            )
        elif part == "allowance":
            rom.ask_allowance(request.user, post.get("trade", ""), post.get("pct", ""), reason)
        elif part == "required":
            rom.ask_required(request.user, post.get("scope", ""), post.get("amount", ""), reason)
        else:
            raise SettingRefused("no such ROM setting", 404)
    except SettingRefused as refused_ask:
        context = _context(request)
        context["error"], context["entered"] = refused_ask.reason, post
        return render(request, "core/rom_settings.html", context, status=refused_ask.status)
    return redirect("rom_settings")


@require_POST
def rom_action(request: HttpRequest, part: str, change_id: str, action: str) -> HttpResponse:
    if (refused := _guard(request)) is not None:
        return refused
    try:
        if action == "approve":
            rom.approve(request.user, part, int(change_id))
        elif action == "decline":
            rom.decline(request.user, part, int(change_id), request.POST.get("reason", ""))
        else:
            rom.withdraw(request.user, part, int(change_id))
    except SettingRefused as refused_action:
        context = _context(request)
        context["error"] = refused_action.reason
        return render(request, "core/rom_settings.html", context, status=refused_action.status)
    return redirect("rom_settings")
