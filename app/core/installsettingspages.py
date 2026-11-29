"""Administration -> Install settings (design 4B, 4A System rights "company settings (4B)",
"email settings", "backups and restore"; B15d2).

Administrators only. GET shows each answer in effect today and every version; POST saves one
section (ERP export, Email or Backups) with a reason.
"""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import installsettings as inst
from app.core.access import administrator_required
from app.core.companysettings import SettingRefused
from app.core.models import BackupSchedule, ErpFormat, InstallSettingKey


def _context() -> dict[str, object]:
    return {
        "erp": inst.erp_format(),
        "template_needed": inst.erp_format() == ErpFormat.ACCOUNTING,
        "erp_choices": ErpFormat.values,
        "email": inst.email_settings(),
        "backup": inst.backup_settings(),
        "schedule_choices": BackupSchedule.values,
        "histories": [(key.label, inst.history(key)) for key in InstallSettingKey],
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
            )
        elif section == "backup":
            inst.save_backup(
                request.user, post.get("schedule", ""), post.get("location", ""), reason
            )
        else:
            raise SettingRefused("unknown section")
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        return render(request, "core/install_settings.html", context, status=refused.status)
    return redirect("install_settings")
