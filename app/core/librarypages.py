"""Master Library pages (design 4C; B14 plan Q6, Q7): browse (any signed-in account,
read-only, no master download), Copy into this bid (bid team), Administrator publish.
"""

from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.access import administrator_required
from app.core.downloads import SIGNED_OUT, access_refusal
from app.core.library import LibraryRefused, copy_into_bid, library_listing, publish_version
from app.core.models import LibraryFolder


@require_http_methods(["GET"])
def browse(request: HttpRequest) -> HttpResponse:
    """The read-only Master Library."""
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    return render(request, "core/library.html", {"folders": library_listing()})


@require_http_methods(["GET"])
def bid_library(request: HttpRequest, bid_ref: str) -> HttpResponse:
    """The Master Library with a Copy into this bid button on each master."""
    refusal = access_refusal(request.user, bid_ref)
    if refusal is not None and refusal[1] == SIGNED_OUT:
        return redirect_to_login(request.get_full_path())
    if refusal is not None:
        context = {"bid_ref": bid_ref, "refused": True}
        return render(request, "core/library.html", context, status=refusal[1])
    context = {"bid_ref": bid_ref, "folders": library_listing()}
    return render(request, "core/library.html", context)


@require_http_methods(["POST"])
def copy(request: HttpRequest, bid_ref: str, entry_id: str) -> HttpResponse:
    """Copy the latest version into the bid, then show the bid's Documents page."""
    try:
        copy_into_bid(request.user, bid_ref, int(entry_id))
    except LibraryRefused as refused:
        if refused.status == SIGNED_OUT:
            return redirect_to_login(request.get_full_path())
        return HttpResponse(
            f"Copy refused: {refused.reason}",
            status=refused.status,
            content_type="text/plain; charset=utf-8",
        )
    return redirect("bid_documents", bid_ref=bid_ref)


@require_http_methods(["GET", "POST"])
@administrator_required
def publish(request: HttpRequest) -> HttpResponse:
    """GET: the publish form. POST: publish the file as the master's next version."""
    context: dict[str, object] = {"folders": LibraryFolder.values}
    if request.method == "GET":
        return render(request, "core/library_publish.html", context)
    upload = request.FILES.get("file")
    if upload is None:
        context["error"] = "Choose a file."
        return render(request, "core/library_publish.html", context, status=400)
    try:
        version = publish_version(
            request.user,
            request.POST.get("folder", ""),
            upload,
            request.POST.get("attest_unclassified") == "yes",
        )
    except LibraryRefused as refused:
        context["error"] = refused.reason
        return render(request, "core/library_publish.html", context, status=refused.status)
    context["published"] = version
    return render(request, "core/library_publish.html", context, status=201)
