"""Bid file pages (design 4C). B13a: the upload page; B13b adds the Documents page,
checked downloads and the zip.

TODO(design): 4C "drag-and-drop on any bid page": no bid pages exist yet; this is a plain
upload form (B13a plan Q11). The Bid block adds drag-and-drop to its pages.
"""

from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.core.files import UploadRefused, bid_files_hook, store_upload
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
            request, "core/upload.html", {**context, "error": refused.reason}, status=refused.status
        )
    return render(request, "core/upload.html", {**context, "stored": row}, status=201)
