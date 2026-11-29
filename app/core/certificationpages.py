"""Administration -> Company settings: Socioeconomic certifications (4D.3 group (2); B15c5a).

Administrators only (no second approval, plan Q8). The page shows the certifications in
effect today with their state (an expired certification fails; expiry Unknown = Unknown) and
every version; its one form records a certification or a new version of one, with an
optional evidence file. Logic, validation and logging live in app.core.certifications.
A blank value reads Unknown, never zero or a guess (Appendix B B.3).
"""

from datetime import date

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from app.core import certifications as certs
from app.core.access import administrator_required
from app.core.companysettings import SettingRefused
from app.core.licences import date_text
from app.core.models import CertificationType, CertificationVersion


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise SettingRefused("Effective from: enter a date as YYYY-MM-DD") from None


def _version(v: CertificationVersion) -> tuple[CertificationVersion, str, str]:
    return v, date_text(getattr(v, "issued")), date_text(getattr(v, "expires"))  # noqa: B009


@require_http_methods(["GET", "POST"])
@administrator_required
def certifications_page(request: HttpRequest) -> HttpResponse:
    today = timezone.localdate()
    state = certs.certification_state()
    context: dict[str, object] = {
        "today": today,
        "summary": state.describe(),
        "rows": [
            (r, r.state(today), date_text(r.issued), date_text(r.expires)) for r in state.rows
        ],
        "versions": [_version(v) for v in certs.history()],
        "types": [t for t in CertificationType.values if t != CertificationType.UNKNOWN],
    }
    if request.method == "GET":
        return render(request, "core/certifications.html", context)
    post, upload = request.POST, request.FILES.get("evidence")
    try:
        certs.save_certification(
            request.user,
            post.get("certification_id", "") or None,
            _date(post.get("effective_from", "")),
            post.get("cert_type", ""),
            post.get("type_name", ""),
            post.get("certifying_body", ""),
            post.get("number", ""),
            post.get("issued", ""),
            post.get("expires", ""),
            post.get("reason", ""),
            evidence_name="" if upload is None else str(upload.name),
            evidence_data=None if upload is None else b"".join(upload.chunks()),
            attested_unclassified=post.get("attest") == "yes",
        )
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        return render(request, "core/certifications.html", context, status=refused.status)
    return redirect("certifications")
