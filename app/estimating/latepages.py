"""The Bid Manager's late-addendum decision page (block B57c; design 7.3, 11.2a, AT-E13).

/bids/<uuid>/late-change/<change_id>/: what arrived, when, the bid's late-change window and
deadline, the rows the change reopened and what the next second review covers; one main
action, "Record the decision" (Bid Manager on this bid). Once chosen, the page shows who
chose, when, and where the chosen work is done (the choice orders the work; no control is
skipped, 7.3).

TODO(design): 11.2a / AT-E19 Approvals inbox: not built; the bid page lists the decisions.
"""

import uuid
from zoneinfo import ZoneInfo

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.estimating.latechange import DecisionRefused, decide, review_scope, window_words
from app.estimating.models import LATE_CHANGE_CHOICES, LateChangeDecision
from app.estimating.pages import _open_bid
from app.estimating.tieroverride import is_bid_manager


def _next(bid_id: uuid.UUID, choice: str) -> tuple[str, str]:
    """Where the chosen work is done (its own controls)."""
    return {
        LATE_CHANGE_CHOICES[0]: ("Rework the reopened steps", reverse("bid_page", args=[bid_id])),
        LATE_CHANGE_CHOICES[1]: (
            "Draft the extension request in the RFI log (T8) for authorized release",
            reverse("bid_grid", args=[bid_id, "rfi"]),
        ),
        LATE_CHANGE_CHOICES[2]: (
            "No-bid (step 1) or withdraw (Authorized Official) on the bid status page",
            reverse("bid_status", args=[bid_id]),
        ),
    }.get(choice, ("", ""))


@require_http_methods(["GET", "POST"])
def late_change_page(request: HttpRequest, bid_id: uuid.UUID, change_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    decision = (
        LateChangeDecision.objects.filter(bid=bid, change_id=change_id)
        .select_related("change", "chosen_by")
        .first()
    )
    if decision is None:
        raise Http404
    errors: tuple[str, ...] = ()
    status = 200
    if request.method == "POST":
        try:
            decide(decision, request.POST.get("choice", ""), by=user,
                   note=request.POST.get("note", ""))  # fmt: skip
        except DecisionRefused as exc:
            errors, status = (str(exc),), 400
    may_decide = not decision.choice and is_bid_manager(bid, user)
    why_not = "" if may_decide or decision.choice else "Only the Bid Manager on this bid decides"
    zone = ZoneInfo(bid.due_tz)
    context = {
        "bid": bid,
        "decision": decision,
        "arrived": decision.change.created_at.astimezone(zone),
        "deadline": decision.deadline.astimezone(zone),
        "window": window_words(decision),
        "scope": review_scope(bid),
        "choices": LATE_CHANGE_CHOICES,
        "why_not": why_not,
        "next": _next(bid.bid_id, decision.choice),
        "errors": errors,
    }
    return render(request, "estimating/late_change.html", context, status=status)
