"""Reports pages (block B62c; design 7.9b, 11.2 Home and Bid, 11.2a).

/reports/ is the Reports page under Home: management reports for Users holding the Bid
Manager designation (403 for anyone else, AT-RP1). The one main action downloads the chosen
report as Excel or PDF; each download is a logged report_run.
/bids/<id>/reports/ is the bid's Reports page for anyone who can open the bid.
B3 and B8 since B63d1 (B8 as a zip); B4–B6 since B63d2; B7 Award handoff pack and the 7.12
schedule of values since B49c (both refused until the award setup allows them).
/reports/schedules/ and /reports/schedules/<id>/ (block B62d) are the schedule part of the
Reports page: a Bid Manager lists, adds, opens and turns on or off their own schedules (403
for anyone else, AT-RP1).
"""

import uuid
from datetime import date

from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating import (
    addendareport,
    bidreports,
    bondingreport,
    companyrecords,
    costhistory,
    coverage,
    handoff,
    laborreport,
    recordpack,
    reportdata,
    reports,
    reportschedules,
    sov,
    winloss,
)
from app.estimating.models import Bid, BidVersion, ReportSchedule
from app.estimating.pages import _open_bid, _signed_in_user

# B1, B2, A2 (B63c); B3, B8 (B63d1); B4, B5, B6 (B63d2); B7 and the schedule of values (B49c)
REGISTERS = (
    bidreports,
    winloss,
    coverage,
    recordpack,
    addendareport,
    laborreport,
    handoff,
    sov,
    costhistory,
    bondingreport,  # B70c: A4 (A5 registers in PurchasingConfig.ready)
)

BID_REPORTS = (
    ("B1", "Bid summary"),
    ("B2", "Version comparison"),
    ("B3", "Quote coverage and outreach log"),
    ("B4", "Addenda impact"),
    ("B5", "Labor hours"),
    ("B6", "Long-lead and owner-furnished items"),
    ("B7", "Award handoff pack"),
    ("B8", "Bid record pack"),
)


@require_http_methods(["GET", "POST"])
def reports_page(request: HttpRequest) -> HttpResponse:
    """Reports (Home): choose a report, its filters and Excel or PDF, then Download. B70c: a
    POST enters the backlog figure with its as-of date (7.9b A4)."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    if not reports.is_bid_manager(user):
        raise PermissionDenied("Management reports are for the Bid Manager designation (4A)")
    error = saved = ""
    key = request.GET.get("report", "")
    if request.method == "POST":
        p = request.POST
        try:
            as_of = date.fromisoformat(p.get("as_of", "").strip())
        except ValueError:
            error = "Backlog as-of date: enter a date, for example 2027-01-31."
        else:
            try:
                companyrecords.record_backlog(user, p.get("amount", ""), as_of, p.get("reason", ""))
            except companyrecords.RecordRefused as refused:
                error = str(refused)
            else:
                saved = "Backlog saved."
    elif key:
        try:
            _, data, name = reports.run(user, key, request.GET.get("format", ""), request.GET)
        except reports.ReportRefused as refused:
            error = str(refused)
        else:
            fmt = name.rsplit(".", 1)[1]
            response = HttpResponse(data, content_type=reports.CONTENT_TYPES[fmt])
            response["Content-Disposition"] = f'attachment; filename="{name}"'
            return response
    context = {
        "reports": list(reports.REPORTS.values()),
        "windows": reportdata.WINDOWS,
        "formats": reports.FORMATS,
        "error": error,
        "chosen": key,
        "saved": saved,
        "backlog": companyrecords.backlog(),
        # B82c1: the page teaches when empty (11.2a); practice bids are never reported.
        "no_bids": not Bid.objects.filter(is_practice=False).exists(),
    }
    return render(request, "estimating/reports.html", context, status=400 if error else 200)


@require_http_methods(["GET"])
def bid_reports_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponseBase:
    """The bid's Reports page (11.2 Bid, 7.9b): B1–B6 as Excel or PDF and B8 as a zip for
    anyone who can open the bid; B7 and the schedule of values (B49c) the same way."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error, key = "", request.GET.get("report", "")
    fmt = request.GET.get("format", "")
    if key == recordpack.KEY and fmt == "zip":
        try:
            _, handle, name = recordpack.run_pack(user, bid)
        except reports.ReportRefused as refused:
            error = str(refused)
        else:
            return FileResponse(
                handle, as_attachment=True, filename=name, content_type="application/zip"
            )
    elif key:
        try:
            _, data, name = reports.run_bid(user, bid, key, fmt, request.GET)
        except reports.ReportRefused as refused:
            error = str(refused)
        else:
            fmt = name.rsplit(".", 1)[1]
            response = HttpResponse(data, content_type=reports.CONTENT_TYPES[fmt])
            response["Content-Disposition"] = f'attachment; filename="{name}"'
            return response
    context = {
        "bid": bid,
        "built": list(reports.BID_REPORTS.values()),
        "later": [(c, n) for c, n in BID_REPORTS if c not in reports.BID_REPORTS],
        "versions": BidVersion.objects.filter(bid=bid).order_by("-seq"),
        "formats": reports.FILE_TYPES,
        "error": error,
        "chosen": key,
    }
    return render(request, "estimating/bid_reports.html", context, status=400 if error else 200)


def _manager(request: HttpRequest) -> User | HttpResponse:
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    if not reports.is_bid_manager(user):
        raise PermissionDenied("Report schedules are for the Bid Manager designation (4A)")
    return user


def _shown(s: ReportSchedule) -> dict[str, object]:
    return {
        "s": s,
        "report": reports.REPORTS[s.report].name if s.report in reports.REPORTS else s.report,
        "format": reportschedules.FORMAT_WORDS[s.format],
        "frequency": reportschedules.FREQUENCY_WORDS[s.frequency],
        "recipients": ", ".join(u.get_username() for u in s.recipients.order_by("username")),
    }


@require_http_methods(["GET", "POST"])
def schedules_page(request: HttpRequest) -> HttpResponse:
    """Report schedules (Home · Reports): your schedules, and Save schedule (7.9b)."""
    user = _manager(request)
    if isinstance(user, HttpResponse):
        return user
    error = ""
    if request.method == "POST":
        p = request.POST
        try:
            made = reportschedules.create(
                user,
                report=p.get("report", ""),
                filters=p,
                fmt=p.get("format", ""),
                frequency=p.get("frequency", ""),
                at=p.get("time", ""),
                time_zone=p.get("time_zone", "").strip(),
                recipients=p.get("recipients", "").replace(",", "\n").splitlines(),
                active=p.get("active") == "on",
            )
        except reportschedules.ScheduleRefused as refused:
            error = str(refused)
        else:
            return redirect("report_schedule", schedule_id=made.schedule_id)
    context = {
        "schedules": [_shown(s) for s in reportschedules.schedules_for(user)],
        "reports": list(reports.REPORTS.values()),
        "windows": reportdata.WINDOWS,
        "formats": reportschedules.FORMAT_WORDS,
        "frequencies": reportschedules.FREQUENCY_WORDS,
        "no_email": reportschedules._no_smtp(),
        "error": error,
    }
    return render(
        request, "estimating/report_schedules.html", context, status=400 if error else 200
    )


@require_http_methods(["GET", "POST"])
def schedule_page(request: HttpRequest, schedule_id: uuid.UUID) -> HttpResponse:
    """One report schedule: what it sends, its runs, and Turn on / Turn off."""
    user = _manager(request)
    if isinstance(user, HttpResponse):
        return user
    schedule = reportschedules.get(user, str(schedule_id))
    if schedule is None:
        raise Http404("No such schedule of yours")
    error = ""
    if request.method == "POST":
        try:
            reportschedules.set_active(user, schedule, request.POST.get("active") == "on")
        except reportschedules.ScheduleRefused as refused:
            error = str(refused)
        else:
            return redirect("report_schedule", schedule_id=schedule.schedule_id)
    runs = schedule.runs.select_related("user").order_by("-at")[:50]
    context = {**_shown(schedule), "runs": runs, "error": error}
    return render(request, "estimating/report_schedule.html", context, status=400 if error else 200)
