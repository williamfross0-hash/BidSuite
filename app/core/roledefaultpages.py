"""Administration -> Company settings: Role defaults (4D.3, 4D.6 role_default).

B15c3a. Administrators only (role-default changes need no second approval, plan Q7). The page
lists each role for all units and for each active unit as in effect today, with every
version; the form saves a new version. Logic, validation and logging: app.core.roledefaults.
"""

from datetime import date

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from app.core import roledefaults as rd
from app.core.access import administrator_required
from app.core.companysettings import SettingRefused, business_unit_choices
from app.core.models import CompanyRole, RoleDefault, User


def _names(ids: tuple[str, ...]) -> list[str]:
    users = {str(u.pk): u for u in User.objects.filter(pk__in=ids)}
    return [users[i].get_full_name() or users[i].username for i in ids]


def _row(a: rd.Assignment) -> dict[str, object]:
    return {
        "role": a.role,
        "unit": a.unit or "All units",
        "members": _names(a.members),
        "dropped": _names(a.dropped),
        "version": a.version,
        "inherited": a.version is not None and a.unit is not None and a.version.unit_id is None,
    }


def _versions() -> list[tuple[RoleDefault, list[str]]]:
    rows = RoleDefault.objects.prefetch_related("members__user").order_by(
        "role", "unit_id", "-effective_from", "-role_default_id"
    )
    return [(v, [m.user.username for m in v.members.all()]) for v in rows]


def _context() -> dict[str, object]:
    return {
        "today": timezone.localdate(),
        "rows": [_row(a) for a in rd.listing()],
        "versions": _versions(),
        "roles": CompanyRole.values,
        "units": business_unit_choices(),
        "accounts": {r: rd.eligible(r) for r in CompanyRole.values},
    }


@require_http_methods(["GET", "POST"])
@administrator_required
def role_defaults_page(request: HttpRequest) -> HttpResponse:
    context = _context()
    if request.method == "GET":
        return render(request, "core/role_defaults.html", context)
    post = request.POST
    try:
        try:
            start = date.fromisoformat(post.get("effective_from", "").strip())
        except ValueError:
            raise SettingRefused("Effective from: enter a date as YYYY-MM-DD") from None
        rd.save_role_default(
            request.user,
            post.get("role", ""),
            post.get("unit", "") or None,
            start,
            post.getlist("members"),
            post.get("reason", ""),
        )
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        return render(request, "core/role_defaults.html", context, status=refused.status)
    return redirect("role_defaults")
