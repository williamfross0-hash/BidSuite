"""The bid team page, /bids/<uuid>/team/ (bid_team; design 4A, 4B; block B170)."""

from __future__ import annotations

import uuid

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating import bidteam
from app.estimating.changepages import ONLY_MANAGER
from app.estimating.models import BidTeamMember
from app.estimating.pages import _open_bid
from app.estimating.tieroverride import is_bid_manager


def _person(text: str) -> User | None:
    return User.objects.filter(pk=int(text)).first() if text.isdecimal() else None


@require_http_methods(["GET", "POST"])
def team_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    if request.method == "POST":
        person = _person(request.POST.get("person", ""))
        reason = request.POST.get("reason", "")
        try:
            if request.POST.get("action") == "remove":
                bidteam.remove(bid, person, reason=reason, by=user)
                done = "taken off the team"
            else:
                bidteam.add(bid, person, request.POST.get("role", ""), reason=reason, by=user)
                done = "added to the team"
        except bidteam.TeamRefused as refused:
            error = str(refused)
        else:
            messages.success(request, f"{person}: {done}.")
            return redirect("bid_team", bid_id=bid_id)
    rows = BidTeamMember.everyone.filter(bid=bid).select_related("user", "removed_by", "created_by")
    current = rows.filter(removed_at__isnull=True).order_by("user__username", "designation")
    fixed = {bid.created_by_id, user.pk}
    context = {
        "bid": bid,
        "current": current,
        "removed": rows.filter(removed_at__isnull=False).order_by("-removed_at"),
        "removable": sorted(
            {m.user.username: m.user for m in current if m.user_id not in fixed}.items()
        ),
        "people": bidteam.candidates(),
        "roles": bidteam.ROLES,
        "why_not": "" if is_bid_manager(bid, user) else ONLY_MANAGER,
        "error": error,
        "entered": request.POST if error else {},
    }  # fmt: skip
    return render(request, "estimating/bid_team.html", context, status=400 if error else 200)
