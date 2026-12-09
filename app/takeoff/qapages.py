"""The takeoff QA Checks page (design 8.4, 8.5 label rules, 11.2a; B37).

Shows the label (READY FOR QUOTING, or DRAFT, NOT READY FOR QUOTING with its blockers), the
fourteen 8.4 checks with their results and detail lines, and the 8.5 notice that quantities
are AI-assisted. Only the bid team opens it (estimating.pages._open_bid); Administrators are
refused. GET only: the checks are worked out each time the page is opened.
"""

import uuid

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from app.estimating.pages import _open_bid
from app.takeoff import qa


@require_GET
def qa_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    _user, bid = opened
    report = qa.run(bid)
    return render(request, "takeoff/qa.html", {"bid": bid, "report": report})
