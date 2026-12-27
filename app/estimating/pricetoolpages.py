"""The two pricing buttons on the T6 and T10 lists (block B136; BS-009, BS-017; 7.6, 7.7).

- T6: "Add the company's standard rows" adds the bid's own copy of the company markup bases.
- T5: "Add an item that is not on the takeoff" makes a -EST item (BS-012, B138).
- T10: how indirects and markups are spread over the bid lines (Bid.alloc_method).
Each saves only through app.estimating.repricing, which keeps the rules (bid team, no guess).
"""

from __future__ import annotations

import uuid
from typing import Any

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_POST

from app.core.models import Item, User
from app.estimating import estimate, repricing
from app.estimating.grids import GridInputError
from app.estimating.models import ALLOC_METHODS, Bid
from app.estimating.pages import _open_bid


def tools(bid: Bid, key: str) -> dict[str, Any]:
    """What the list page shows above the rows; {} on every other list."""
    if key == "markups":
        return {"kind": key, "rates": [c for c, _, _ in repricing.standard_rates(bid)]}
    if key == "estimate":
        used = Item.objects.filter(bid_id=bid.bid_id).values_list("item_id", flat=True)
        return {"kind": key, "prefixes": sorted({i.split("-", 1)[0] for i in used})}
    if key == "bidform":
        return {"kind": key, "methods": ALLOC_METHODS, "method": bid.alloc_method}
    return {}


def _new_item(request: HttpRequest, bid: Bid, user: User) -> HttpResponse:
    """BS-012: make the -EST item, then open its estimate line with the ID filled in."""
    given = request.POST.get("prefix", ""), request.POST.get("description", "")
    try:
        item = estimate.new_est_item(bid, *given, by=user)
    except GridInputError as error:
        messages.error(request, "; ".join(error.errors.values()))
        return redirect("bid_grid", bid_id=bid.bid_id, key="estimate")
    start = {"item_id": item.item_id, "description": item.description}
    query = urlencode(start | {"quantity_source": "Calculated"})
    return redirect(f"{reverse('bid_grid_new', args=[bid.bid_id, 'estimate'])}?{query}")


@require_POST
def save_tools(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    if request.POST.get("action") == "item":
        return _new_item(request, bid, user)
    spread = request.POST.get("action") == "spread"
    try:
        if spread:
            method = request.POST.get("method", "")
            repricing.set_method(bid, method, by=user)
            said = (
                f"Indirects and markups are now spread {method[:1].lower()}{method[1:]}. BidSuite "
                "keeps them up to date."
                if method
                else "Allocated Indirects and Allocated Markup are typed on each line again."
            )
        else:
            added = repricing.add_standard_rows(bid, by=user)
            names = ", ".join(r.category for r in added)
            said = f"Added: {names}. Check each rate and base." if added else "Nothing to add."
        messages.success(request, said)
    except GridInputError as error:
        messages.error(request, "; ".join(error.errors.values()))
    return redirect("bid_grid", bid_id=bid.bid_id, key="bidform" if spread else "markups")
