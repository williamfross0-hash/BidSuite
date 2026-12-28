"""Administration -> Company settings: Licences and Registration (4D.3).

B15c4a. Administrators only (no second approval, plan Q7). Each page shows what is in effect
today and every version; its form saves a new version. Logic, validation and logging live in
app.core.licences. A blank value reads Unknown, never zero or a guess (Appendix B B.3).
"""

from datetime import date

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from app.core import licences as lc
from app.core.access import administrator_required
from app.core.companysettings import SettingRefused, business_unit_choices
from app.core.models import LicenseVersion, RegistrationVersion


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise SettingRefused("Effective from: enter a date as YYYY-MM-DD") from None


def _licence_version(v: LicenseVersion) -> tuple[LicenseVersion, str]:
    return v, lc.date_text(getattr(v, "expires"))  # noqa: B009


@require_http_methods(["GET", "POST"])
@administrator_required
def licences_page(request: HttpRequest) -> HttpResponse:
    today = timezone.localdate()
    state = lc.licence_state()
    rows = [(r, lc.date_text(r.expires), r.expired(today)) for r in state.rows]
    versions = LicenseVersion.objects.order_by("license_id", "-effective_from", "-version_id")
    context: dict[str, object] = {
        "today": today,
        "state": state,
        "rows": rows,
        "versions": [_licence_version(v) for v in versions],
    }
    if request.method == "GET":
        return render(request, "core/licences.html", context)
    post = request.POST
    try:
        lc.save_licence(
            request.user,
            post.get("license_id", "") or None,
            _date(post.get("effective_from", "")),
            post.get("state", ""),
            post.get("license_type", ""),
            post.get("number", ""),
            post.get("holder", ""),
            post.get("expires", ""),
            post.get("reason", ""),
        )
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        return render(request, "core/licences.html", context, status=refused.status)
    return redirect("licences")


def _registration_version(v: RegistrationVersion) -> tuple[RegistrationVersion, str, str]:
    sam, checked = (getattr(v, f) for f in ("sam_expires", "last_checked"))
    return v, lc.date_text(sam), lc.date_text(checked)


def _entered(r: lc.Registration) -> dict[str, str]:
    sam, checked = r.sam_expires.value, r.last_checked.value
    return {
        "unit": r.unit,
        "legal_name": r.legal_name or "",
        "uei": r.uei or "",
        "cage": r.cage or "",
        "sam_expires": sam.isoformat() if sam else "",
        "last_checked": checked.isoformat() if checked else "",
    }


@require_http_methods(["GET", "POST"])
@administrator_required
def registration_page(request: HttpRequest) -> HttpResponse:
    today = timezone.localdate()
    rows = [
        (r, lc.date_text(r.sam_expires), lc.date_text(r.last_checked), r.sam_expired(today))
        for r in lc.registrations()
    ]
    versions = RegistrationVersion.objects.order_by("unit_id", "-effective_from")
    context: dict[str, object] = {
        "today": today,
        "rows": rows,
        "versions": [_registration_version(v) for v in versions],
        "units": business_unit_choices(),
        "contact": [(name, words, "") for name, words in lc.CONTACT_FIELDS.items()],
    }
    if request.method == "GET":
        # B156: a new version replaces every value, so it starts from the current ones: the only
        # unit's, or the unit picked with "Change".
        current = [r for r, *_ in rows if len(rows) == 1 or r.unit == request.GET.get("unit")]
        if current:
            context["entered"] = _entered(current[0])
            context["contact"] = [
                (name, words, current[0].contact(name)) for name, words in lc.CONTACT_FIELDS.items()
            ]
        return render(request, "core/registration.html", context)
    post = request.POST
    try:
        lc.save_registration(
            request.user,
            post.get("unit", ""),
            _date(post.get("effective_from", "")),
            post.get("legal_name", ""),
            post.get("uei", ""),
            post.get("cage", ""),
            post.get("sam_expires", ""),
            post.get("last_checked", ""),
            post.get("reason", ""),
            {name: post.get(name, "") for name in lc.CONTACT_FIELDS},
        )
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        context["contact"] = [(n, w, post.get(n, "")) for n, w in lc.CONTACT_FIELDS.items()]
        return render(request, "core/registration.html", context, status=refused.status)
    return redirect("registration")
