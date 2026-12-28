"""The pages of bulk.py (block B161; bsbugs BS-086).

/bids/<uuid>/grids/<key>/paste/    rows copied from a spreadsheet, added together
/bids/<uuid>/release-checks/       every T12 result on one page, one Save
/bids/<uuid>/steps/start-ready/    POST: start every step that can start now
"""

import uuid

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from app.core.models import BidFile
from app.estimating import bulk, steps
from app.estimating.gridpages import _grid
from app.estimating.grids import GridInputError
from app.estimating.models import T12_RESULTS
from app.estimating.pages import _open_bid


@require_http_methods(["GET", "POST"])
def paste_page(request: HttpRequest, bid_id: uuid.UUID, key: str) -> HttpResponse:
    grid = _grid(key)
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    text, errors = str(request.POST.get("rows", "")), []
    if request.method == "POST":
        try:
            count = bulk.paste_rows(grid, bid, user, text)
        except GridInputError as exc:
            errors = list(exc.errors.values())
        else:
            messages.success(request, f"{count} row{'s' if count != 1 else ''} added.")
            return redirect("bid_grid", bid_id=bid_id, key=key)
    return render(request, "estimating/grid_paste.html", {
        "bid": bid, "grid": grid, "columns": bulk.columns(grid), "text": text, "errors": errors,
        "most": bulk.MOST,
    }, status=400 if errors else 200)  # fmt: skip


@require_http_methods(["GET", "POST"])
def release_checks_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    data = {k: str(v).strip() for k, v in request.POST.items()}
    saved, refused = 0, dict[str, str]()
    if request.method == "POST":
        saved, refused = bulk.record_checks(bid, user, data)
    kept = data if refused else {}
    files = BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False).order_by("name")
    rows = []
    for row in bulk.open_checks(bid):
        key, why = row.check_id, refused.get(row.check_id, "")
        rows.append((row, why, data.get(f"result_{key}", "") if why else "",
                     data.get(f"reason_{key}", "") if why else ""))  # fmt: skip
    return render(request, "estimating/release_checks.html", {
        "bid": bid, "rows": rows, "files": files, "results": T12_RESULTS, "saved": saved,
        "refused": refused, "posted": request.method == "POST",
        "evidence": kept.get("evidence", ""),
    }, status=400 if refused and not saved else 200)  # fmt: skip


@require_POST
def start_ready_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    try:
        started = bulk.start_ready(bid, user)
    except steps.StepRefused as refused:
        messages.error(request, f"Not started: {refused}.")
    else:
        named = ", ".join(str(n) for n in started)
        messages.success(
            request, f"Started: step {named}." if started else "No step can start now."
        )
    return redirect(f"{reverse('bid_page', args=[bid_id])}#steps")
