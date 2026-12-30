"""/bids/<bid_id>/reprice/ (bid_reprice): the estimate lines that do not use the bid's
current labor rates, their cost now and at the current rates, and one button that re-prices
them (BS-110; app.estimating.reprice). Bid team only."""

import uuid

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.estimating import reprice
from app.estimating.evaluation import _total_text
from app.estimating.grids import tracked_text
from app.estimating.pages import _open_bid
from app.rules.tracked import Tracked


def _percent(t: Tracked) -> str:
    return tracked_text(t) if t.value is None else f"{t.value.scaleb(2).normalize():f} %"


def _rate_words(base: Tracked, fringe: Tracked, burden: Tracked) -> str:
    return f"{tracked_text(base)} + {tracked_text(fringe)} fringe, {_percent(burden)} burden"


def _row(o: reprice.OldRateLine) -> dict[str, str]:
    now = [reprice.value(o.line, n) for n in reprice.RATES]
    return {
        "item_id": o.line.item_id,
        "description": o.line.description,
        "wage_class": o.line.wage_class,
        "rate_now": _rate_words(*now),
        "rate_new": _rate_words(o.rate.base_rate, o.rate.fringe, o.rate.burden_pct),
        "labor_now": tracked_text(reprice.value(o.line, "labor_cost")),
        "labor_new": tracked_text(o.new["labor_cost"]) if o.new else "",
        "problem": o.problem,
    }


@require_http_methods(["GET", "POST"])
def reprice_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    if request.method == "POST":
        try:
            done = reprice.reprice(bid, by=user, shown=request.POST.get("shown", ""))
        except reprice.RepriceRefused as e:
            error = str(e)
        else:
            lines = "line" if len(done) == 1 else "lines"
            messages.success(request, f"{len(done)} {lines} re-priced at the current labor rates.")
            return redirect("bid_reprice", bid_id=bid.bid_id)
    found = reprice.find(bid)
    rows = [_row(o) for o in found.lines]
    context = {
        "bid": bid,
        "error": error,
        "rows": [r for r in rows if not r["problem"]],
        "stuck": [r for r in rows if r["problem"]],
        "before": _total_text(found.before),
        "after": _total_text(found.after),
        "difference": found.after.known_subtotal - found.before.known_subtotal,
        "shown": reprice.seen(found),
    }
    return render(request, "estimating/reprice.html", context, status=400 if error else 200)
