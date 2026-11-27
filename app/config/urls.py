"""Top-level URLs."""

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.urls import URLPattern, URLResolver, include, path
from django.views.decorators.http import require_GET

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
    # Sign-in pages (B11a). app.core.signin.SignInPolicyMiddleware answers 404 for the
    # allauth pages BidSuite does not use.
    path("accounts/", include("allauth.urls")),
]
