"""Top-level URLs."""

from django.http import HttpRequest, HttpResponse
from django.urls import URLPattern, path
from django.views.decorators.http import require_GET

from app.core.views import administration


@require_GET
def healthz(request: HttpRequest) -> HttpResponse:
    """Liveness check for the proxy and the installer; needs no sign-in, returns no data."""
    return HttpResponse("ok", content_type="text/plain")


urlpatterns: list[URLPattern] = [
    path("healthz", healthz, name="healthz"),
    path("administration/", administration, name="administration"),
]
