"""Administration pages (design 4A, System row)."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from app.core.access import administrator_required


@require_GET
@administrator_required
def administration(request: HttpRequest) -> HttpResponse:
    """Administration landing page. Its sections are built by later core blocks."""
    return render(request, "core/administration.html")
