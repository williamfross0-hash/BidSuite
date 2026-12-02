"""The "Use ROM as plug" dialog of the ROM tab (block B55c2; design 7.4g §6 and §10, 4D.5
G-13, 11.2a).

    /bids/<bid_id>/quotes/rom/<rom_id>/plug/   one plug ROM: the quote cutoff, the Bid
                                               Manager's early approval, "Use as plug",
                                               the approvals still needed, "Carry the new
                                               figure" after a recompute

The page offers one main action, chosen by where the plug stands (11.2a):

1. before the T3 quote cutoff (or with no cutoff: Unknown) and no Bid Manager record:
   "Allow this plug before the quote cutoff" (romplug.approve_early);
2. no plug yet: "Use this ROM as the package's plug" (romplug.use_as_plug);
3. the T5 line no longer carries the ROM's likely total (after a recompute): "Carry the
   new figure into the estimate" (romplug.carry_again);
4. approvals missing for the current figures: "Approve the plug" (romplug.approve).

An action the person may not take is shown disabled with the reason. Every refusal is
listed on the page (status 400), never shown as an error. A ROM is internal (7.4g §4):
the page has no download and nothing here is marked for release (AT-ROM8).
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import BidFile, User
from app.estimating import romestimate as r
from app.estimating import romplug
from app.estimating.grids import GridInputError, team_people, tracked_text
from app.estimating.models import (
    Bid,
    EstimateLine,
    RomEstimate,
    RomPlug,
    RomPlugApproval,
    ScopeAssignment,
)
from app.estimating.pages import _open_bid
from app.estimating.release import latest_version
from app.estimating.rompages import STATUS_WORDS, _messages
from app.rules.tracked import Tracked

ACTIONS = ("early", "use", "carry", "approve")


def _files(bid: Bid) -> list[BidFile]:
    """The bid's current files: the choices for an approval's evidence file."""
    rows = BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False)
    return list(rows.order_by("-uploaded_at", "-file_id"))


def _cutoff_words(bid: Bid) -> tuple[str, str]:
    moment = romplug.quote_cutoff(bid)
    if moment is None:
        return "Unknown", "no T3 Quote Cutoff date and time zone on this bid"
    if romplug.cutoff_passed(bid):
        return "Yes", f"the quote cutoff was {moment:%Y-%m-%d %H:%M %Z}"
    return "Not yet", f"the quote cutoff is {moment:%Y-%m-%d %H:%M %Z}"


def _carried(rom: RomEstimate, plug: RomPlug) -> bool:
    """True while the plug's T5 line carries the ROM's current likely total."""
    line = EstimateLine.objects.filter(bid=rom.bid, item_id=plug.item_id).first()
    likely: Tracked = getattr(rom, "total_likely")  # noqa: B009
    sub: Tracked | None = getattr(line, "sub_cost", None)
    return sub is not None and (sub.value, sub.source_ref) == (
        likely.value,
        romplug.source(rom.rom_id),
    )


def _main(user: User, rom: RomEstimate, plug: RomPlug | None, state: str) -> dict[str, Any]:
    """The page's one main action: (action, label, why it is disabled or "")."""
    bid = rom.bid
    team = user.pk in {u.pk for u in team_people(bid)}
    if state == "Stale":
        why = "the ROM is out of date: recompute it on the ROM tab first (AT-ROM7)"
        return {"action": "", "label": "Nothing to do here yet", "why": why}
    if plug is None:
        if rom.purpose != "Plug" or state != "Draft":
            why = f"only a current Draft ROM built for a plug can be used (this one is {state})"
            return {"action": "", "label": "Use this ROM as the package's plug", "why": why}
        early = RomPlugApproval.objects.filter(
            bid=bid, version=rom.version, rom_id=rom.rom_id, designation=romplug.BID_MANAGER
        ).exists()
        if not romplug.cutoff_passed(bid) and not early:
            held = romplug._holds(bid, user, romplug.BID_MANAGER)
            why = "" if held else "only the bid's Bid Manager can allow a plug before the cutoff"
            return {"action": "early", "label": "Allow this plug before the quote cutoff",
                    "why": why}  # fmt: skip
        why = "" if team else "only the bid team may use a ROM as a plug"
        return {"action": "use", "label": "Use this ROM as the package's plug", "why": why}
    if not _carried(rom, plug):
        why = "" if team else "only the bid team may carry the plug into the estimate"
        return {"action": "carry", "label": "Carry the new figure into the estimate", "why": why}
    needed, _, have = romplug.approval_state(rom)
    missing = needed - have
    if not missing:
        return {"action": "", "label": "Plug approved", "why": ""}
    mine = any(romplug._holds(bid, user, d) for d in missing)
    why = "" if mine else f"waiting for: {', '.join(sorted(missing))} (not you on this bid)"
    return {"action": "approve", "label": "Approve the plug", "why": why}


def _context(user: User, rom: RomEstimate, errors: list[str], values: Any) -> dict[str, Any]:
    bid = rom.bid
    plug = RomPlug.objects.filter(bid=bid, version=rom.version, rom_id=rom.rom_id).first()
    state = r.status(rom)
    plug_value, exposure = romplug.figures(rom)
    cutoff, cutoff_note = _cutoff_words(bid)
    needed, why, have = romplug.approval_state(rom)
    approvals = RomPlugApproval.objects.filter(
        bid=bid, version=rom.version, rom_id=rom.rom_id
    ).select_related("person", "evidence")
    prefix = f"plug {rom.rom_id}:"
    return {
        "bid": bid,
        "rom": rom,
        "plug": plug,
        "status": state,
        "status_words": STATUS_WORDS.get(state, state),
        "plug_value": tracked_text(plug_value),
        "exposure": tracked_text(exposure),
        "cutoff": cutoff,
        "cutoff_note": cutoff_note,
        "holds": [
            p.split(":", 1)[1].strip() for p in romplug.problems(bid) if p.startswith(prefix)
        ],
        "needed": sorted(needed),
        "materiality": why,
        "have": sorted(have),
        "approvals": approvals.order_by("on", "designation"),
        "main": _main(user, rom, plug, state),
        "files": _files(bid),
        "items": ScopeAssignment.objects.filter(
            bid=bid, version=rom.version, package_id=rom.package_id
        ).order_by("item_id"),
        "people": team_people(bid),
        "errors": errors,
        "values": values,
    }


def _person(bid: Bid, value: str, what: str) -> User:
    found = next((u for u in team_people(bid) if str(u.pk) == value), None)
    if found is None:
        raise GridInputError({what: "choose a person of the bid team"})
    return found


def _act(user: User, rom: RomEstimate, data: Any) -> None:
    """Run the chosen action; refusals raise GridInputError (shown on the page)."""
    action, file_id = data.get("action", ""), data.get("file_id", "")
    plug = RomPlug.objects.filter(bid=rom.bid, version=rom.version, rom_id=rom.rom_id).first()
    if action == "early":
        romplug.approve_early(rom, by=user, file_id=file_id)
    elif action == "use":
        try:
            deadline = date.fromisoformat(data.get("deadline", "").strip())
        except ValueError:
            raise GridInputError({"deadline": "write the deadline as YYYY-MM-DD"}) from None
        romplug.use_as_plug(
            rom,
            by=user,
            item_id=data.get("item_id", "").strip(),
            risk_id=data.get("risk_id", ""),
            risk_owner=_person(rom.bid, data.get("risk_owner", ""), "risk_owner"),
            open_item_owner=_person(rom.bid, data.get("open_item_owner", ""), "open_item_owner"),
            deadline=deadline,
        )
    elif plug is None:
        raise GridInputError({"": "use the ROM as a plug first"})
    elif action == "carry":
        romplug.carry_again(plug, by=user)
    else:
        romplug.approve(plug, by=user, file_id=file_id)


@require_http_methods(["GET", "POST"])
def plug_dialog(request: HttpRequest, bid_id: uuid.UUID, rom_id: str) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    rom = RomEstimate.objects.filter(bid=bid, version=latest_version(bid), rom_id=rom_id).first()
    if rom is None:
        raise Http404("no such ROM on the latest bid version")
    errors: list[str] = []
    if request.method == "POST":
        if request.POST.get("action", "") not in ACTIONS:
            errors = ["choose one of the actions on this page"]
        else:
            try:
                _act(user, rom, request.POST)
            except GridInputError as exc:
                errors = _messages(exc)
            else:
                return redirect(request.path)
        rom.refresh_from_db()
    context = _context(user, rom, errors, request.POST)
    return render(request, "estimating/rom_plug.html", context, status=400 if errors else 200)
