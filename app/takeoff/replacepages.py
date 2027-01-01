"""Replace earlier sheets with a revised set (design 8.9.5, 8.3; T16e).

    /bids/<bid_id>/takeoff/register/replace/<file_id>/    GET, POST

GET lists the file's sheets with the register sheet each would replace (replaceset.rows), the
register sheets no new sheet replaces, and the sheets already replaced with their comparison.
POST saves the pairs the person left or chose, all or none. Any bid team member may, as on
the Sheet Register (8.3).
"""

import uuid
from typing import Any
from urllib.parse import urlencode

from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import BidFile
from app.estimating.pages import _open_bid
from app.takeoff import register, replaceset
from app.takeoff.models import Sheet


def _pairs(post: Any, new: list[Sheet]) -> dict[int, tuple[int, str]]:
    whole, pairs = post.get("revision_tag", "").strip(), {}
    for sheet in new:
        raw = post.get(f"old-{sheet.pk}", "")
        if not raw:
            continue
        if not raw.isdecimal():
            raise replaceset.SetRefused("choose a sheet of the register")
        pairs[sheet.pk] = (int(raw), post.get(f"tag-{sheet.pk}", "").strip() or whole)
    return pairs


@require_http_methods(["GET", "POST"])
def replace_set(request: HttpRequest, bid_id: uuid.UUID, file_id: int) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    file = get_object_or_404(BidFile, pk=file_id, bid_ref=str(bid.bid_id), sheets__page=1)
    new, error = replaceset.new_sheets(bid, file), ""
    if request.method == "POST":
        try:
            pairs = _pairs(request.POST, new)
            moved = replaceset.replace(bid, file, pairs, by=user)
            count = f"{len(pairs)} sheet(s) replaced."
            note = f"{count} {moved} line(s) moved and flagged for re-measure."
            return redirect(f"{request.path}?{urlencode({'saved': note})}")
        except (replaceset.SetRefused, register.RegisterRefused) as e:
            error = str(e)
    old = replaceset.old_sheets(bid, file)
    try:
        rows = replaceset.rows(new, old)
    except register.RegisterRefused as e:
        rows, error = [replaceset.Row(s) for s in new], error or str(e)
    matched = {r.old.pk for r in rows if r.old is not None}
    context = {
        "bid": bid,
        "file": file,
        "rows": [
            (r, request.POST.get(f"old-{r.new.pk}", str(r.old.pk if r.old else "")),
             request.POST.get(f"tag-{r.new.pk}", ""))
            for r in rows
        ],
        "tag": request.POST.get("revision_tag", ""),
        "old": [(s, str(s.pk)) for s in old],
        "left": [s for s in old if s.pk not in matched],
        "matched": len(matched),
        "done": replaceset.replaced(bid, file),
        "note": request.GET.get("saved", ""),
        "error": error,
    }  # fmt: skip
    return render(request, "takeoff/replace_set.html", context, status=400 if error else 200)
