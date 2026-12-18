"""The Submittal checks page (design 9.6 "Submittal check"; B91a).

B81c built the service (app.purchasing.submittalcheck): a person accepts PUR-08 rows on the AI
page and each becomes a matrix row kept with the submittal revision. This read-only page
lists every current submittal of the bid with its supplier, its 5.3 status and the matrix
of its current revision: each requirement with Met, Not met or Cannot tell, the
requirement's citation and the submittal pages that support the answer. Nothing here
changes a submittal: its status moves only through a person's action (5.3, submittals).

TODO(design): 9.6 names no page; it opens from the bid page. The submittal log itself is
the Submittals sheet of the buyout workbook (9.2a).
"""

import uuid
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from app.estimating.pages import _open_bid
from app.purchasing import submittalcheck
from app.purchasing.models import Submittal


@require_GET
def submittal_checks_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    _user, bid = opened
    shown: list[dict[str, Any]] = []
    for sub in Submittal.objects.filter(bid=bid, is_current=True).order_by("submittal_id"):
        rows = submittalcheck.matrix(bid, sub.submittal_id, sub.revision)
        counts = {a: sum(1 for r in rows if r.answer == a) for a in ("Met", "Not met")}
        shown.append({"sub": sub, "rows": rows, "met": counts["Met"],
                      "not_met": counts["Not met"]})  # fmt: skip
    return render(request, "purchasing/submittal_checks.html", {"bid": bid, "submittals": shown})
