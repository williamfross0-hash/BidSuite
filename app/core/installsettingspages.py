"""Administration -> Install settings (design 4B, 4A System rights "company settings (4B)",
"email settings", "backups and restore"; B15d2).

Administrators only. GET shows each answer in effect today and every version; POST saves one
section (ERP export, Email, Backups or Accounts) with a reason.
"""

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import installsettings as inst
from app.core.access import administrator_required
from app.core.companysettings import SettingRefused
from app.core.models import BackupSchedule, ErpFormat, InstallSettingKey, SmtpSecurity


def _shown(key: str, value: str) -> str:
    """What the history shows: a sealed secret is never shown, only whether it was set."""
    if key in inst.SECRET_KEYS:
        return "set (hidden)" if value else ""
    return value


def _histories() -> list[tuple[str, list[tuple[object, str]]]]:
    return [
        (key.label, [(v, _shown(key, v.value)) for v in inst.history(key)])
        for key in InstallSettingKey
    ]


def _context() -> dict[str, object]:
    return {
        "erp": inst.erp_format(),
        "template_needed": inst.erp_format() == ErpFormat.ACCOUNTING,
        "erp_choices": ErpFormat.values,
        "email": inst.email_settings(),
        "backup": inst.backup_settings(),
        "schedule_choices": BackupSchedule.values,
        "security_choices": SmtpSecurity.choices,
        "histories": _histories(),
        "time_zone": settings.TIME_ZONE,
        "flag_days": inst.current(InstallSettingKey.ACCOUNT_FLAG_DAYS),
        "mfa_waiver_on": inst.current(InstallSettingKey.TEST_MFA_WAIVER) == "On",
    }


@require_http_methods(["GET", "POST"])
@administrator_required
def install_settings_page(request: HttpRequest) -> HttpResponse:
    context = _context()
    if request.method == "GET":
        return render(request, "core/install_settings.html", context)
    post = request.POST
    reason = post.get("reason", "")
    try:
        section = post.get("section", "")
        if section == "erp":
            inst.save_erp(request.user, post.get("erp", ""), reason)
        elif section == "email":
            inst.save_email(
                request.user,
                post.get("server", ""),
                post.get("port", ""),
                post.get("address", ""),
                reason,
                security=post.get("security", ""),
                username=post.get("username", ""),
                password=post.get("password", ""),
                clear_password=post.get("clear_password") == "on",
            )
        elif section == "test":
            result = inst.send_test_email(request.user, post.get("to", ""))
            context = _context()
            context["test_result"] = result
            return render(request, "core/install_settings.html", context)
        elif section == "accounts":
            inst.save_account_flag(request.user, post.get("flag_days", ""), reason)
        elif section == "mfa_waiver":
            inst.save_mfa_waiver(request.user, post.get("waiver") == "on", reason)
        elif section == "backup":
            inst.save_backup(
                request.user,
                post.get("schedule", ""),
                post.get("location", ""),
                reason,
                at=post.get("at", ""),
            )
        else:
            raise SettingRefused("unknown section")
    except SettingRefused as refused:
        entered = post.dict()
        entered.pop("password", None)  # never echoed back
        context["error"], context["entered"] = refused.reason, entered
        return render(request, "core/install_settings.html", context, status=refused.status)
    return redirect("install_settings")
