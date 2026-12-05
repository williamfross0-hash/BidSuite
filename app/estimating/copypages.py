"""Pages for "Start a new bid from a past bid" (design 7.3c, 4D.2, 11.2a; B84c).

/bids/new/copy/ – "Copy from a past bid": the person picks one version of a bid they may
open (any status) and ticks the groups to copy (every group but Risk prompts ticked,
copyfrom.DEFAULT_GROUPS). Only the version and the groups go into the wizard session;
the wizard then starts from copyfrom.copy_answers() screen by screen, and Start bid
calls copyfrom.start_copy() (which runs copygroups.copy_groups()).

/bids/<id>/copied/ – "Copied values": where the bid was copied from and to, and the
copied values still Not verified, each with a Confirm button (copygroups.confirm).

TODO(design): 7.3c "confirms or edits them on the step that uses them": no step is named
per copied group, so one list per bid holds them (B84c plan, standing approval).
TODO(design): 7.3c "any bid version they are allowed to see": the picker lists every
version of every bid the person may open, newest first, with no paging.
"""

import uuid
from typing import Any

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.companysettings import work_type_enabled
from app.core.models import User, WorkType
from app.estimating.copyfrom import (
    DEFAULT_GROUPS,
    GROUP_LABELS,
    CopyRefused,
    copied_from,
    copied_to,
    copy_answers,
    may_copy,
)
from app.estimating.copygroups import ConfirmRefused, confirm, unconfirmed
from app.estimating.models import COPY_GROUPS, Bid, BidCopy, BidVersion
from app.estimating.pages import _open_bid, _signed_in_user
from app.estimating.wizard import COPY, SESSION_KEY
from app.rules.status import BidStatus


def _versions(user: User) -> list[BidVersion]:
    bids = [b for b in Bid.objects.order_by("-created_at", "bid_no") if may_copy(user, b)]
    return [
        v
        for b in bids
        for v in BidVersion.objects.filter(bid=b).select_related("bid").order_by("-seq")
    ]


def _status(version: BidVersion) -> str:
    try:
        return BidStatus(version.status).value
    except ValueError:
        return version.status


@require_http_methods(["GET", "POST"])
def copy_start(request: HttpRequest) -> HttpResponse:
    """The first page of a copy: the version picker with the 7.3c group ticks."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    if not work_type_enabled(WorkType.CONSTRUCTION):
        return redirect("bid_new")
    error = ""
    chosen = list(DEFAULT_GROUPS)
    if request.method == "POST":
        chosen = [g for g in COPY_GROUPS if g in request.POST.getlist("groups")]
        picked = _uuid(request.POST.get("version", ""))
        version = None if picked is None else BidVersion.objects.filter(pk=picked).first()
        if version is None:
            error = "Choose the past bid version to copy from."
        else:
            try:
                copy_answers(user, version, chosen)  # access check; reads only
            except CopyRefused as exc:
                raise PermissionDenied(str(exc)) from None
            request.session[SESSION_KEY] = {COPY: {"version": str(version.pk), "groups": chosen}}
            return redirect("bid_start_screen", screen="basics")
    context = {
        "versions": [(v, _status(v)) for v in _versions(user)],
        "groups": [(g, GROUP_LABELS[g], g in chosen) for g in COPY_GROUPS],
        "error": error,
    }
    return render(request, "estimating/copy_start.html", context, status=400 if error else 200)


def _uuid(text: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(text)
    except ValueError:
        return None


def copy_links(user: User, bid: Bid) -> dict[str, Any]:
    """7.3c "copied to" / "copied from" for a bid page. A bid the viewer may not open is
    not named (11.2a: a CUI bid is found only by its team)."""
    source = copied_from(bid)
    to: list[tuple[BidCopy, bool]] = [(c, may_copy(user, c.new_bid)) for c in copied_to(bid)]
    return {
        "copied_from": source,
        "copied_from_open": source is not None and may_copy(user, source.source_bid),
        "copied_to": to,
        "to_confirm": len(unconfirmed(bid)),
        "group_labels": GROUP_LABELS,
    }


@require_http_methods(["GET", "POST"])
def copied_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """Copied values still to confirm, grouped by 7.3c group, and the copy records."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    if request.method == "POST":
        try:
            confirm(user, bid, request.POST.get("row", ""))
        except ConfirmRefused as exc:
            error = str(exc)
        else:
            return redirect("bid_copied", bid_id=bid.bid_id)
    rows = unconfirmed(bid)
    groups = [(GROUP_LABELS[g], [r for r in rows if r.group == g]) for g in COPY_GROUPS]
    context = {
        "bid": bid,
        "groups": [(label, items) for label, items in groups if items],
        "error": error,
        **copy_links(user, bid),
    }
    return render(request, "estimating/copied.html", context, status=400 if error else 200)
