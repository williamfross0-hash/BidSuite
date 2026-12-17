"""The Legends page: legend, symbol-key, keynote and schedule rows, and the schedule vs plan
count cross-check (design 8.1 step 5, 8.3, 8.4a.3; B91c).

B41a and B68b built the services (app.takeoff.legends, app.takeoff.schedule) with no page.
A person types a row read from a current sheet, marks a schedule row In scope, Out of scope
or No quantity (the last two with a reason, 8.3 "on the Legends page, with a reason"), and
sees the 8.3 cross-check: schedule quantities against plan counts, per tag. Legend and
keynote dispositions (8.4a.3 4, EM-09) stay on the QA page, which this page links to.

A typed schedule quantity is entered as read; a blank quantity is Unknown (never zero, 5.1).
TODO(design): 8.4a.3 names the Legends page but not its layout; this is the smallest page
that shows the rows and the cross-check.
"""

import uuid

from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import legends, schedule
from app.takeoff.aids import register_sheets
from app.takeoff.manualpages import _number
from app.takeoff.models import LEGEND_KINDS, SCHEDULE_DISPOSITIONS, LegendRow, ScheduleRow

SOURCE = "typed on the Legends page"
REFUSED = (legends.LegendRefused, schedule.ScheduleRefused, ValueError)


def _quantity(post: QueryDict) -> Tracked:
    text = post.get("quantity", "").strip()
    if not text:
        return Tracked.unknown("schedule quantity not read")
    marker = Marker.NOT_VERIFIED if post.get("not_verified") == "on" else Marker.NONE
    return Tracked(_number(text, "Schedule quantity"), marker, source_ref=SOURCE)


def _post(bid: Bid, user: User, post: QueryDict) -> None:
    action = post.get("action", "")
    sheets = {str(s.pk): s for s in register_sheets(bid.bid_id)}
    if action in ("legend", "schedule"):
        sheet = sheets.get(post.get("sheet", ""))
        if sheet is None:
            raise ValueError("choose a current sheet of this bid")
        if action == "legend":
            legends.add_row(sheet, kind=post.get("kind", ""), tag=post.get("tag", ""),
                            description=post.get("description", ""),
                            source=post.get("source", "") or SOURCE, by=user)  # fmt: skip
        else:
            schedule.add_row(sheet, title=post.get("title", ""), tag=post.get("tag", ""),
                             quantity=_quantity(post), by=user)  # fmt: skip
    elif action == "disposition":
        row_id = post.get("row", "")
        found = ScheduleRow.objects.filter(bid=bid, pk=int(row_id)) if row_id.isdecimal() else None
        row = found.first() if found is not None else None
        if row is None:
            raise ValueError("choose a schedule row of this bid")
        schedule.set_disposition(row, post.get("disposition", ""), by=user,
                                 reason=post.get("reason", ""))  # fmt: skip
    else:
        raise ValueError("choose an action")


@require_http_methods(["GET", "POST"])
def legends_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    if request.method == "POST":
        try:
            _post(bid, user, request.POST)
            return redirect("takeoff_legends", bid_id=bid.bid_id)
        except REFUSED as refused:
            error = str(refused)
    current = {"bid": bid, "sheet__replaced_by__isnull": True}
    context = {
        "bid": bid, "error": error, "sheets": list(register_sheets(bid.bid_id)),
        "legend_rows": LegendRow.objects.filter(**current).select_related("sheet")
        .order_by("sheet_id", "pk"),
        "schedule_rows": ScheduleRow.objects.filter(**current).select_related("sheet")
        .order_by("tag", "pk"),
        "check": schedule.cross_check(bid), "kinds": LEGEND_KINDS,
        "dispositions": SCHEDULE_DISPOSITIONS,
    }  # fmt: skip
    return render(request, "takeoff/legends.html", context, status=400 if error else 200)
