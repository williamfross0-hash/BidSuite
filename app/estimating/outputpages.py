"""The bid's Outputs page (design 7.9 Outputs, 4C; block B63b1).

/bids/<uuid>/outputs/: one Generate button per output for the bid's latest version, and
every output generated so far with its version, date and a link to its Documents-page
download (4C). Creator and team only, as on every bid page; refusals answer 400.
"""

import uuid

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.estimating import outputs
from app.estimating.outputs import OutputRefused
from app.estimating.pages import _open_bid
from app.estimating.release import latest_version


@require_http_methods(["GET", "POST"])
def outputs_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: tuple[str, ...] = ()
    made = None
    status = 200
    if request.method == "POST":
        try:
            made = outputs.generate(bid, str(request.POST.get("kind", "")), by=user)
        except OutputRefused as exc:
            errors, status = (str(exc),), 400
    context = {
        "bid": bid,
        "version": latest_version(bid),
        "kinds": list(outputs.WORDS.items()),
        "words": outputs.WORDS,
        "rows": outputs.outputs_for(bid),
        "made": made,
        "errors": errors,
    }
    return render(request, "estimating/outputs.html", context, status=status)
