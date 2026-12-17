"""Administration -> System and Administration -> Backups (design 4.3, 4.4, 4A; B15d1).

Administrators only: 4A lists "backups and restore" and "versions and updates" among the
Administrator's System rights. Both pages are read-only; backups and restores run on the
host (B06a).
"""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from app.core import backupschedule, system
from app.core.access import administrator_required


@require_GET
@administrator_required
def system_page(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "core/system.html",
        {
            "components": system.component_versions(),
            "host": system.host_answers(),
            "host_note": system.HOST_NOTE,
            "versions_cmd": system.VERSIONS_CMD,
        },
    )


@require_GET
@administrator_required
def backups_page(request: HttpRequest) -> HttpResponse:
    context = {"facts": system.backup_facts(), "recent": backupschedule.recent()}
    return render(request, "core/backups.html", context)
