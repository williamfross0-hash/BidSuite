"""Top-level URLs."""

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.urls import URLPattern, URLResolver, include, path, re_path
from django.views.decorators.http import require_GET

from app.core.documents import documents, download, download_zip, upload
from app.core.export import audit_export
from app.core.views import administration


@transaction.non_atomic_requests  # B12: no database transaction (needs no database)
@require_GET
def healthz(request: HttpRequest) -> HttpResponse:
    """Liveness check for the proxy and the installer; needs no sign-in, returns no data."""
    return HttpResponse("ok", content_type="text/plain")


urlpatterns: list[URLPattern | URLResolver] = [
    path("healthz", healthz, name="healthz"),
    path("administration/", administration, name="administration"),
    path("administration/audit/export/", audit_export, name="audit_export"),  # B12b
    # B13a: upload to a bid (4C). The pattern matches app.core.files.BID_REF.
    re_path(
        r"^bids/(?P<bid_ref>[A-Za-z0-9][A-Za-z0-9._-]{0,63})/files/upload/$",
        upload,
        name="bid_file_upload",
    ),
    # B13b: Documents page, checked downloads, zip (4C "Downloads", AT-W2).
    re_path(
        r"^bids/(?P<bid_ref>[A-Za-z0-9][A-Za-z0-9._-]{0,63})/documents/$",
        documents,
        name="bid_documents",
    ),
    re_path(
        r"^bids/(?P<bid_ref>[A-Za-z0-9][A-Za-z0-9._-]{0,63})/documents/zip/$",
        download_zip,
        name="bid_documents_zip",
    ),
    re_path(
        r"^bids/(?P<bid_ref>[A-Za-z0-9][A-Za-z0-9._-]{0,63})/files/(?P<file_id>[0-9]{1,18})/$",
        download,
        name="bid_file_download",
    ),
    # Sign-in pages (B11a). app.core.signin.SignInPolicyMiddleware answers 404 for the
    # allauth pages BidSuite does not use.
    path("accounts/", include("allauth.urls")),
    path("", include("app.estimating.urls")),  # B17b: bid-start wizard and bid pages
    path("", include("app.ai.urls")),  # B28b: AI offers, task buttons and the Review panel
    path("", include("app.core.urls")),  # B14: Master Library (B14 plan Q2)
    path("", include("app.forms.urls")),  # B31c: the bid's Forms page (7.10)
    path("", include("app.servicequote.urls")),  # B33c1: service-quote pages (7.11)
    path("", include("app.takeoff.urls")),  # B35a: takeoff measurements (8.1 step 6)
    path("", include("app.purchasing.urls")),  # B91a: purchasing pages (Section 9)
]
