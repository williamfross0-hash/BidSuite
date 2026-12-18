"""The Qualification requirements page (9.7 company setting; block B104).

/administration/company/qualification-requirements/ (purchasing_qualification_requirements):
Administrators tick, for each package kind, which qualification records its suppliers must
hold, with a reason (qualrequirements.save). "Add to packages on hold" records the current
needs on every package still on HOLD that lacks them (qualrequirements.needs_for), so release
check 4 can check them.
"""

from __future__ import annotations

from urllib.parse import urlencode

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.core.audit import audit_context
from app.core.companypages import administrator_required
from app.core.models import User
from app.purchasing import qualrequirements
from app.purchasing.contracts import PackageKind
from app.purchasing.models import PoPackage, QualificationKind
from app.rules.status import PoStatus


def _context(**extra: object) -> dict[str, object]:
    current = qualrequirements.table()
    rows = [
        (q.value, [(p.value, bool(r and r.required), r) for p in PackageKind
                   for r in [current.get((p.value, q.value))]])
        for q in QualificationKind
    ]  # fmt: skip
    return {"kinds": [p.value for p in PackageKind], "rows": rows, **extra}


@require_http_methods(["GET", "POST"])
@administrator_required
def requirements_page(request: HttpRequest) -> HttpResponse:
    template = "purchasing/qualification_requirements.html"
    if request.method == "GET":
        return render(request, template, _context(done=request.GET.get("done", "")))
    user = request.user
    if not isinstance(user, User):
        raise Http404
    try:
        if request.POST.get("action") == "apply":
            added = 0
            with audit_context(person=str(user.pk), source=qualrequirements.SOURCE):
                for package in PoPackage.objects.filter(status=PoStatus.HOLD.value):
                    added += len(qualrequirements.needs_for(package, user))
            done = f"{added} needs added to packages on hold."
        else:
            ticked = {tuple(v.split("|", 1)) for v in request.POST.getlist("need") if "|" in v}
            written = qualrequirements.save(
                user, {(a, b) for a, b in ticked}, request.POST.get("reason", "")
            )
            done = f"Saved: {written} changes."
    except qualrequirements.RequirementRefused as error:
        return render(request, template, _context(error=str(error)), status=400)
    url = reverse("purchasing_qualification_requirements")
    return redirect(f"{url}?{urlencode({'done': done})}")
