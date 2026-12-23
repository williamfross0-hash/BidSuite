"""Moving a bid's due date (block B122; bsbugs BS-035, BS-007; design 7.4 bid.due_utc and
due_tz, 7.3 addendum, 11.2a).

- move_due(): any member of the bid team records a new due date and time, with the reason and
  the evidence file (normally the amendment). Everything that reads the bid's due date then
  uses the new one: My Bids, the late-change window, quote validity, SF 24, mapped forms.
- moves(): every earlier move, read from the change log (6.1), which keeps the old date.
- /bids/<uuid>/due-date/ (bid_due_date): the page, linked beside "Due" on the bid page.

Moving the date reopens no step: the amendment itself is recorded on "Record a change" (7.3).
TODO(design): 7.3 and 7.4 give no way to change the due date, name no designation for it and
do not say whether it reopens steps: any bid-team member, no step reopened.
TODO(design): the T3 deadline row (7.4c) and the release inputs' deadline (4D.4 E) are typed
records of their own; the page asks the person to change them and does not change them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.audit import audit_context
from app.core.models import ChangeLog, User
from app.estimating.changepages import _files
from app.estimating.home import due_local
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.estimating.steps import _on_team
from app.estimating.transitions import file_of
from app.rules.status import BidStatus

MOVABLE = (BidStatus.HOLD.value, BidStatus.READY.value)  # not once the bid is submitted
TEAM_ONLY = "Only the bid team can do this"


class DueDateRefused(ValueError):
    """The due date cannot be moved (the message says why)."""


@dataclass(frozen=True)
class Move:
    """One earlier move of the due date, from the change log."""

    on: datetime
    person: str
    old: str
    new: str
    reason: str


def why_not(bid: Bid, user: User) -> str:
    """The reason, in plain words, why the person cannot move the due date now; else blank."""
    if not _on_team(bid, str(user.pk)):
        return TEAM_ONLY
    if bid.status not in MOVABLE:
        return f"The due date is fixed once the bid is {bid.status}"
    return ""


def move_due(
    bid_id: uuid.UUID, day: str, clock: str, *, reason: str, file_id: str, by: User
) -> Bid:
    """Save the new due date and time, given in the bid's own time zone."""
    with transaction.atomic():
        bid = Bid.objects.select_for_update().get(bid_id=bid_id)
        refusal = why_not(bid, by)
        if refusal:
            raise DueDateRefused(refusal)
        try:
            naive = datetime.combine(date.fromisoformat(day), time.fromisoformat(clock))
        except ValueError:
            raise DueDateRefused("enter the new due date and time") from None
        if naive.tzinfo is not None:
            raise DueDateRefused("enter the time without a zone: the bid's time zone is used")
        due = naive.replace(tzinfo=ZoneInfo(bid.due_tz)).astimezone(UTC)
        if due == bid.due_utc:
            raise DueDateRefused("that is already the bid's due date and time")
        if not reason.strip():
            raise DueDateRefused('give the reason, for example "Amendment 0002, item 3"')
        evidence = file_of(bid, file_id)
        if evidence is None:
            raise DueDateRefused("choose the evidence: a current file of this bid")
        words = f"{reason.strip()} (evidence: {evidence.name}, revision {evidence.revision})"
        with audit_context(person=str(by.pk), source="user", reason=words):
            bid.due_utc, bid.updated_by = due, by
            bid.save()
    return bid


def _shown(bid: Bid, value: str | None) -> str:
    """A logged UTC date and time in the bid's time zone, or as logged if unreadable."""
    try:
        moment = datetime.fromisoformat(value or "")
    except ValueError:
        return value or "Unknown"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    local = moment.astimezone(ZoneInfo(bid.due_tz))
    return f"{local:%d %b %Y %H:%M} {local.tzname()}"


def moves(bid: Bid) -> list[Move]:
    """Earlier moves, newest first (the bid's creation is not a move)."""
    rows = ChangeLog.objects.filter(
        record_type=Bid._meta.label, record_id=str(bid.pk), field="due_utc", old__isnull=False
    ).order_by("-change_id")
    ids = {int(r.person) for r in rows if r.person.isdecimal()}
    names = dict(User.objects.filter(pk__in=ids).values_list("pk", "username"))
    return [
        Move(
            r.timestamp,
            names.get(int(r.person), "Unknown") if r.person.isdecimal() else "Unknown",
            _shown(bid, r.old),
            _shown(bid, r.new),
            r.reason,
        )
        for r in rows
    ]


@require_http_methods(["GET", "POST"])
def due_date_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """Move the bid's due date (main action) and see every earlier move."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    if request.method == "POST":
        data = {k: str(v) for k, v in request.POST.items()}
        try:
            move_due(
                bid.bid_id, data.get("due_date", ""), data.get("due_time", ""),
                reason=data.get("reason", ""), file_id=data.get("file", ""), by=user,
            )  # fmt: skip
        except DueDateRefused as refused:
            errors.append(str(refused))
        else:
            return redirect("bid_due_date", bid_id=bid_id)
    context = {
        "bid": bid,
        "due": due_local(bid),
        "moves": moves(bid),
        "files": _files(bid),
        "why_not": why_not(bid, user),
        "errors": errors,
        "entered": request.POST,
    }
    return render(request, "estimating/bid_due_date.html", context, status=400 if errors else 200)
