"""The award setup page (block B124; bsbugs BS-040; design 7.12, 4D.5 G-14, 11.2a).

/bids/<uuid>/award-setup/ (bid_award_setup; whoever may open the bid): what keeps the setup
open, the award document, the contract record, bid-to-award differences with their
approvals, bonds and insurance, and the two acceptances. POST action=document|contract|
difference|approve|obligation|terms|accept. Every rule is award.py's (B49a): the page only
reads the form and shows a refusal with status 400. An action the person may not take is
shown disabled with the reason (11.2a "Only what the person can do").

A blank date or rate keeps what is stored; one without a citation is stored Not verified.
TODO(design): 11.2a "One main action per page": the main action is the next acceptance; the
records before it are secondary forms.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating import award
from app.estimating.award import CONTRACTS, MANAGER, PRICING, AwardRefused
from app.estimating.changepages import _files
from app.estimating.grids import team_people
from app.estimating.models import (
    AwardArea,
    AwardDifference,
    AwardObligation,
    AwardObligationKind,
    AwardSetup,
    Bid,
    Document,
)
from app.estimating.pages import _open_bid
from app.estimating.steps import _may_act
from app.estimating.typedsnapshots import say
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

DATES = {
    "notice_to_proceed": "Notice to proceed",
    "contract_start": "Contract start",
    "contract_completion": "Contract completion",
}


@dataclass(frozen=True)
class DateLine:
    name: str
    label: str
    shown: str


def _day(value: TrackedDate) -> str:
    """The date with its marker and citation, or the marker alone (Unknown)."""
    if value.value is None:
        return str(value.marker.value)
    marker = f" ({value.marker.value})" if value.marker.value else ""
    cited = f" – {value.source_ref}" if value.source_ref else ""
    return f"{value.value.isoformat()}{marker}{cited}"


def _date(data: dict[str, str], name: str, label: str) -> TrackedDate | None:
    """The typed date with its citation; None when blank (keep what is stored)."""
    text = data.get(name, "")
    if not text:
        return None
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise AwardRefused(f"{label}: enter a date as YYYY-MM-DD") from None
    return TrackedDate(day, Marker.NONE, data.get(f"{name}_source", "") or None)


def _rate(data: dict[str, str]) -> Tracked | None:
    text = data.get("ld_rate", "").replace(",", "").removeprefix("$")
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise AwardRefused("Liquidated damages: enter a number") from None
    if not value.is_finite() or value <= 0:
        raise AwardRefused("Liquidated damages: enter a number above 0, or leave it blank")
    return Tracked(value, Marker.NONE, source_ref=data.get("ld_rate_source", "") or None)


def _owner(bid: Bid, text: str) -> User:
    found = next((u for u in team_people(bid) if str(u.pk) == text), None)
    if found is None:
        raise AwardRefused("choose the owner of the difference from the bid team")
    return found


def _contract(bid: Bid, user: User, data: dict[str, str]) -> None:
    typed = {name: _date(data, name, label) for name, label in DATES.items()}
    award.set_contract(
        bid,
        by=user,
        contract_number=data.get("contract_number", ""),
        contract_type=data.get("contract_type", ""),
        dates={name: value for name, value in typed.items() if value is not None},
        ld_rate=_rate(data),
        ld_rate_basis=data.get("ld_rate_basis", ""),
    )


def _difference(bid: Bid, user: User, data: dict[str, str]) -> None:
    award.add_difference(
        bid,
        by=user,
        area=data.get("area", ""),
        bid_line=data.get("bid_line", ""),
        submitted=data.get("submitted", ""),
        awarded=data.get("awarded", ""),
        owner=_owner(bid, data.get("owner", "")),
        price_differs=data.get("price_differs") == "yes",
    )


def _act(bid: Bid, user: User, data: dict[str, str]) -> None:
    action = data.get("action", "")
    if action == "document":
        award.link_award_document(bid, data.get("doc_id", ""), by=user)
    elif action == "contract":
        _contract(bid, user, data)
    elif action == "difference":
        _difference(bid, user, data)
    elif action == "approve":
        number = data.get("diff_no", "")
        award.approve_difference(
            bid,
            int(number) if number.isdecimal() else 0,
            by=user,
            designation=data.get("designation", ""),
        )
    elif action == "obligation":
        due = _date(data, "due", "Due date") or TrackedDate.unknown("Not entered")
        award.add_obligation(
            bid,
            by=user,
            kind=data.get("kind", ""),
            form=data.get("form", ""),
            due=due,
            evidence_file_id=data.get("evidence", "") or None,
        )
    elif action == "terms":
        award.accept_terms(bid, by=user)
    elif action == "accept":
        award.accept(bid, by=user)
    else:
        raise AwardRefused("choose an action")


def _why_not(bid: Bid, user: User, setup: AwardSetup | None) -> dict[str, str]:
    """Why the person may not record, accept the terms or accept the setup ("" = may)."""
    if setup is None:
        closed = "Opens when the award is recorded"
    elif setup.accepted_at is not None:
        closed = "The award setup is accepted; later changes are contract changes"
    else:
        closed = ""
    who = str(user.pk)
    on_team = user.pk in {u.pk for u in team_people(bid)}
    others = [r for r in award.state(bid).reasons if "by the Bid Manager" not in r]
    terms = closed or ("" if _may_act(bid, who, CONTRACTS) else "Only the Contracts Lead")
    if not terms and setup is not None:
        if not setup.award_doc_id:
            terms = "Link the award document first"
        elif setup.terms_accepted_at is not None:
            terms = "Already accepted"
    accept = closed or ("" if _may_act(bid, who, MANAGER) else "Only the Bid Manager")
    return {
        "record": closed or ("" if on_team else "Only the bid team"),
        "terms": terms,
        "accept": accept or "; ".join(others),
    }


def _differences(bid: Bid, user: User) -> list[dict[str, object]]:
    may = {d: _may_act(bid, str(user.pk), d) for d in (MANAGER, PRICING)}
    rows = AwardDifference.objects.filter(bid=bid).select_related(
        "owner", "manager_approved_by", "pricing_approved_by"
    )
    return [
        {
            "row": row,
            "offers": [
                d
                for d, needed in (
                    (MANAGER, row.manager_approved_at is None),
                    (PRICING, row.price_differs and row.pricing_approved_at is None),
                )
                if needed and may[d]
            ],
        }
        for row in rows.order_by("diff_no")
    ]


@require_http_methods(["GET", "POST"])
def award_setup_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    data = {k: str(v).strip() for k, v in request.POST.items()}
    if request.method == "POST":
        try:
            _act(bid, user, data)
        except AwardRefused as refused:
            error = str(refused)
        else:
            return redirect("bid_award_setup", bid_id=bid_id)
    setup = award.setup_of(bid)
    context = {
        "bid": bid,
        "setup": setup,
        "state": award.state(bid),
        "why": _why_not(bid, user, setup),
        "documents": Document.objects.filter(bid=bid).order_by("doc_id"),
        "dates": [
            DateLine(n, label, _day(getattr(setup, n)) if setup else "Unknown")
            for n, label in DATES.items()
        ],
        "ld_rate": say(getattr(setup, "ld_rate")) if setup else "Unknown",  # noqa: B009
        "differences": _differences(bid, user),
        "areas": AwardArea.values,
        "kinds": AwardObligationKind.values,
        "obligations": [
            (row, _day(getattr(row, "due")))  # noqa: B009 (TrackedDateField)
            for row in AwardObligation.objects.filter(bid=bid).order_by("pk")
        ],
        "team": sorted(team_people(bid), key=lambda u: u.username),
        "files": _files(bid),
        "error": error,
        "entered": data if error else {},
    }
    return render(request, "estimating/award_setup.html", context, status=400 if error else 200)
