"""The step 10 closeout page (block B63a; design 4D.4 F, 4D.5 G-8, 11.2a).

/bids/<uuid>/closeout/ (bid_closeout; bid creator and team, as every bid page): the result,
the closeout deadlines with their day count (Not verified unless a verified DayCount check is
linked), validity extensions, the debrief and lessons. One main action: "Record the result"
until it is recorded, then "Add a lesson". POST form=result|lesson|debrief|extension|competitor
(B63c: a competitor result from a public award document of the bid, 7.9b A2);
a refusal is shown beside the form with status 400.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.core.models import BidFile, User
from app.estimating import closeout, winloss
from app.estimating.closeout import CloseoutRefused, DeadlineIn
from app.estimating.models import (
    Bid,
    BidResultCompetitor,
    CloseoutDeadline,
    CloseoutRecord,
    Lesson,
    RegulatoryCheck,
    ValidityExtension,
)
from app.estimating.pages import _open_bid
from app.estimating.reconcile import tracked
from app.estimating.reports import money_text
from app.rules.contracts import Marker
from app.rules.tracked import Tracked


def _user(name: str) -> User | None:
    return User.objects.filter(username=name.strip()).first() if name.strip() else None


def _day(text: str, label: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise CloseoutRefused(f"{label}: a date (YYYY-MM-DD)") from exc


def _deadline(bid: Bid, kind: str, post: dict[str, str]) -> DeadlineIn:
    """One deadline from the form: local due time in the bid's zone (blank = Unknown)."""
    text, check_id = post.get(f"{kind}_due", "").strip(), post.get(f"{kind}_check", "").strip()
    due = None
    if text:
        try:
            due = datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(bid.due_tz))
        except ValueError as exc:
            raise CloseoutRefused(f"{closeout.KIND_WORDS[kind]}: a date and time") from exc
    check = None
    if check_id:
        try:
            check = RegulatoryCheck.objects.filter(bid=bid, check_id=uuid.UUID(check_id)).first()
        except ValueError:
            check = None
        if check is None:
            raise CloseoutRefused(f"{closeout.KIND_WORDS[kind]}: no such regulatory check")
    return DeadlineIn(due=due, owner=_user(post.get(f"{kind}_owner", "")), check=check)


def _post(bid: Bid, user: User, post: dict[str, str]) -> None:
    form = post.get("form", "")
    if form == "result":
        dates = {k: _deadline(bid, k, post) for k in closeout.REQUIRED_KINDS}
        closeout.record_result(bid, post.get("result", ""), dates=dates, by=user,
                               notice_file_id=post.get("notice", ""))  # fmt: skip
    elif form == "lesson":
        closeout.add_lesson(bid, post.get("lesson_id", ""), post.get("lesson", ""),
                            owner=_user(post.get("owner", "")), by=user,
                            action=post.get("action", ""))  # fmt: skip
    elif form == "debrief":
        yes = {"yes": True, "no": False}
        held = post.get("held", "").strip()
        closeout.record_debrief(bid, by=user, offered=yes.get(post.get("offered", "")),
                                requested=yes.get(post.get("requested", "")),
                                held=_day(held, "Debrief held") if held else None,
                                notes=post.get("notes", ""))  # fmt: skip
    elif form == "extension":
        closeout.record_extension(bid, requested=_day(post.get("requested", ""), "Requested"),
                                  new_expiry=_day(post.get("new_expiry", ""), "New expiry"),
                                  aligned=post.get("aligned") == "yes", by=user)  # fmt: skip
    elif form == "competitor":
        _competitor(bid, user, post)
    else:
        raise CloseoutRefused("unknown form")


def _competitor(bid: Bid, user: User, post: dict[str, str]) -> None:
    """Price as published (blank = Unknown) and rank (blank = Unknown) from the form."""
    text, rank = post.get("price", "").strip().replace(",", ""), post.get("rank", "").strip()
    try:
        doc = post.get("document", "")
        price = (Tracked(Decimal(text), Marker.NONE, source_ref=f"file {doc}") if text
                 else Tracked.unknown("price not published"))  # fmt: skip
    except InvalidOperation as exc:
        raise CloseoutRefused("Price as published: a number, or blank for Unknown") from exc
    if rank and not rank.isdigit():
        raise CloseoutRefused("Rank: a whole number, or blank for Unknown")
    winloss.record_competitor(bid, document_file_id=doc, name=post.get("name", ""),
                              price=price, rank=int(rank) if rank else None, by=user)  # fmt: skip


@require_http_methods(["GET", "POST"])
def closeout_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: tuple[str, ...] = ()
    status = 200
    if request.method == "POST":
        try:
            _post(bid, user, {k: str(v) for k, v in request.POST.items()})
        except (CloseoutRefused, winloss.CompetitorRefused) as exc:
            errors, status = (str(exc),), 400
    rows = CloseoutDeadline.objects.filter(bid=bid).select_related("regulatory_check", "owner")
    deadlines = [
        {
            "kind": closeout.KIND_WORDS[row.kind],
            "code": row.kind,
            "due": closeout.local(row.due, bid.due_tz),
            "owner": row.owner.username if row.owner else "Unknown",
            "day_count": closeout.day_count(row),
        }
        for row in rows.order_by("kind")
    ]
    context = {
        "bid": bid,
        "record": CloseoutRecord.objects.filter(bid=bid).first(),
        "deadlines": deadlines,
        "kinds": [(k, closeout.KIND_WORDS[k]) for k in closeout.REQUIRED_KINDS],
        "checks": RegulatoryCheck.objects.filter(bid=bid, subject_type="DayCount"),
        "extensions": ValidityExtension.objects.filter(bid=bid).order_by("created_at"),
        "lessons": Lesson.objects.filter(bid=bid).select_related("owner").order_by("lesson_id"),
        "competitors": [
            (c, money_text(tracked(c, "price")))
            for c in BidResultCompetitor.objects.filter(bid=bid).select_related("document")
        ],
        "files": BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False),
        "errors": errors,
    }
    return render(request, "estimating/closeout.html", context, status=status)
