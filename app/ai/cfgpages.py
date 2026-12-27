"""Administration -> Company settings -> Generate with AI (design 7.2, 4D.7 6, 10.4 4; B29c).

/administration/company/generate-with-ai/ (company_setup_ai): Administrators only. The one
main action is Generate with AI (with the Administrator's notes). Values with no default are
listed as assumptions, Unknown. Each CFG-01 proposal is shown Not verified with the field it
would fill, its current value and kind, and Accept / Save my edits and accept / Reject;
decided proposals show who and when. Protected settings accepted here wait on the Defaults
page for the second person's approval (4D.3).
"""

from __future__ import annotations

from typing import Any

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from app.ai import cfgtask, tasks
from app.ai.contracts import BudgetExceeded, DataGateError, TaskFailed
from app.ai.models import AiReviewRow, Decision
from app.core import defaults
from app.core.access import is_administrator

DECISIONS = {"accept": Decision.ACCEPTED, "edit": Decision.EDITED, "reject": Decision.REJECTED}
EDIT_FIELDS = ("field_key", "value", "basis")


def _post(request: HttpRequest) -> None:
    user = request.user
    action = request.POST.get("action", "")
    if action == "generate":
        cfgtask.start(user, request.POST.get("notes", ""))  # type: ignore[arg-type]
        return
    if action not in DECISIONS:
        raise cfgtask.SetupRefused("Choose an action")
    row = get_object_or_404(
        AiReviewRow, pk=request.POST.get("row"), task_id=cfgtask.TASK_ID, bid=None
    )
    values = None
    if action == "edit":
        values = {**dict(row.proposed), **{k: request.POST.get(f"v_{k}", "") for k in EDIT_FIELDS}}
    cfgtask.decide(row, user, DECISIONS[action], values)  # type: ignore[arg-type]


@require_http_methods(["GET", "POST"])
def company_setup_ai(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if not is_administrator(request.user):
        raise PermissionDenied
    error = None
    if request.method == "POST":
        try:
            _post(request)
        except (
            cfgtask.SetupRefused, tasks.StartRefused, DataGateError, BudgetExceeded, TaskFailed,
        ) as refused:  # fmt: skip
            error = str(refused)
        if error is None:
            return redirect("company_setup_ai")
    current = {f["id"]: f for f in cfgtask.fields()}
    shown: list[dict[str, Any]] = [
        {"row": r, "field": current.get(str(r.proposed.get("field_key", "")))}
        for r in cfgtask.rows()
    ]
    context = {
        "assumptions": defaults.no_default(),
        "pending": [s for s in shown if s["row"].decision == Decision.PENDING],
        "decided": [s for s in shown if s["row"].decision != Decision.PENDING],
        "edit_fields": EDIT_FIELDS,
        "error": error,
    }
    return render(request, "ai/company_setup.html", context, status=400 if error else 200)
