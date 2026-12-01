"""The estimate workbook page (design 7.9; block B26a).

    /bids/<bid_id>/workbook/           GET: download and import choices; POST: import
    /bids/<bid_id>/workbook/download/  the estimate workbook (.xlsx), T1–T12
    /bids/<bid_id>/raw-data/download/  Bid Raw Data (.xlsx, 7.9a; B26c1), export only

Only the bid's creator and team open these pages (B17b _open_bid). Every download,
allowed or refused, is one download-log row ("workbook:estimate:<bid>" or "rawdata:<bid>",
7.9a "the download is logged"); an import reads a
workbook already uploaded to the bid's Documents (scanned and logged there, 4C) and saves
through the grids, so every saved row is change-logged.
"""

import uuid
from collections.abc import Callable

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_http_methods

from app.core.audit import record_download
from app.estimating import rawdata
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.estimating.workbook import (
    ImportRefused,
    ImportReport,
    export_workbook,
    file_name,
    import_workbook,
    workbook_files,
)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _page(
    request: HttpRequest,
    bid: Bid,
    report: ImportReport | None = None,
    errors: list[str] | None = None,
    status: int = 200,
) -> HttpResponse:
    context = {"bid": bid, "files": workbook_files(bid), "report": report, "errors": errors}
    return render(request, "estimating/workbook.html", context, status=status)


@require_http_methods(["GET", "POST"])
def workbook_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    if request.method == "GET":
        return _page(request, bid)
    text = request.POST.get("file", "")
    if not text.isdecimal():
        return _page(request, bid, errors=["choose an uploaded .xlsx file"], status=400)
    try:
        report = import_workbook(bid, int(text), by=user)
    except ImportRefused as exc:
        return _page(request, bid, exc.report, exc.report.errors(), status=400)
    return _page(request, bid, report)


@require_GET
def workbook_download(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponseBase:
    return _download(request, bid_id, f"workbook:estimate:{bid_id}", file_name, export_workbook)


@require_GET
def raw_data_download(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponseBase:
    """7.9a: any User who can see the bid, in any status; generated on demand."""
    return _download(
        request, bid_id, f"rawdata:{bid_id}", rawdata.file_name, rawdata.export_raw_data
    )


def _download(
    request: HttpRequest,
    bid_id: uuid.UUID,
    file_ref: str,
    name_of: Callable[[Bid], str],
    export: Callable[[Bid, str], bytes],
) -> HttpResponseBase:
    try:
        opened = _open_bid(request, bid_id)
    except PermissionDenied:
        record_download(getattr(request.user, "pk", ""), file_ref, allowed=False,
                        bid_id=str(bid_id), detail={"reason": "not on the bid team"})  # fmt: skip
        raise
    if isinstance(opened, HttpResponse):
        record_download("", file_ref, allowed=False, bid_id=str(bid_id),
                        detail={"reason": "signed out"})  # fmt: skip
        return opened
    user, bid = opened
    name = name_of(bid)
    data = export(bid, user.username)
    record_download(user.pk, file_ref, allowed=True, bid_id=str(bid.bid_id), detail={"name": name})
    response = HttpResponse(data, content_type=XLSX)
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
