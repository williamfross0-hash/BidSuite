"""Bid file pages (design 4C). B13a: the upload page. B13b: the Documents page, checked
downloads singly and as one zip (app.core.downloads).

B132: several files at once, dropped on the file box or chosen, on the Upload page and on
Documents; the form says so when uploads are closed (BS-014).
TODO(design): 4C "drag-and-drop on any bid page": built on these two pages only.
"""

from collections.abc import Callable

from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.core.access import DbRoleTable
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
from app.core.models import BidFile
from app.rules.categories import InformationCategory
from app.rules.datagate import check_upload


def uploads_closed(bid_ref: str) -> bool:
    """No upload is allowed yet: the bid's data approval is missing or stale (5.5, BS-014).
    store_upload() checks it again for every file."""
    hook = bid_files_hook()
    state = hook.data_state(bid_ref)
    if state is None:
        return True
    return not check_upload(state, hook.approval(bid_ref), DbRoleTable()).allowed


def _form(bid_ref: str) -> dict[str, object]:
    """What the upload form needs, on this page and on Documents (B132)."""
    return {
        "bid_ref": bid_ref,
        "categories": [c.value for c in InformationCategory],
        "uploads_closed": uploads_closed(bid_ref),
    }


@require_http_methods(["GET", "POST"])
def upload(request: HttpRequest, bid_ref: str) -> HttpResponse:
    """GET: the upload form. POST: store each file (file, category, attest_unclassified).

    B132: several files at once; the categories and the attestation cover them all, and each
    is checked, scanned and logged by itself, so one refused file does not stop the others.
    """
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    page = "core/upload.html"
    if request.method == "GET":
        if not bid_files_hook().can_open(request.user, bid_ref):
            return render(request, page, {"bid_ref": bid_ref, "refused": True}, status=403)
        return render(request, page, _form(bid_ref))
    stored: list[BidFile] = []
    failed: list[tuple[str, str]] = []
    status = 400
    for upload_file in request.FILES.getlist("file"):
        try:
            stored.append(
                store_upload(
                    request.user,
                    bid_ref,
                    upload_file,
                    request.POST.getlist("category"),
                    request.POST.get("attest_unclassified") == "yes",
                )
            )
        except UploadRefused as refused:
            status = refused.status if not failed else status
            failed.append((upload_file.name or "", refused.reason))
    if not bid_files_hook().can_open(request.user, bid_ref):
        context: dict[str, object] = {"bid_ref": bid_ref, "refused": True}
        return render(request, page, context, status=status if failed else 403)
    context = {**_form(bid_ref), "stored": stored, "failed": failed}
    if not stored and not failed:
        context["error"] = "Choose a file."
    return render(request, page, context, status=201 if stored else status)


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
        **_form(bid_ref),  # B132: files are added on this page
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
