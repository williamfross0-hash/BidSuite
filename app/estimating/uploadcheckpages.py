"""The Upload checks page (design 7.8a "Addendum and duplicate detection"; B91a).

B81a built the service (app.estimating.uploadchecks): every upload to a bid is compared with
the bid's documents; a duplicate is shown and never registered twice, and a file that names
an addendum, an amendment, an SF 30 or a new revision of a registered document is proposed
for the document register (T2). This page lists the checks, newest first, and lets the
bid's Bid Coordinator confirm a proposal (new Doc ID and marking) or dismiss it with a
reason. The service refuses anyone else. The EST-13 offer for each proposal stays on the
AI page.

TODO(design): 7.8a names no page; it opens from the bid page and the Documents page link.
"""

import uuid

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.estimating import uploadchecks
from app.estimating.models import MARKINGS, UploadCheck
from app.estimating.pages import _open_bid


@require_http_methods(["GET", "POST"])
def upload_checks_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    if request.method == "POST":
        form = request.POST
        row = UploadCheck.objects.filter(bid=bid, pk=form.get("check", "").strip() or 0).first()
        try:
            if row is None:
                raise uploadchecks.CheckRefused("Not an upload check of this bid.")
            if form.get("action") == "confirm":
                uploadchecks.confirm(
                    row, user, doc_id=form.get("doc_id", ""), marking=form.get("marking", "")
                )
            elif form.get("action") == "dismiss":
                uploadchecks.dismiss(row, user, form.get("reason", ""))
            else:
                raise uploadchecks.CheckRefused("Choose Register or Dismiss.")
            return redirect("bid_upload_checks", bid_id=bid.bid_id)
        except uploadchecks.CheckRefused as refused:
            error = str(refused)
    rows = uploadchecks.checks(bid)
    context = {
        "bid": bid,
        "rows": rows,
        "waiting": sum(1 for r in rows if r.status == uploadchecks.PROPOSED),
        "markings": MARKINGS,
        "error": error,
    }
    return render(request, "estimating/upload_checks.html", context, status=400 if error else 200)
