"""Administration -> Company settings -> Timing settings (design 4D.3 group (4), 7.3; B15c6a).

Administrators only, no second approval (plan Q4). GET shows both settings in effect today
and every version; POST saves one setting with a reason.
"""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import timing
from app.core.access import administrator_required
from app.core.companysettings import SettingRefused
from app.core.models import TimingKey


def _context() -> dict[str, object]:
    return {
        "settings": [
            {
                "key": key.value,
                "now": timing.setting(key),
                "unit": timing.UNITS[key],
                "versions": timing.history(key),
            }
            for key in TimingKey
        ]
    }


@require_http_methods(["GET", "POST"])
@administrator_required
def timing_page(request: HttpRequest) -> HttpResponse:
    context = _context()
    if request.method == "GET":
        return render(request, "core/timing.html", context)
    post = request.POST
    try:
        timing.save_setting(
            request.user, post.get("key", ""), post.get("value", ""), post.get("reason", "")
        )
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        return render(request, "core/timing.html", context, status=refused.status)
    return redirect("timing")
