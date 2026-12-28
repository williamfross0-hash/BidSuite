"""Entry pages for wage decisions (block B59d2; design 4D.4 C, 7.4d, 4D.5 G-5, 11.2a).

Both pages save only through app.estimating.wagedecisions (B59b), which keeps the rules (bid
team, latest version, the Contracts Lead's determination, the modification chain). A refusal
is listed on the page (id="errors") with status 400; an action the person may not take is
shown disabled with the reason (11.2a). Only people who may open the bid open these pages
(pages._open_bid → 403).

- /bids/<uuid>/wage-decisions/ (bid_wage_decisions): the latest version's decisions with
  label, status in words, checked or Not verified, applies_to and what each supersedes; the
  G-5 reasons at the top; "Add a wage decision" → wagedecisions.add_decision.
- /bids/<uuid>/wage-decisions/<uuid>/ (bid_wage_decision): the decision's classification
  rates; "Add a classification rate" → add_rate (main action); "Record the check" →
  record_check; "Receive a modification" → receive_modification, then the steps reopened and
  the lines flagged (reprice_lines); "Record the determination" → determine, disabled for
  anyone who is not the bid's Contracts Lead.
- B51c (7.4h, AT-ST1): the list adds the issuing authority (Federal, State, Local) and the
  authority's reference; a State or Local decision's page shows whether the state or local
  act applies (wagedecisions.applicability) and links its regulatory check
  ("Link the applicability check" → link_applicability).

TODO(design): 11.2a "One main action per page": 4D.4 C puts the rates, the check, the
modification and the determination on one decision; "Add a classification rate" is the main
action and the other three are secondary forms on the same page.
TODO(design): 4D.4 C gives no input syntax for base rate and fringe: a number above 0,
"Unknown" or "Known zero: <reason>" with a source (B58c's parser); a blank part keeps the
stored value of an existing classification and is refused for a new one.
TODO(design): 7.4d statuses have no plain words: STATUS_WORDS below; 4D.4 C
construction_type "other as published" is free text with the four named values suggested.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating import estimate
from app.estimating import wagedecisions as wd
from app.estimating.capture import latest_version
from app.estimating.changepages import _files
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    WD_AUTHORITIES,
    Bid,
    ChangeEvent,
    ChangeTrigger,
    RegulatoryCheck,
    WageDecision,
    WageRate,
)
from app.estimating.pages import _open_bid
from app.estimating.regpages import _date, _listed, _tracked
from app.estimating.typedsnapshots import say
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

STATUS_WORDS = {
    "Proposed": "Proposed, not yet governing",
    "Governing": "Governs this bid",
    "Superseded": "Replaced",
    "NotApplicable": "Not applicable",
}
CONSTRUCTION_TYPES = ("Building", "Heavy", "Highway", "Residential")
TEAM_ONLY = "Only the bid team records wage decisions."
LEAD_ONLY = "Only the bid's Contracts Lead records the determination (7.4d rule 2)."


@dataclass
class Row:
    """One decision as the list shows it."""

    decision: WageDecision
    label: str
    words: str
    checked: str
    supersedes: str


def _row(d: WageDecision) -> Row:
    checked = (
        f"Checked by {d.checked_by.get_full_name() or d.checked_by.username} on {d.checked_date}"
        if d.checked_by is not None and d.checked_date is not None
        else "Not verified"
    )
    before = wd.label(d.supersedes) if d.supersedes is not None else ""
    return Row(d, wd.label(d), STATUS_WORDS.get(d.status, d.status), checked, before)


def _on_team(bid: Bid, user: User) -> bool:
    return user.pk in {u.pk for u in team_people(bid)}


def _post(request: HttpRequest) -> dict[str, str]:
    return {k: str(v).strip() for k, v in request.POST.items()}


@require_http_methods(["GET", "POST"])
def wage_decisions_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The latest version's wage decisions and "Add a wage decision" (4D.4 C, 7.4d)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    blocked = "" if _on_team(bid, user) else TEAM_ONLY
    errors: list[str] = []
    data = _post(request) if request.method == "POST" else {}
    if request.method == "POST":
        try:
            if blocked:
                raise GridInputError({"": blocked})
            if data.get("action") in ("none-applies", "withdraw-none"):  # B148 (BS-058)
                change = (
                    wd.record_not_applicable
                    if data["action"] == "none-applies"
                    else wd.withdraw_not_applicable
                )
                change(bid, by=user, reason=data.get("reason", ""))
                return redirect("bid_wage_decisions", bid_id=bid_id)
            if data.get("action") in ("link", "map"):  # B139 (BS-011)
                if data["action"] == "link":
                    done = wd.link_lines(bid, by=user)
                    messages.success(request, f"{len(done)} lines updated: {', '.join(done)}")
                else:
                    name, kind = data.get("wage_class", ""), data.get("classification", "")
                    wd.map_class(bid, name, kind, by=user)
                    messages.success(request, f"{name} is {kind}. Its lines are priced again.")
                return redirect("bid_wage_decisions", bid_id=bid_id)
            published = _date(data.get("published_date", ""), "published date")
            made = wd.add_decision(
                bid,
                by=user,
                identifier=data.get("identifier", ""),
                modification_no=data.get("modification_no", ""),
                locality=data.get("locality", ""),
                construction_type=data.get("construction_type", ""),
                applies_to=data.get("applies_to", ""),
                source_url=data.get("source_url", ""),
                source_doc_id=data.get("source_doc_id", ""),
                published_date=published,
                issuing_authority=data.get("issuing_authority", "Federal"),
                authority_ref=data.get("authority_ref", ""),
            )
            return redirect("bid_wage_decision", bid_id=bid_id, wd_id=made.wd_id)
        except GridInputError as refused:
            errors = _listed(refused.errors)
        except ValueError as refused:
            errors = [str(refused)]
    governing = wd.governing(bid)
    context = {
        "bid": bid,
        "version": latest_version(bid),
        "rows": [_row(d) for d in wd.decisions(bid)],
        "reasons": wd.problems(bid),
        "none_applies": estimate.none_applies(bid),
        "lead_blocked": "" if wd.is_contracts_lead(bid, user) else wd.LEAD_RECORDS,
        "governing": governing,
        "governing_label": "" if governing is None else wd.label(governing),
        "to_link": wd.to_link(bid),
        "unmapped": wd.unmapped(bid),
        "mapped": sorted(wd.class_map(bid).items()),
        "classifications": (
            [] if governing is None else sorted(r.classification for r in governing.rates.all())
        ),
        "types": CONSTRUCTION_TYPES,
        "authorities": WD_AUTHORITIES,
        "blocked": blocked,
        "errors": errors,
        "entered": data if errors else {},
    }
    return render(request, "estimating/wage_decisions.html", context, status=400 if errors else 200)


def _rate_value(data: dict[str, str], part: str, old: WageRate | None, what: str) -> Tracked:
    typed = _tracked(data.get(part, ""), data.get(f"{part}_source", ""), what, False, False)
    if typed is not None:
        return typed
    if old is None:
        raise ValueError(f'{what}: enter a number, "Unknown" or "Known zero: <reason>"')
    stored: Tracked = getattr(old, part)
    return stored


def _add_rate(d: WageDecision, user: User, data: dict[str, str]) -> None:
    name = data.get("classification", "")
    old = WageRate.objects.filter(decision=d, classification=name).first()
    base = _rate_value(data, "base_rate", old, "Base rate")
    fringe = _rate_value(data, "fringe", old, "Fringe")
    wd.add_rate(d, name, by=user, base_rate=base, fringe=fringe)


def _timing(bid: Bid, d: WageDecision, check_id: str) -> RegulatoryCheck | None:
    if not check_id:
        return None
    try:
        return RegulatoryCheck.objects.filter(bid=bid, version_id=d.version_id,
                                              check_id=uuid.UUID(check_id)).first()  # fmt: skip
    except ValueError:
        return None


def _applicability(d: WageDecision) -> str:
    """7.4h in words: whether the state or local act applies (AT-ST1)."""
    marker, why = wd.applicability(d)
    return "Applies: checked" if marker is Marker.NONE else f"Not verified: {why}"


@dataclass
class Received:
    """What "Receive a modification" did (7.4d rule 3)."""

    decision: WageDecision
    label: str
    reopened: list[int]
    flagged: list[str]


def _receive(bid: Bid, d: WageDecision, user: User, data: dict[str, str]) -> Received:
    if not _on_team(bid, user):
        raise GridInputError({"": TEAM_ONLY})  # receive_modification checks through add_decision
    new = wd.receive_modification(
        d,
        by=user,
        modification_no=data.get("modification_no", ""),
        published_date=_date(data.get("published_date", ""), "published date"),
        source_doc_id=data.get("source_doc_id", ""),
    )
    change = (
        ChangeEvent.objects.filter(bid=bid, trigger=ChangeTrigger.WAGE_CHANGE)
        .order_by("-created_at")
        .first()
    )
    reopened = list(change.steps_reopened) if change is not None else []
    return Received(new, wd.label(new), reopened, wd.reprice_lines(bid))


@require_http_methods(["GET", "POST"])
def wage_decision_page(request: HttpRequest, bid_id: uuid.UUID, wd_id: uuid.UUID) -> HttpResponse:
    """One decision: rates, check, modification and the Contracts Lead's determination."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    d = WageDecision.objects.filter(bid=bid, wd_id=wd_id).select_related("supersedes").first()
    if d is None:
        raise Http404("no such wage decision on this bid")
    blocked = "" if _on_team(bid, user) else TEAM_ONLY
    lead_blocked = blocked or ("" if wd.is_contracts_lead(bid, user) else LEAD_ONLY)
    errors: list[str] = []
    received: Received | None = None
    data = _post(request) if request.method == "POST" else {}
    action = data.get("action", "rate")
    if request.method == "POST":
        try:
            if blocked:
                raise GridInputError({"": blocked})
            if action == "check":
                wd.record_check(d, by=user, checked_date=_date(data.get("checked_date", ""),
                                                               "checked date"))  # fmt: skip
            elif action == "modification":
                received = _receive(bid, d, user, data)
            elif action == "applicability":
                found = _timing(bid, d, data.get("applicability_check", ""))
                if found is None:
                    raise GridInputError({"applicability_check": "choose a regulatory check"})
                wd.link_applicability(d, found, by=user)
            elif action == "determine":
                timing = _timing(bid, d, data.get("timing_check", ""))
                wd.determine(d, by=user, authority=data.get("authority", ""),
                             file_id=data.get("file_id", ""), timing_check=timing)  # fmt: skip
            else:
                _add_rate(d, user, data)
            if received is None:
                return redirect("bid_wage_decision", bid_id=bid_id, wd_id=wd_id)
        except GridInputError as refused:
            errors = _listed(refused.errors)
        except ValueError as refused:
            errors = [str(refused)]
        d.refresh_from_db()
    rates = [
        (r.classification, say(getattr(r, "base_rate")), say(getattr(r, "fringe")))  # noqa: B009
        for r in WageRate.objects.filter(decision=d).order_by("classification")
    ]
    context = {
        "bid": bid,
        "version": latest_version(bid),
        "d": d,
        "row": _row(d),
        "rates": rates,
        "successors": [wd.label(s) for s in d.successors.all()],
        "reasons": [r for r in wd.problems(bid) if wd.label(d) in r],
        "files": _files(bid),
        "timing_checks": RegulatoryCheck.objects.filter(
            bid=bid, version_id=d.version_id, subject_type="WageDecision"
        ).order_by("citation"),
        "is_modification": d.supersedes_id is not None,
        "state_local": d.issuing_authority in wd.STATE_LOCAL,
        "applicability": _applicability(d),
        "blocked": blocked,
        "lead_blocked": lead_blocked,
        "received": received,
        "action": action,
        "carried": wd.carried(d),
        "errors": errors,
        "entered": data if errors else {},
    }
    return render(request, "estimating/wage_decision.html", context, status=400 if errors else 200)
