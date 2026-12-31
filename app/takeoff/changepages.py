"""The sheet change list page of a revised sheet (design 8.3c, 8.3 Revisions; B91a).

B80b built the service (app.takeoff.changes): compare() keeps one Proposed row per run of
changed words (source Text, no AI) and TKO-06 adds source Image rows. This page lists the
rows of one revised sheet with the old and new sheet, and lets the bid's Estimator accept,
edit or dismiss each Proposed row through changes.decide(), which refuses anyone else. An
Image row is decided with its AI review row (the app.ai decider). Nothing on this page
changes a takeoff line: the lines stay flagged for re-measure (8.3).

TODO(design): 8.3c names no page; the list opens from the Takeoff page's sheet list (one
link per sheet that is the revision of another) and from the bid's link to it.
"""

import uuid
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.estimating.pages import _open_bid
from app.takeoff import changes, comparing
from app.takeoff.models import CHANGE_KINDS, Sheet, SheetChange
from app.takeoff.upload import split_ids

AGAIN = "compare"  # T16d: compare what is drawn (again)
ACTIONS = {"accept": "Accepted", "edit": "Edited", "dismiss": "Dismissed"}


def _decide(request: HttpRequest, sheet: Sheet, user: Any) -> None:
    form = request.POST
    status = ACTIONS.get(form.get("action", ""))
    if status is None:
        raise changes.ChangeRefused("choose Accept, Save the edit or Dismiss")
    row = SheetChange.objects.filter(new_sheet=sheet, pk=form.get("row", "").strip() or 0).first()
    if row is None:
        raise changes.ChangeRefused("not a row of this sheet's change list")
    values = None
    if status == "Edited":
        values = {
            "kind": form.get("kind", ""),
            "text_before": form.get("text_before", ""),
            "text_after": form.get("text_after", ""),
            "location": form.get("location", ""),
            "item_ids": split_ids(form.get("item_ids", "")),
        }
    changes.decide(row, status, by=user, values=values)


@require_http_methods(["GET", "POST"])
def change_list_page(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = Sheet.objects.filter(bid=bid, pk=sheet_id).first()
    if sheet is None:
        raise Http404
    try:
        listed = changes.change_list(sheet)
    except changes.ChangeRefused:
        raise Http404 from None
    error = ""
    if request.method == "POST":
        try:
            if request.POST.get("action") == AGAIN:
                comparing.ask_again(sheet, by=user)
            else:
                _decide(request, sheet, user)
            return redirect("takeoff_sheet_changes", bid_id=bid.bid_id, sheet_id=sheet.pk)
        except (changes.ChangeRefused, comparing.CompareRefused) as refused:
            error = str(refused)
    rows = list(listed.rows)
    context = {
        "bid": bid,
        "listed": listed,
        "rows": rows,
        "open": sum(1 for r in rows if r.status == "Proposed"),
        "kinds": CHANGE_KINDS,
        "comparison": comparing.latest(sheet),
        "error": error,
    }
    return render(request, "takeoff/changes.html", context, status=400 if error else 200)
