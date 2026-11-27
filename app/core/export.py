"""Audit export (B12b; design 11.1 Audit "exportable, not deletable by Administrators").

GET /administration/audit/export/?log=change|audit|download&from=YYYY-MM-DD&to=YYYY-MM-DD

Administrators only. One CSV per log, every column of that table, oldest row first. Both
dates are inclusive whole days in UTC (settings TIME_ZONE; a company time zone is not
designed). The change log is filtered on timestamp, the other two logs on at. Each export
is logged with record_download() before the response is returned, and every refused
attempt (signed out, not an Administrator, bad parameters) is logged as a refused download.
A cell starting with = + - @ tab or carriage return gets a leading ' so a spreadsheet does
not run it as a formula (B12 plan, design owner 2026-11-27).
"""

import csv
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from django.contrib.auth.views import redirect_to_login
from django.db import models
from django.db.models import Max
from django.http import (
    HttpRequest,
    HttpResponseBadRequest,
    HttpResponseForbidden,
    StreamingHttpResponse,
)
from django.http.response import HttpResponseBase
from django.views.decorators.http import require_GET

from app.core.access import is_administrator, person_id
from app.core.audit import record_download
from app.core.models import AuditEvent, ChangeLog, DownloadLog

LOGS: dict[str, tuple[type[models.Model], str]] = {
    "change": (ChangeLog, "timestamp"),
    "audit": (AuditEvent, "at"),
    "download": (DownloadLog, "at"),
}
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


class _Echo:
    def write(self, value: str) -> str:
        return value


def safe_cell(value: Any) -> str:
    """One CSV cell: None is empty, JSON as JSON text, times in ISO form, formulas quoted."""
    if value is None:
        text = ""
    elif isinstance(value, (dict, list)):
        text = json.dumps(value, sort_keys=True)
    elif isinstance(value, datetime):
        text = value.isoformat()
    else:
        text = str(value)
    return "'" + text if text.startswith(FORMULA_START) else text


def _day(raw: str | None) -> date | None:
    try:
        return date.fromisoformat(raw or "")
    except ValueError:
        return None


def _rows(model: type[models.Model], queryset: Any) -> Iterator[str]:
    columns = [f.attname for f in model._meta.concrete_fields]
    writer = csv.writer(_Echo())
    yield writer.writerow(columns)
    for row in queryset.values_list(*columns).iterator(chunk_size=2000):
        yield writer.writerow([safe_cell(v) for v in row])


@require_GET
def audit_export(request: HttpRequest) -> HttpResponseBase:
    """Stream one log as CSV for a date range (Administrators only)."""
    log = request.GET.get("log", "")
    start, end = _day(request.GET.get("from")), _day(request.GET.get("to"))
    file_ref = f"audit-export:{log}:{request.GET.get('from', '')}..{request.GET.get('to', '')}"
    signed_in = request.user.is_authenticated
    person = person_id(request.user) if signed_in else ""  # type: ignore[arg-type]

    def refuse(reason: str) -> None:
        record_download(person, file_ref, allowed=False, detail={"reason": reason})

    if not signed_in:
        refuse("signed out")
        return redirect_to_login(request.get_full_path())
    if not is_administrator(request.user):
        refuse("not an Administrator")
        return HttpResponseForbidden("Administrators only")
    if log not in LOGS or start is None or end is None or start > end:
        refuse("bad parameters")
        return HttpResponseBadRequest(
            "log must be change, audit or download; from and to are YYYY-MM-DD, from <= to"
        )
    model, field = LOGS[log]
    queryset = model._default_manager.filter(
        **{
            f"{field}__gte": datetime.combine(start, time.min, tzinfo=UTC),
            f"{field}__lt": datetime.combine(end + timedelta(days=1), time.min, tzinfo=UTC),
        }
    )
    # Rows up to now only: the export's own download row is never in its own file.
    last = queryset.aggregate(last=Max("pk"))["last"] or 0
    queryset = queryset.filter(pk__lte=last).order_by(field, "pk")
    record_download(
        person,
        file_ref,
        allowed=True,
        detail={
            "log": log,
            "from": start.isoformat(),
            "to": end.isoformat(),
            "rows": queryset.count(),
        },
    )
    response = StreamingHttpResponse(_rows(model, queryset), content_type="text/csv; charset=utf-8")
    name = f"bidsuite-{log}-log-{start.isoformat()}-to-{end.isoformat()}.csv"
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response
