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

B130 (owner request 2026-12-26: past bids, successful or not, as templates): the picker puts
the bids under their result in plain words, can be searched, offers the latest version first
with older ones folded, and opens with one bid chosen (?from=<bid>) from "Use as a template"
on that bid's page. Lessons learned are shown for reading, on the picker and on Copied values;
7.3c does not list them as copied, so they are not.
"""

import uuid
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.core.companysettings import work_type_enabled
from app.core.models import User, WorkType
from app.estimating.contracts import BidType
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
from app.estimating.models import COPY_GROUPS, Bid, BidCopy, BidVersion, Lesson
from app.estimating.pages import _open_bid, _signed_in_user
from app.estimating.wizard import COPY, SESSION_KEY, new_draft
from app.rules.status import BidStatus

# The picker's headings, in order: the bid's result in plain words (5.3 status).
RESULTS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("won", "Won", (BidStatus.AWARDED.value,)),
    ("lost", "Not won", (BidStatus.NOT_AWARDED.value,)),
    ("withdrawn", "Withdrawn", (BidStatus.WITHDRAWN.value,)),
    ("waiting", "Submitted, waiting for the result", (BidStatus.SUBMITTED.value,)),
    ("open", "Still being worked on", (BidStatus.HOLD.value, BidStatus.READY.value)),
)


# What each group carries over, in plain words (7.3c "What can be copied").
GROUP_WORDS = {
    "basics": "buyer, place, our role, partners, contract answers and information categories",
    "team": "the people and their roles, if they still hold them",
    "scope": "trade packages, who does what, cost codes and suppliers to invite",
    "estimate": "line descriptions, crews, production rates and markups, without quantities "
    "or prices",
    "wording": "assumptions, exclusions, clarifications and qualification text, as drafts",
    "risk": "the past risks as open rows to review, without probability, cost or decision; "
    "not ticked by default",
}


@dataclass(frozen=True)
class PastBid:
    """One bid on the picker: its latest version first, the older ones after it."""

    bid: Bid
    bid_type: str
    due: str  # in the bid's own time zone
    latest: tuple[BidVersion, str]
    older: tuple[tuple[BidVersion, str], ...]
    lessons: tuple[Lesson, ...]
    chosen: str  # the ID of the version to show ticked, or ""

    @property
    def older_chosen(self) -> bool:
        return any(str(v.version_id) == self.chosen for v, _status in self.older)


def lessons_of(bid: Bid) -> tuple[Lesson, ...]:
    return tuple(Lesson.objects.filter(bid=bid).order_by("lesson_id"))


def _matches(bid: Bid, words: list[str]) -> bool:
    text = f"{bid.bid_no} {bid.name} {bid.owner_agency} {bid.location}".casefold()
    return all(w in text for w in words)


def past_bids(user: User, query: str = "", chosen: str = "") -> list[tuple[str, list[PastBid]]]:
    """The bids the person may copy from, newest first, under their result."""
    words = query.casefold().split()
    found: dict[str, list[PastBid]] = {}
    for bid in Bid.objects.order_by("-created_at", "bid_no"):
        if not may_copy(user, bid) or not _matches(bid, words):
            continue
        versions = [(v, _status(v)) for v in BidVersion.objects.filter(bid=bid).order_by("-seq")]
        if versions:
            kind = BidType(bid.bid_type).label()
            due = f"{bid.due_utc.astimezone(ZoneInfo(bid.due_tz)):%Y-%m-%d}"
            found.setdefault(bid.status, []).append(
                PastBid(bid, kind, due, versions[0], tuple(versions[1:]), lessons_of(bid), chosen)
            )
    groups = [(t, [b for s in held for b in found.get(s, [])]) for _k, t, held in RESULTS]
    return [(title, bids) for title, bids in groups if bids]


def _template(user: User, ref: str) -> str:
    """?from=<bid>: the latest version of that bid, when the person may copy from it."""
    bid_id = _uuid(ref)
    bid = None if bid_id is None else Bid.objects.filter(pk=bid_id).first()
    if bid is None or not may_copy(user, bid):
        return ""
    version = BidVersion.objects.filter(bid=bid).order_by("-seq").first()
    return "" if version is None else str(version.version_id)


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
    error, query = "", request.GET.get("q", "").strip()
    chosen = list(DEFAULT_GROUPS)
    template = _template(user, request.GET.get("from", ""))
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
            copied = {"version": str(version.pk), "groups": chosen}
            draft = new_draft(request.session, {COPY: copied})
            url = reverse("bid_start_screen", args=["basics"])
            several = len(request.session[SESSION_KEY]) > 1
            return redirect(f"{url}?draft={draft}" if several else url)
    context = {
        "results": past_bids(user, query, template),
        "query": query,
        "any_bid": bool(query) and bool(past_bids(user)),
        "groups": [(g, GROUP_LABELS[g], g in chosen, GROUP_WORDS[g]) for g in COPY_GROUPS],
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
    links = copy_links(user, bid)
    source = links["copied_from"]
    groups = [(GROUP_LABELS[g], [r for r in rows if r.group == g]) for g in COPY_GROUPS]
    context = {
        "bid": bid,
        "groups": [(label, items) for label, items in groups if items],
        "error": error,
        **links,
        "lessons": lessons_of(source.source_bid) if links["copied_from_open"] else (),
    }
    return render(request, "estimating/copied.html", context, status=400 if error else 200)
