"""The Upload checks page (design 7.8a "Addendum and duplicate detection"; B91a).

B81a built the service (app.estimating.uploadchecks): every upload to a bid is compared with
the bid's documents; a duplicate is shown and never registered twice, and a file that names
an addendum, an amendment, an SF 30 or a new revision of a registered document is proposed
for the document register (T2). This page lists the checks, newest first, and lets the
bid's Bid Coordinator confirm a proposal (new Doc ID and marking) or dismiss it with a
reason. The service refuses anyone else. The EST-13 offer for each proposal stays on the
AI page.

B132: the page also lists the bid's files that are not in the document register yet, one line
each (Doc ID, type, revision, marking), and registers every filled line at once with the T2
grid's own save (grids.save_row), so its checks are the same. A line with no Doc ID is left.

TODO(design): 7.8a names no page; it opens from the bid page and the Documents page link.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.fixes import grid_fixes
from app.core.models import BidFile, User
from app.estimating import uploadchecks
from app.estimating.grids import GRIDS, GridInputError, save_row
from app.estimating.models import MARKINGS, Bid, Document, UploadCheck
from app.estimating.pages import _open_bid

FIELDS = ("doc_id", "title", "document_type", "revision", "marking")


@dataclass(frozen=True)
class Line:
    """One file to register, with what was typed for it and what is wrong with it."""

    file: BidFile
    received: str
    typed: dict[str, str]
    error: str


def _lines(
    bid: Bid, files: list[BidFile], post: Mapping[str, str], errors: dict[int, str]
) -> list[Line]:
    return [
        Line(f, uploadchecks.received_on(bid, f),
             {n: post.get(f"{n}-{f.file_id}", "") for n in FIELDS}, errors.get(f.file_id, ""))
        for f in files
    ]  # fmt: skip


def register_files(bid: Bid, user: User, post: Mapping[str, str]) -> tuple[int, dict[int, str]]:
    """Add every line with a Doc ID to T2; returns how many were added and, per file, why a
    line was not. A line that is refused does not stop the others."""
    grid, plain_and_used = GRIDS["documents"], uploadchecks.unregistered(bid)
    added, errors = 0, {}
    for file in [f for group in plain_and_used for f in group]:
        typed = {n: post.get(f"{n}-{file.file_id}", "").strip() for n in FIELDS}
        if not typed["doc_id"]:
            if any(typed.values()):
                errors[file.file_id] = "Enter a Doc ID, or clear this line to leave it for later."
            continue
        data = typed | {
            "attachment": str(file.file_id),
            "date_received": uploadchecks.received_on(bid, file),
        }
        try:
            save_row(grid, bid, user, data)
        except GridInputError as refused:
            errors[file.file_id] = " ".join(grid_fixes(grid.columns, refused.errors).values())
        else:
            added += 1
    return added, errors


@require_http_methods(["GET", "POST"])
def upload_checks_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    line_errors: dict[int, str] = {}
    post: Mapping[str, str] = {}
    if request.method == "POST" and request.POST.get("action") == "register":
        post = {k: str(v) for k, v in request.POST.items()}
        added, line_errors = register_files(bid, user, post)
        if added:
            words = "file" if added == 1 else "files"
            messages.success(request, f"{added} {words} added to the document register.")
        elif not line_errors:
            error = "type a Doc ID beside at least one file."
        if not line_errors and not error:
            return redirect("bid_upload_checks", bid_id=bid.bid_id)
    elif request.method == "POST":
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
    plain, used = uploadchecks.unregistered(bid)
    types = Document.objects.filter(bid=bid).exclude(document_type="")
    context = {
        "bid": bid,
        "rows": rows,
        "waiting": sum(1 for r in rows if r.status == uploadchecks.PROPOSED),
        "markings": MARKINGS,
        "error": error,
        "to_register": _lines(bid, plain, post, line_errors),
        "used": _lines(bid, used, post, line_errors),
        "types": sorted(set(types.values_list("document_type", flat=True))),
    }
    return render(
        request,
        "estimating/upload_checks.html",
        context,
        status=400 if error or line_errors else 200,
    )
