"""Reports pages (block B62c; design 7.9b, 11.2 Home and Bid, 11.2a).

/reports/ is the Reports page under Home: management reports for Users holding the Bid
Manager designation (403 for anyone else, AT-RP1). The one main action downloads the chosen
report as Excel or PDF; each download is a logged report_run.
/bids/<id>/reports/ is the bid's Reports page for anyone who can open the bid.
TODO(design): bid-team reports B1–B8 are later blocks; the page lists them as not built yet.
Report schedules (7.9b "Scheduling and email") are B62d.
"""

import uuid

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.estimating import reportdata, reports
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
