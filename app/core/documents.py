"""Bid file pages (design 4C). B13a: the upload page. B13b: the Documents page, checked
downloads singly and as one zip (app.core.downloads).

TODO(design): 4C "drag-and-drop on any bid page": no bid pages exist yet; this is a plain
upload form (B13a plan Q11). The Bid block adds drag-and-drop to its pages.
"""

from collections.abc import Callable

from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.core.downloads import (
    SIGNED_OUT,
    DownloadRefused,
    access_refusal,
    bid_documents,
    marking,
    send_file,
    send_zip,
)
from app.core.files import UploadRefused, bid_files_hook, store_upload
from app.core.library import newer_versions
from app.rules.categories import InformationCategory


@require_http_methods(["GET", "POST"])
def upload(request: HttpRequest, bid_ref: str) -> HttpResponse:
    """GET: the upload form. POST: store one file (file, category, attest_unclassified)."""
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    context: dict[str, object] = {
        "bid_ref": bid_ref,
        "categories": [c.value for c in InformationCategory],
    }
    if request.method == "GET":
        status = 200 if bid_files_hook().can_open(request.user, bid_ref) else 403
        return render(
            request, "core/upload.html", {**context, "refused": status == 403}, status=status
        )
    upload_file = request.FILES.get("file")
    if upload_file is None:
        return render(
            request, "core/upload.html", {**context, "error": "Choose a file."}, status=400
        )
    try:
        row = store_upload(
            request.user,
            bid_ref,
            upload_file,
            request.POST.getlist("category"),
            request.POST.get("attest_unclassified") == "yes",
        )
    except UploadRefused as refused:
        return render(
            request,
            "core/upload.html",
            {
                **context,
                "error": refused.reason,
                "gate_closed": refused.reason
                in ("the bid has no data state", "data approval missing or stale"),
            },
            status=refused.status,
        )
    return render(request, "core/upload.html", {**context, "stored": row}, status=201)


@require_http_methods(["GET"])
def documents(request: HttpRequest, bid_ref: str) -> HttpResponse:
    """The bid's Documents page: every revision with its date, CUI/FCI marking banners.

    Opening the page is not a download and is not logged (B13b plan Q8).
    """
    refusal = access_refusal(request.user, bid_ref)
    if refusal is not None and refusal[1] == SIGNED_OUT:
        return redirect_to_login(request.get_full_path())
    if refusal is not None:
        context = {"bid_ref": bid_ref, "refused": True}
        return render(request, "core/documents.html", context, status=refusal[1])
    rows = [(row, marking(row)) for row in bid_documents(bid_ref)]
    context = {
        "bid_ref": bid_ref,
        "rows": rows,
        "any_current": any(not row.superseded for row, _ in rows),
        "page_marking": sorted({c for _, marks in rows for c in marks}),
        "newer": newer_versions(bid_ref),  # B14: 4C "a notice offers the newer one"
    }
    return render(request, "core/documents.html", context)


def _sent_or_refused(
    request: HttpRequest, send: Callable[[], HttpResponseBase]
) -> HttpResponseBase:
    try:
        return send()
    except DownloadRefused as refused:
        if refused.status == SIGNED_OUT:
            return redirect_to_login(request.get_full_path())
        return HttpResponse(
            f"Download refused: {refused.reason}",
            status=refused.status,
            content_type="text/plain; charset=utf-8",
        )


@require_http_methods(["GET"])
def download(request: HttpRequest, bid_ref: str, file_id: str) -> HttpResponseBase:
    """One file revision, unchanged; logged allowed or refused (4C, AT-W2)."""
    return _sent_or_refused(request, lambda: send_file(request.user, bid_ref, int(file_id)))


@require_http_methods(["GET"])
def download_zip(request: HttpRequest, bid_ref: str) -> HttpResponseBase:
    """The current revision of every file as one zip; one download row (B13a plan Q12)."""
    return _sent_or_refused(request, lambda: send_zip(request.user, bid_ref))
