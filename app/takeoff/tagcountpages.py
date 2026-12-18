"""The text-layer tag count page of one sheet (design 8.3a "Text-layer tag count"; B109c).

    /bids/<bid_id>/takeoff/sheets/<sheet_id>/tags/   GET, POST

B68b built the service (app.takeoff.tagcount) with no page. Ported from the standalone takeoff
app (8.8), where the viewer searches a tag and lists every match. This page searches the
sheet's text layer for a tag (action=search), lists each match with the text around it, and
lets the bid team tick or untick each one (action=decide, accept=yes|no) so legend and note
mentions are left out. Once every match is decided, action=apply saves one Count measurement
with the tag from the accepted matches and its Takeoff Detail line (B109a
measuredline.line_for), with the package, description and confidence the person chooses.
Nothing changes a takeoff line before apply. Only the bid team opens the page.

TODO(design): 8.3a also lists the search on the AI review page; that listing is not built.
"""

import uuid
from typing import Any
from urllib.parse import urlencode

from django.db import transaction
from django.db.models import Prefetch
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating.pages import _open_bid
from app.takeoff import tagcount
from app.takeoff.measuredline import line_for
from app.takeoff.measuring import MeasurementRefused
from app.takeoff.models import CONFIDENCE, Sheet, TagMatch, TagSearch
from app.takeoff.pages import CHOOSE, package_choices

ACCEPT = {"yes": True, "no": False}


def _search_of(sheet: Sheet, raw: str) -> TagSearch:
    row = TagSearch.objects.filter(sheet=sheet, pk=int(raw) if raw.isdecimal() else -1).first()
    if row is None:
        raise tagcount.TagCountRefused("not a tag search of this sheet")
    return row


@transaction.atomic
def _apply(sheet: Sheet, user: User, post: Any) -> str:
    row = _search_of(sheet, post.get("search", ""))
    confidence = post.get("confidence", "")
    if confidence not in CONFIDENCE:
        raise tagcount.TagCountRefused(f"confidence must be one of: {', '.join(CONFIDENCE)}")
    saved = tagcount.apply(row, package=post.get("package", "").strip(),
                           description=post.get("description", ""), by=user)  # fmt: skip
    if saved is None:
        return f"{row.tag}: no match was accepted, so nothing was saved."
    line = line_for(saved, confidence=confidence, by=user)
    return f"{row.tag}: {len(saved.geometry['marks'])} counted as {line.item_id}."


def _do(sheet: Sheet, user: User, post: Any) -> str:
    action = post.get("action", "")
    if action == "search":
        row = tagcount.search(sheet, post.get("tag", ""), by=user)
        return f"{row.tag}: {row.matches.count()} match(es) found; tick the ones to count."
    if action == "decide":
        accepted = ACCEPT.get(post.get("accept", ""))
        raw = post.get("match", "")
        match = TagMatch.objects.filter(
            search__sheet=sheet, pk=int(raw) if raw.isdecimal() else -1
        ).first()
        if match is None or accepted is None:
            raise tagcount.TagCountRefused("choose a match of this sheet and Count or Leave out")
        tagcount.decide(match, accepted, by=user)
        return f"Match {match.row_no}: {tagcount.DECISIONS[accepted]}."
    if action == "apply":
        return _apply(sheet, user, post)
    raise tagcount.TagCountRefused("unknown action")


def _context(sheet: Sheet, **extra: object) -> dict[str, object]:
    choices, chosen = package_choices(sheet.bid)
    searches = list(
        TagSearch.objects.filter(sheet=sheet)
        .select_related("measurement")
        .prefetch_related(Prefetch("matches", queryset=TagMatch.objects.order_by("row_no")))
        .order_by("-created_at", "-pk")
    )
    return {"bid": sheet.bid, "sheet": sheet, "searches": searches, "packages": choices,
            "package": chosen, "choose": CHOOSE, "confidences": CONFIDENCE} | extra  # fmt: skip


@require_http_methods(["GET", "POST"])
def tag_count_page(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = Sheet.objects.filter(bid=bid, pk=sheet_id).select_related("bid").first()
    if sheet is None:
        raise Http404
    if request.method == "GET":
        return render(request, "takeoff/tagcount.html",
                      _context(sheet, note=request.GET.get("saved", "")))  # fmt: skip
    try:
        note = _do(sheet, user, request.POST)
    except (tagcount.TagCountRefused, MeasurementRefused) as e:
        return render(request, "takeoff/tagcount.html", _context(sheet, error=str(e)), status=400)
    url = reverse("takeoff_tag_count", args=[bid.bid_id, sheet.pk])
    return redirect(f"{url}?{urlencode({'saved': note})}")
