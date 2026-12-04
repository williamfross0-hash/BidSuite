"""Reports pages (block B62c; design 7.9b, 11.2 Home and Bid, 11.2a).

/reports/ is the Reports page under Home: management reports for Users holding the Bid
Manager designation (403 for anyone else, AT-RP1). The one main action downloads the chosen
report as Excel or PDF; each download is a logged report_run.
/bids/<id>/reports/ is the bid's Reports page for anyone who can open the bid.
TODO(design): bid-team reports B1–B8 are later blocks; the page lists them as not built yet.
/reports/schedules/ and /reports/schedules/<id>/ (block B62d) are the schedule part of the
Reports page: a Bid Manager lists, adds, opens and turns on or off their own schedules (403
for anyone else, AT-RP1).
"""

import uuid

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating import reportdata, reports, reportschedules
from app.estimating.models import ReportSchedule
from app.estimating.pages import _open_bid, _signed_in_user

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


@require_http_methods(["GET"])
def reports_page(request: HttpRequest) -> HttpResponse:
    """Reports (Home): choose A1 or A3, its filters and Excel or PDF, then Download."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    if not reports.is_bid_manager(user):
        raise PermissionDenied("Management reports are for the Bid Manager designation (4A)")
    error = ""
    key = request.GET.get("report", "")
    if key:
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
    }
    return render(request, "estimating/reports.html", context, status=400 if error else 200)


@require_http_methods(["GET"])
def bid_reports_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The bid's Reports page (11.2 Bid): bid-team reports B1–B8 (later blocks)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    _, bid = opened
    return render(request, "estimating/bid_reports.html", {"bid": bid, "reports": BID_REPORTS})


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
