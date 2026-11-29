"""Administration -> Company settings: CMMC detail per business unit (4D.3 group (3); B15c5b).

Administrators only (no second approval, plan Q11). The page shows the detail in effect today
for every active business unit and every version; its one form saves a new version for a
unit chosen from business_unit_choices(). Logic, validation and logging live in app.core.cmmc.
A blank value reads Unknown, never zero or a guess (Appendix B B.3).
"""

from datetime import date

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from app.core import cmmc
from app.core.access import administrator_required
from app.core.companysettings import SettingRefused, business_unit_choices
from app.core.models import Applies, CmmcLevel, CmmcStatusKind, CmmcVersion

DATES = ("status_date", "expires", "last_affirmed", "close_by")


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise SettingRefused("Effective from: enter a date as YYYY-MM-DD") from None


def _version(v: CmmcVersion) -> tuple[CmmcVersion, list[str]]:
    return v, [cmmc.shown(getattr(v, name)) for name in DATES]


@require_http_methods(["GET", "POST"])
@administrator_required
def cmmc_page(request: HttpRequest) -> HttpResponse:
    context: dict[str, object] = {
        "today": timezone.localdate(),
        "rows": [(r, [cmmc.shown(getattr(r, n)) for n in DATES]) for r in cmmc.cmmc_statuses()],
        "versions": [_version(v) for v in cmmc.history()],
        "units": business_unit_choices(),
        "kinds": [k for k in CmmcStatusKind.values if k != CmmcStatusKind.UNKNOWN],
        "levels": [lv for lv in CmmcLevel.values if lv != CmmcLevel.UNKNOWN],
        "applies_choices": Applies.values,
    }
    if request.method == "GET":
        return render(request, "core/cmmc.html", context)
    post = request.POST
    try:
        cmmc.save_cmmc(
            request.user,
            post.get("unit", ""),
            _date(post.get("effective_from", "")),
            post.get("status_kind", ""),
            post.get("level", ""),
            post.get("identifiers", ""),
            post.get("status_date", ""),
            post.get("expires", ""),
            post.get("last_affirmed", ""),
            post.get("close_by", ""),
            post.get("reason", ""),
            interval=post.get("interval", ""),
            interval_citation=post.get("interval_citation", ""),
            official_source=post.get("official_source", ""),
            section=post.get("section", ""),
            url=post.get("url", ""),
            applies=post.get("applies", ""),
            rationale=post.get("rationale", ""),
        )
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        return render(request, "core/cmmc.html", context, status=refused.status)
    return redirect("cmmc")
