"""State, local and commercial requirement pages (block B51c; design 7.4h, 11.2a, AT-ST1-3).

Both pages save only through the B51a/B51b services (statelocal, participation), which keep
the rules (bid team only, files of the bid, records never deleted). A refusal is listed on
the page (id="errors") with status 400; an action the person may not take is shown disabled
with the reason (11.2a). Only people who may open the bid open these pages (pages._open_bid:
outsiders and Administrators 403, signed-out visitors to the sign-in page).

- /bids/<uuid>/contract-terms/ (bid_contract_terms): the ten 7.4h items, each answered from
  the contract with a citation or left Unknown, and marked material (Y opens its T9 row);
  the step 3 hold at the top. On Federal and Defense bids the checklist is in the "Not
  applicable to this bid" group with its reason (11.2a).
- /bids/<uuid>/state-requirements/ (bid_state_requirements): state certifications (type,
  form-mapper form, statute citation, signer, signed file), participation goals with their
  listed firms, committed amounts and good-faith-effort records, and the result of release
  check 18 (participation.check18) in words. A T12 check 18 recorded N/A is shown in the
  "Not applicable to this bid" group with its reason.

TODO(design): 11.2a "One main action per page": the requirements page holds four records
(7.4h); "Add a state certification" is the main action, the other three are secondary forms.
TODO(design): 7.4h gives no input syntax for a goal or committed amount: B58c's (a number,
"Unknown" or "Known zero: <reason>"); a blank amount is Unknown.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating import participation, statelocal
from app.estimating.acceptance import Outcome
from app.estimating.capture import latest_version
from app.estimating.changepages import _files
from app.estimating.contracts import BidType
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    T9_MATERIAL,
    Bid,
    ParticipationGoal,
    ReleaseCheck,
    StateCertification,
)
from app.estimating.pages import _open_bid
from app.estimating.regpages import _listed, _tracked
from app.estimating.typedsnapshots import say
from app.forms import mapper
from app.rules.tracked import Tracked

TEAM_ONLY = "Only the bid team records these requirements (7.4h)."
NOT_THIS_TYPE = (
    "The contract-terms checklist is for State and local and Commercial bids (7.4h); "
    "this bid is {bid_type}."
)
MATERIAL_WORDS = {"Y": "Yes, material", "N": "No", "Unknown": "Not decided"}
OUTCOME_WORDS = {
    Outcome.PASSED: "Met",
    Outcome.FAILED: "Not met",
    Outcome.NOT_VERIFIED: "Not verified yet",
}


def _on_team(bid: Bid, user: User) -> bool:
    return user.pk in {u.pk for u in team_people(bid)}


def _post(request: HttpRequest) -> dict[str, str]:
    return {k: str(v).strip() for k, v in request.POST.items()}


def _seq(text: str) -> int:
    if not text.isdecimal():
        raise ValueError("choose a checklist item")
    return int(text)


@require_http_methods(["GET", "POST"])
def contract_terms_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The 7.4h contract-terms checklist (step 3, AT-ST3)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    applies = statelocal.applies(bid)
    not_applicable = "" if applies else NOT_THIS_TYPE.format(bid_type=BidType(bid.bid_type).label())
    blocked = not_applicable or ("" if _on_team(bid, user) else TEAM_ONLY)
    errors: list[str] = []
    data = _post(request) if request.method == "POST" else {}
    if request.method == "POST":
        try:
            if blocked:
                raise GridInputError({"": blocked})
            if data.get("action") == "seed":
                statelocal.seed(bid, by=user)
            else:
                statelocal.answer(bid, _seq(data.get("seq", "")), by=user,
                                  answer=data.get("answer", ""),
                                  citation=data.get("citation", ""),
                                  material=data.get("material", "Unknown"))  # fmt: skip
            return redirect("bid_contract_terms", bid_id=bid_id)
        except GridInputError as refused:
            errors = _listed(refused.errors)
        except ValueError as refused:
            errors = [str(refused)]
    context = {
        "bid": bid,
        "applies": applies,
        "not_applicable": not_applicable,
        "terms": statelocal.terms(bid),
        "reasons": statelocal.unanswered_material(bid),
        "material_words": MATERIAL_WORDS,
        "materials": T9_MATERIAL,
        "blocked": blocked,
        "errors": errors,
        "entered": data if errors else {},
    }
    return render(request, "estimating/contract_terms.html", context, status=400 if errors else 200)


@dataclass
class GoalRow:
    """One goal as the page shows it."""

    goal: ParticipationGoal
    amount: str
    committed: str
    words: str
    why: str
    firms: list[tuple[str, str, str]]
    efforts: list[tuple[str, str]]


def _goal_row(goal: ParticipationGoal) -> GoalRow:
    outcome, why = participation.goal_status(goal)
    firms = [
        (f.firm_name, say(getattr(f, "committed")), f.evidence.name)  # noqa: B009
        for f in goal.firms.select_related("evidence").order_by("created_at")
    ]
    efforts = [(e.description, e.evidence.name)
               for e in goal.efforts.select_related("evidence").order_by("created_at")]  # fmt: skip
    return GoalRow(goal, say(getattr(goal, "goal")), say(participation.committed(goal)),  # noqa: B009
                   OUTCOME_WORDS[outcome], why, firms, efforts)  # fmt: skip


def _amount(data: dict[str, str], name: str, what: str) -> Tracked:
    typed = _tracked(data.get(name, ""), data.get(f"{name}_source", ""), what, False, False)
    return typed if typed is not None else Tracked.unknown(f"{what} not entered")


def _save(bid: Bid, user: User, data: dict[str, str]) -> None:
    action = data.get("action", "certification")
    if action == "goal":
        participation.record_goal(bid, by=user, program=data.get("program", ""),
                                  goal=_amount(data, "goal", "Goal"),
                                  goal_text=data.get("goal_text", ""))  # fmt: skip
    elif action == "firm":
        amount = _amount(data, "committed", "Committed amount")
        participation.list_firm(bid, data.get("goal_id", ""), by=user,
                                firm_name=data.get("firm_name", ""),
                                evidence_id=data.get("evidence_id") or None,
                                committed=amount)  # fmt: skip
    elif action == "effort":
        participation.record_good_faith(bid, data.get("goal_id", ""), by=user,
                                        description=data.get("description", ""),
                                        evidence_id=data.get("evidence_id") or None)  # fmt: skip
    else:
        participation.record_certification(
            bid, by=user, cert_type=data.get("cert_type", ""),
            record_id=data.get("record_id") or None, form_id=data.get("form_id", ""),
            statute_citation=data.get("statute_citation", ""), signer=data.get("signer", ""),
            evidence_id=data.get("evidence_id") or None,
        )  # fmt: skip


@require_http_methods(["GET", "POST"])
def state_requirements_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """State certifications, participation goals and release check 18 (7.4h, AT-ST2)."""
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
            _save(bid, user, data)
            return redirect("bid_state_requirements", bid_id=bid_id)
        except GridInputError as refused:
            errors = _listed(refused.errors)
        except ValueError as refused:
            errors = [str(refused)]
    check = participation.check18(bid)
    row18 = ReleaseCheck.objects.filter(
        bid=bid, version=latest_version(bid), check_id=participation.CHECK_ID, result="N/A"
    ).first()
    goals = ParticipationGoal.objects.filter(bid=bid).order_by("created_at")
    context = {
        "bid": bid,
        "certs": StateCertification.objects.filter(bid=bid)
        .select_related("form", "evidence")
        .order_by("created_at"),
        "goals": [_goal_row(g) for g in goals],
        "check_words": OUTCOME_WORDS[check.outcome],
        "check": check,
        "check_na": row18,
        "forms": mapper.published(),
        "files": _files(bid),
        "blocked": blocked,
        "errors": errors,
        "entered": data if errors else {},
    }
    return render(
        request, "estimating/state_requirements.html", context, status=400 if errors else 200
    )
