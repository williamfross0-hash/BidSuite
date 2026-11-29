"""Administration -> Company settings: Size status by NAICS code (4D.3 group (1); B15c4b).

Administrators only (no second approval, plan Q9). The page shows the status in effect today
for every NAICS code and every version; its one form saves a new version, with an optional
SAM.gov representation evidence file. Logic, validation and logging live in
app.core.sizestatus. A blank value reads Unknown, never zero or a guess (Appendix B B.3).
"""

from datetime import date

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from app.core import sizestatus as ss
from app.core.access import administrator_required
from app.core.companysettings import SettingRefused
from app.core.licences import date_text
from app.core.models import Applies, SizeStatus, SizeStatusVersion


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise SettingRefused("Effective from: enter a date as YYYY-MM-DD") from None


def _version(v: SizeStatusVersion) -> tuple[SizeStatusVersion, str]:
    return v, date_text(getattr(v, "as_of"))  # noqa: B009


@require_http_methods(["GET", "POST"])
@administrator_required
def size_status_page(request: HttpRequest) -> HttpResponse:
    today = timezone.localdate()
    context: dict[str, object] = {
        "today": today,
        "rows": [(r, date_text(r.as_of)) for r in ss.size_statuses()],
        "versions": [_version(v) for v in ss.history()],
        "statuses": SizeStatus.values,
        "applies_choices": Applies.values,
    }
    if request.method == "GET":
        return render(request, "core/size_status.html", context)
    post, upload = request.POST, request.FILES.get("evidence")
    try:
        ss.save_size_status(
            request.user,
            post.get("naics_code", ""),
            _date(post.get("effective_from", "")),
            post.get("status", ""),
            post.get("as_of", ""),
            post.get("size_standard", ""),
            post.get("citation", ""),
            post.get("reason", ""),
            official_source=post.get("official_source", ""),
            section=post.get("section", ""),
            url=post.get("url", ""),
            applies=post.get("applies", ""),
            rationale=post.get("rationale", ""),
            evidence_name="" if upload is None else str(upload.name),
            evidence_data=None if upload is None else b"".join(upload.chunks()),
            attested_unclassified=post.get("attest") == "yes",
        )
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        return render(request, "core/size_status.html", context, status=refused.status)
    return redirect("size_status")
