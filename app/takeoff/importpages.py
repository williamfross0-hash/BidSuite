"""Review and accept a takeoff workbook upload (design 8.7 "Review before anything changes"
and "After import"; block B40).

    /bids/<bid_id>/takeoff/workbook/upload/<file_id>/review/   GET, POST

GET shows the comparison (importreview.compare): rows added, changed with old and new value
per field, unchanged, edit conflicts side by side (program and upload) with Keep program or
Use upload, and missing rows with Keep or Mark superseded. confirm_bid=yes carries the
cross-bid confirmation from the upload page. POST accepts (importreview.accept; field
decide-<Item ID> per conflict or missing row), then reruns QA (8.4) and shows the new Item
IDs, the recomputed label and a fresh download of the workbook (B38b) with the new IDs.
Only the bid team opens the page (estimating.pages._open_bid).
"""

import uuid

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.estimating.pages import _open_bid
from app.takeoff import qa
from app.takeoff.importreview import (
    KEEP,
    PROGRAM,
    SUPERSEDE,
    UPLOAD,
    accept,
    compare,
)

PREFIX = "decide-"


@require_http_methods(["GET", "POST"])
def review_page(request: HttpRequest, bid_id: uuid.UUID, file_id: int) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    data = request.GET if request.method == "GET" else request.POST
    confirm = data.get("confirm_bid") == "yes"
    context: dict[str, object] = {
        "bid": bid, "confirm": confirm, "keep": KEEP, "supersede": SUPERSEDE,
        "program": PROGRAM, "upload": UPLOAD, "prefix": PREFIX,
    }  # fmt: skip
    status = 200
    if request.method == "POST":
        decisions = {k.removeprefix(PREFIX): data.get(k, "") for k in data if k.startswith(PREFIX)}
        try:
            context["record"] = accept(bid, file_id, by=user, decisions=decisions,
                                       confirm_bid=confirm)  # fmt: skip
            context["qa"] = qa.run(bid)  # 8.7 "After import": the QA runner reruns
        except ValueError as e:  # ImportRefused, or the file is not a current upload
            context["error"], status = str(e), 400
        context["chosen"] = decisions
    try:
        context["review"] = compare(bid, file_id, confirm_bid=confirm)
    except ValueError as e:
        context["error"], status = str(e), 404
    return render(request, "takeoff/import_review.html", context, status=status)
