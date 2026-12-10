"""Upload takeoff workbook page and its two reports (design 8.7 steps 1 to 4; B39a).

    /bids/<bid_id>/takeoff/workbook/upload/                   GET, POST
    /bids/<bid_id>/takeoff/workbook/upload/<file_id>/<kind>/  GET  kind = errors | highlighted

- POST with a file stores it through the bid's Documents (app.core.files.store_upload: team
  check, data gate, malware scan, hash, kept as evidence, 8.7 "After import") and validates
  it; POST with file_id validates a current .xlsx already on the Documents page. confirm_bid
  = "yes" confirms a cross-bid import (8.7 step 1).
- The page lists errors and warnings with sheet, row and column. The error report (.xlsx)
  and the highlighted copy are worked out again from the stored file on each download (the
  same file gives the same findings); each download, allowed or refused, is logged.
- Only the bid team opens these pages (estimating.pages._open_bid).
"""

import hashlib
import uuid

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from app.core.audit import record_download
from app.core.files import UploadRefused, store_upload
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.estimating.rawdata import banner
from app.estimating.workbook import workbook_files
from app.exports.contracts import Sheet, WorkbookMeta
from app.exports.highlight import Mark, highlighted_copy
from app.exports.live import LiveBook
from app.exports.xlsx import write_live_workbook
from app.rules.categories import InformationCategory
from app.takeoff.download import XLSX
from app.takeoff.upload import UploadReport, file_bytes, validate

REPORT_HEADERS = ("Severity", "Sheet", "Cell", "Row", "Column", "Message")
KINDS = ("errors", "highlighted")


def error_report(bid: Bid, report: UploadReport, username: str) -> bytes:
    """8.7 step 4: the downloadable error report, one row per finding."""
    rows = tuple(
        (p.severity, p.sheet, p.cell, str(p.row or ""), str(p.column or ""), p.message)
        for p in report.problems
    )
    sheet = Sheet(key="upload-problems", name="Upload Problems", headers=REPORT_HEADERS,
                  rows=rows, read_only=frozenset(range(len(REPORT_HEADERS))))  # fmt: skip
    meta = WorkbookMeta(kind="takeoff-upload-report", bid_ref=str(bid.bid_id), bid_no=bid.bid_no,
                        version=None, exported_at=timezone.now(), exported_by=username)  # fmt: skip
    live = LiveBook(banner=banner(bid).upper(), filters=True,
                    meta=(("file_sha256", report.sha256),))  # fmt: skip
    return write_live_workbook(meta, (sheet,), live)


def highlighted(bid: Bid, report: UploadReport, data: bytes) -> bytes:
    marks = [Mark(p.sheet, p.row, p.column, f"{p.severity}: {p.message}") for p in report.problems]
    return highlighted_copy(data, marks, banner(bid))


def _context(bid: Bid, **extra: object) -> dict[str, object]:
    return {"bid": bid, "files": workbook_files(bid),
            "categories": [c.value for c in InformationCategory], **extra}  # fmt: skip


@require_http_methods(["GET", "POST"])
def upload_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    if request.method == "GET":
        return render(request, "takeoff/upload.html", _context(bid))
    confirm = request.POST.get("confirm_bid") == "yes"
    chosen = request.FILES.get("file")
    try:
        if chosen is not None:
            file_id = store_upload(
                user, str(bid.bid_id), chosen, request.POST.getlist("category"),
                request.POST.get("attest_unclassified") == "yes",
            ).file_id  # fmt: skip
        else:
            file_id = int(request.POST.get("file_id", ""))
        report = validate(bid, file_id, confirm_bid=confirm)
    except UploadRefused as refused:
        return render(request, "takeoff/upload.html", _context(bid, error=refused.reason),
                      status=refused.status)  # fmt: skip
    except ValueError as e:
        return render(request, "takeoff/upload.html", _context(bid, error=str(e)), status=400)
    status = 200 if report.ok else 422
    return render(request, "takeoff/upload.html",
                  _context(bid, report=report, confirm=confirm), status=status)  # fmt: skip


@require_GET
def upload_report(
    request: HttpRequest, bid_id: uuid.UUID, file_id: int, kind: str
) -> HttpResponseBase:
    """The error report or the highlighted copy of one uploaded file (8.7 step 4)."""
    if kind not in KINDS:
        raise Http404
    ref = f"workbook:takeoff-upload-{kind}:{bid_id}:{file_id}"
    try:
        opened = _open_bid(request, bid_id)
    except PermissionDenied:
        record_download(getattr(request.user, "pk", ""), ref, allowed=False, bid_id=str(bid_id),
                        detail={"reason": "not on the bid team"})  # fmt: skip
        raise
    if isinstance(opened, HttpResponse):
        record_download("", ref, allowed=False, bid_id=str(bid_id),
                        detail={"reason": "signed out"})  # fmt: skip
        return opened
    user, bid = opened
    try:
        row, data = file_bytes(bid, file_id)
    except ValueError:
        raise Http404 from None
    report = validate(bid, file_id, confirm_bid=request.GET.get("confirm_bid") == "yes")
    if kind == "errors":
        out, name = error_report(bid, report, user.username), f"Upload_Problems_{file_id}.xlsx"
    else:
        out, name = highlighted(bid, report, data), f"Highlighted_{file_id}.xlsx"
    detail = {"name": name, "sha256": hashlib.sha256(out).hexdigest(), "size": len(out),
              "source_sha256": row.sha256, "errors": len(report.errors())}  # fmt: skip
    record_download(user.pk, ref, allowed=True, bid_id=str(bid.bid_id), detail=detail)
    response = HttpResponse(out, content_type=XLSX)
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
