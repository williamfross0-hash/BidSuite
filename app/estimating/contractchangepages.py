"""The contract changes page (block B138; bsbugs BS-041; design 7.13, 11.6, 11.2a).

/bids/<uuid>/contract-changes/ (bid_contract_changes; whoever may open the bid): the changes
recorded after award with their notice deadline, owner and status; POST action=record|status.
Every rule is contractchange.py's (B74a): the page reads the form and shows a refusal with
status 400. The deadline is typed in the bid's own time zone and needs the regulatory check
it comes from; without one it stays Unknown.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import BidFile, LegalHold, User
from app.estimating import contractchange, recordletters, wagedecisions
from app.estimating.contractchange import DISPUTED, ENDED, ChangeRefused
from app.estimating.grids import team_people
from app.estimating.models import (
    CHANGE_COSTS,
    CHANGE_SOURCES,
    CHANGE_STATUSES,
    Bid,
    ChangeAmount,
    ComplianceReq,
    ContractChange,
    RegulatoryCheck,
)
from app.estimating.outputs import OutputRefused
from app.estimating.pages import _open_bid
from app.estimating.reconcile import tracked
from app.estimating.typed import EntryRefused
from app.rules.status import BidStatus

NOT_AWARDED = "Opens when the award is recorded"
TEAM_ONLY = "Only the bid team records contract changes"


def _due(bid: Bid, text: str) -> datetime | None:
    if not text:
        return None
    try:
        typed = datetime.fromisoformat(text)
    except ValueError:
        raise ChangeRefused("notice deadline: give the date and the time") from None
    return typed.replace(tzinfo=ZoneInfo(bid.due_tz)).astimezone(UTC)


def _record(bid: Bid, user: User, data: dict[str, str]) -> ContractChange:
    owner = next((u for u in team_people(bid) if str(u.pk) == data.get("owner")), None)
    if owner is None:
        raise ChangeRefused("choose the owner of the change from the bid team")
    checks = RegulatoryCheck.objects.filter(bid=bid)
    check = next((c for c in checks if str(c.pk) == data.get("check")), None)
    return contractchange.record_change(
        bid,
        by=user,
        source=data.get("source", ""),
        description=data.get("description", ""),
        owner=owner,
        clause_req_id=data.get("clause", ""),
        notice_check=check,
        notice_due=_due(bid, data.get("due", "")),
    )


def _status(bid: Bid, user: User, data: dict[str, str]) -> ContractChange:
    row = ContractChange.objects.filter(bid=bid, change_no=data.get("change", "")).first()
    if row is None:
        raise ChangeRefused("choose a change of this bid")
    return contractchange.set_status(
        row, data.get("status", ""), by=user, reason=data.get("reason", "")
    )


def _change(bid: Bid, data: dict[str, str]) -> ContractChange:
    row = ContractChange.objects.filter(bid=bid, change_no=data.get("change", "")).first()
    if row is None:
        raise ChangeRefused("choose a change of this bid")
    return row


def _amounts(bid: Bid, user: User, data: dict[str, str]) -> object:
    """B157: what the change costs, the amount agreed, and the letter that asks for it."""
    row = _change(bid, data)
    if data["action"] == "request":
        return recordletters.request_amounts(row, data, by=user)
    if data["action"] == "letter":
        return recordletters.make_change(row, by=user)
    files = BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False)
    evidence = next((f for f in files if str(f.file_id) == data.get("evidence")), None)
    return recordletters.approve_amount(row, data, evidence, by=user)


def _figures(change: ContractChange) -> dict[str, str]:
    """The newest requested and approved figures of a change, in words."""
    asked = recordletters.latest(change, ChangeAmount.Stage.REQUESTED)
    agreed = recordletters.latest(change, ChangeAmount.Stage.APPROVED)
    return {
        "asked": "" if asked is None else recordletters.money(tracked(asked, "amount")),
        "agreed": "" if agreed is None else recordletters.money(tracked(agreed, "amount")),
    }


@require_http_methods(["GET", "POST"])
def contract_changes_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    data = {k: str(v).strip() for k, v in request.POST.items()}
    error = ""
    if request.method == "POST":
        try:
            if data.get("action") in ("request", "approve", "letter"):
                _amounts(bid, user, data)
            else:
                (_status if data.get("action") == "status" else _record)(bid, user, data)
        except (ChangeRefused, EntryRefused, OutputRefused) as refused:
            error = str(refused)
        else:
            return redirect("bid_contract_changes", bid_id=bid_id)
    people = team_people(bid)
    rows = ContractChange.objects.filter(bid=bid).select_related("bid", "owner", "notice_check")
    context = {
        "bid": bid,
        "changes": [
            (c, contractchange.deadline(c)[2], c.status in ENDED, _figures(c))
            for c in rows.order_by("-change_no")
        ],
        "why_not": (
            NOT_AWARDED
            if bid.status != BidStatus.AWARDED.value
            else ("" if user in people else TEAM_ONLY)
        ),
        "costs": CHANGE_COSTS,
        "is_lead": wagedecisions.is_contracts_lead(bid, user),
        "files": BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False).order_by("name"),
        "held": LegalHold.objects.filter(bid_ref=str(bid.bid_id), released_at=None).exists(),
        "sources": CHANGE_SOURCES,
        "statuses": CHANGE_STATUSES,
        "disputed": DISPUTED,
        "clauses": ComplianceReq.objects.filter(bid=bid).order_by("req_id"),
        "checks": RegulatoryCheck.objects.filter(bid=bid).order_by("citation"),
        "team": sorted(people, key=lambda u: u.username),
        "error": error,
        "entered": data if error else {},
    }
    return render(
        request, "estimating/contract_changes.html", context, status=400 if error else 200
    )
