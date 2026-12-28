"""The bid's Data handling page (design 5.5, 10.0; block B86).

/bids/<uuid>/data-handling/ (bid_data_handling): the bid's information categories, its AI
connector (a bid-team member picks one, or the install default), the compliance statements
C1 to C7 a bid-team member ticks, and the Compliance Officer's Approve button. B103: on a
bid that holds CUI, the designation indicator printed on its exports (cuidesignation). The page
says in words whether uploads and AI are open, and why not.

Who opens it: the bid team, and anyone holding the Compliance Officer designation (5.5:
the approver need not be on the bid team).
"""

from __future__ import annotations

import uuid

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.ai import dataapproval
from app.ai.models import AiConnector, BidDataApproval, BidDataTicks
from app.core.access import DbRoleTable, can_open_bid, is_user, person_id
from app.core.models import User
from app.estimating import cuidesignation
from app.estimating.bids import DbBidTeam
from app.estimating.models import Bid
from app.rules.categories import (
    RESTRICTED,
    ComplianceStatement,
    InformationCategory,
    required_statements,
)
from app.rules.datagate import COMPLIANCE_OFFICER, check_ai_call


def _opened(request: HttpRequest, bid_id: uuid.UUID) -> tuple[User, Bid, bool, bool]:
    user = request.user
    if not isinstance(user, User) or not is_user(user):
        raise PermissionDenied("bid pages are for User accounts (4A)")
    bid = Bid.objects.filter(bid_id=bid_id).first()
    if bid is None:
        raise Http404
    team = can_open_bid(user, str(bid.created_by_id), str(bid_id), DbBidTeam())
    officer = DbRoleTable().holds(person_id(user), COMPLIANCE_OFFICER)
    if not team and not officer:
        raise PermissionDenied("not on the bid team")
    return user, bid, team, officer


@require_http_methods(["GET", "POST"])
def bid_data_handling(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    user, bid, team, officer = _opened(request, bid_id)
    error = ""
    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "connector":
                pk = request.POST.get("connector", "")
                row = None if pk in ("", "default") else AiConnector.objects.filter(pk=pk).first()
                if pk not in ("", "default") and row is None:
                    raise dataapproval.DataApprovalRefused("Unknown connector.")
                dataapproval.choose_connector(user, bid, row)
            elif action == "categories":  # BS-095
                dataapproval.add_categories(user, bid, request.POST.getlist("category"))
            elif action == "ticks":
                dataapproval.save_ticks(user, bid, set(request.POST.getlist("tick")))
            elif action == "approve":
                dataapproval.approve(user, bid)
            elif action == "designation":  # B103: the CUI designation indicator (4C)
                p = request.POST
                cuidesignation.record(
                    user,
                    bid,
                    source=p.get("source", ""),
                    **{name: p.get(name, "") for name, _ in cuidesignation.LABELS},
                )
            else:
                raise dataapproval.DataApprovalRefused("Unknown action.")
        except (dataapproval.DataApprovalRefused, cuidesignation.DesignationRefused) as refused:
            error = str(refused)
        if not error:
            return redirect("bid_data_handling", bid_id=bid.bid_id)
    cats = dataapproval.categories(bid)
    needed = required_statements(cats)
    ticked = dataapproval.ticks(bid)
    wording = dataapproval.wording()
    statements = [
        {"id": s.value, "text": wording[s], "needed": s in needed, "ticked": s in ticked}
        for s in ComplianceStatement
        if s in needed or s in ticked
    ]
    gate = dataapproval.decision(bid)
    current = dataapproval.connector_row(bid)
    choice = dataapproval.chosen_row(bid)
    ai = check_ai_call(
        policy=dataapproval.install_policy(),
        state=dataapproval.state(bid),
        record=dataapproval.record(bid),
        input_categories=cats,
        authority=DbRoleTable(),
    )
    context = {
        "bid": bid,
        "team": team,
        "officer": officer,
        "error": error,
        "categories": sorted(c.value for c in cats),
        "more_categories": sorted(c.value for c in InformationCategory if c not in cats),
        "restricted": bool(cats & RESTRICTED),
        "connectors": AiConnector.objects.filter(enabled=True, removed_at__isnull=True).order_by(
            "name"
        ),
        "current": current,
        "uses_default": choice is None or choice.connector is None,
        "statements": statements,
        "missing": dataapproval.missing_statements(bid),
        "upload_open": gate.allowed,
        "upload_reasons": [r.value for r in gate.reasons],
        "ai_open": ai.allowed,
        "ai_reasons": [r.value for r in ai.reasons],
        "approval": BidDataApproval.objects.filter(bid=bid).select_related("approver").first(),
        "cui_lines": cuidesignation.lines(bid),
        "designation": cuidesignation.current(bid),
        "designation_fields": [
            (name, label, getattr(cuidesignation.current(bid), name, ""))
            for name, label in cuidesignation.LABELS
        ],
        "ticks_row": BidDataTicks.objects.filter(bid=bid).select_related("ticked_by").first(),
    }
    return render(request, "ai/data_handling.html", context, status=400 if error else 200)
