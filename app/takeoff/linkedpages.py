"""/bids/<bid_id>/estimate/linked-totals/ (design 8.9.4; block T14b): give an Estimate line the
sum of the takeoff lines that meet a filter, after seeing which lines those are; change it or
turn it off. The bid team only. Look (GET) shows, Use (POST) saves; the lines shown are named
in the form, and a save is refused when they have changed since."""

import hashlib
import uuid
from typing import Any
from urllib.parse import urlencode

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.estimating.grids import tracked_text
from app.estimating.models import EstimateLine
from app.estimating.pages import _open_bid
from app.rules.tracked import Tracked
from app.takeoff import linkedtotals
from app.takeoff.detail import quantity_with_waste
from app.takeoff.linkedtotals import PARTS, LinkRefused
from app.takeoff.models import LinkedTotal
from app.takeoff.takeoffexports import total_text

MOST_SHOWN = 200


def _value(row: EstimateLine, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _look(link: LinkedTotal) -> dict[str, Any]:
    """What a linked total counts, and what the line's quantity would be."""
    held = list(linkedtotals.lines(link))
    rows = [(ln, tracked_text(quantity_with_waste(ln))) for ln in held]
    qty, unit = linkedtotals.quantity(link)
    seen = hashlib.sha256(repr([(ln.item_id, t, ln.unit) for ln, t in rows]).encode())
    return {
        "link": link, "words": linkedtotals.words(link), "rows": rows[:MOST_SHOWN],
        "count": len(rows), "more": max(0, len(rows) - MOST_SHOWN),
        "sums": [(u, total_text(t)) for u, t in linkedtotals.sums(held).items()],
        "quantity": tracked_text(qty), "unit": unit, "known": linkedtotals.is_known(qty),
        "why": qty.reason or "", "seen": seen.hexdigest(),
    }  # fmt: skip


@require_http_methods(["GET", "POST"])
def linked_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    form = request.POST if request.method == "POST" else request.GET
    item_id, parts = form.get("item", ""), {p: form.get(p, "") for p in PARTS}
    here = reverse("takeoff_linked_totals", args=[bid.bid_id])
    context: dict[str, Any] = {"bid": bid, "done": request.GET.get("done", "")}
    status = 200
    try:
        if request.method == "POST" and form.get("action") == "off":
            linkedtotals.turn_off(bid, item_id, by=user)
            return redirect(f"{here}?{urlencode({'done': f'{item_id}: linked total off.'})}")
        if item_id and (request.method == "POST" or any(parts.values())):
            context["look"] = _look(linkedtotals.draft(bid, item_id, parts))
            if request.method == "POST":
                if form.get("seen") != context["look"]["seen"]:
                    raise LinkRefused("the takeoff lines changed since you looked; look again")
                linkedtotals.save(bid, item_id, parts, by=user)
                return redirect(
                    f"{here}?{urlencode({'done': f'{item_id} uses its linked total.'})}"
                )
    except LinkRefused as e:
        context["error"], status = str(e), 400
    lines = {ln.item_id: ln for ln in EstimateLine.objects.filter(bid=bid).order_by("item_id")}
    held = []
    for link in LinkedTotal.objects.filter(bid=bid, on=True).order_by("item_id"):
        line = lines.get(link.item_id)
        if line is not None:
            held.append({
                "link": link, "line": line, "words": linkedtotals.words(link),
                "count": linkedtotals.lines(link).count(),
                "quantity": tracked_text(_value(line, "qty")),
                "why": _value(line, "qty").reason or "",
                "used": line.quantity_source == "Takeoff",
            })  # fmt: skip
    offered = linkedtotals.choices(bid)
    context |= {
        "held": held, "lines": list(lines.values()), "item": item_id,
        "parts": [(p, offered[p], parts[p]) for p in PARTS],
        "warnings": linkedtotals.double_counted(bid),
    }  # fmt: skip
    return render(request, "takeoff/linked_totals.html", context, status=status)
