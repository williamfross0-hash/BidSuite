"""Administration pages (design 4A, System row)."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from app.core import thresholds, timing
from app.core.access import administrator_required


@require_GET
@administrator_required
def administration(request: HttpRequest) -> HttpResponse:
    """Administration landing page. Its sections are built by later core blocks.

    B15c1: shows the instance mode and the blocking setup tasks (4D.3, AT-C13). B15c6a: the
    setup tasks are the company-side missing inputs, each with a link (4D.3 group (4))."""
    context = {"mode": thresholds.instance_mode(), "missing": timing.missing_inputs()}
    return render(request, "core/administration.html", context)
