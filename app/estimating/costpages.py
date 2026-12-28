"""Entry pages for cost proposals (block B50b; design 7.5b, 4D.5 G-16, 11.2a).

Both pages save only through app.estimating.costproposal (B50), which keeps the rules (the
latest version's header, the 7.5b element list, Certified needs a check that applies, the
data-currency date, the Authorized Official's certificate with evidence). A refusal is
listed on the page (id="errors") with status 400; an action the person may not take is
shown disabled with the reason (11.2a). Only people who may open the bid open these pages
(pages._open_bid → 403). Off the cost-proposal path (costproposal.applies) every form is
disabled with OFF_PATH.

- /bids/<uuid>/cost-proposal/ (bid_cost_proposal): the G-16 reasons at the top; "Start the
  cost proposal" → costproposal.start (the main action until started; then a secondary form
  that saves the flags); "Add a cost element" → add_element (main once started); "Add an
  indirect rate" → add_indirect_rate; the elements and indirect rates recorded.
- /bids/<uuid>/cost-proposal/data/ (bid_cost_data): "Record the data decision" →
  decide_data_requirement (main); "Record the data-currency date" →
  record_data_currency_date (Certified only); "Record the certificate" → record_certificate,
  disabled for anyone who is not the bid's Authorized Official (the service refuses a POST).

TODO(design): 7.5b gives no input syntax: amounts and bases are a number above 0, "Unknown"
or "Known zero: <reason>" with a source (B58c's parser); an indirect rate is typed as a
percent and stored as a fraction (as B59d1). A line "uses a rate" when its box is ticked:
rate source blank = a rate with no source (""), unticked = no rate (None).
TODO(design): 11.2a "One main action per page": 7.5b puts elements and indirect rates on
one proposal, and the decision, date and certificate on one data requirement; the indirect
rate, the date and the certificate are secondary forms.
TODO(design): 7.5b names no owner for elements, rates or the data decision: the bid team
records them here (the service accepts any caller, B50). "after price agreement": price
agreement is not recorded, so the certificate form opens once the date is recorded.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from app.core.models import User
from app.estimating import costproposal as cp
from app.estimating import costworkbook, thresholds
from app.estimating.capture import latest_version
from app.estimating.changepages import _files
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    ALLOWABILITY,
    COST_ELEMENT_NAMES,
    DATA_REQUIREMENTS,
    Bid,
    BidAction,
    BidApproval,
    CostElement,
    CostIndirectRate,
    CostProposal,
    RegulatoryCheck,
)
from app.estimating.pages import _open_bid
from app.estimating.regpages import _date, _listed, _tracked
from app.estimating.transitions import is_authorized_official
from app.estimating.typedsnapshots import say
from app.estimating.workbookpages import _download
from app.rules.tracked import Tracked

OFF_PATH = (
    'Only bids whose payment type (Q4) is "Cost proposal" use this page (7.5b); this bid '
    "records its pricing inputs instead (gate G-4)."
)
TEAM_ONLY = "Only the bid team records the cost proposal."
OFFICIAL_ONLY = "Only the bid's Authorized Official records the certificate (7.5b)."
NOT_STARTED = "Start the cost proposal for the latest bid version first."
TYPED = '"Unknown" or "Known zero: <reason>"'


@dataclass
class Setup:
    """What both pages need: who, which bid, what is blocked and the current header."""

    user: User
    bid: Bid
    blocked: str
    header: CostProposal | None
    data: dict[str, str]


def _setup(request: HttpRequest, bid_id: uuid.UUID) -> Setup | HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    blocked = ""
    if not cp.applies(bid):
        blocked = OFF_PATH
    elif user.pk not in {u.pk for u in team_people(bid)}:
        blocked = TEAM_ONLY
    header = cp.proposal(bid)
    version = latest_version(bid)
    if header is not None and (version is None or header.version_id != version.pk):
        header = None
    data = {k: str(v).strip() for k, v in request.POST.items()} if request.method == "POST" else {}
    return Setup(user, bid, blocked, header, data)


def _reasons(bid: Bid) -> list[str]:
    return cp.input_problems(bid) + cp.certificate_problems(bid)


def _amount(data: dict[str, str], part: str, what: str, percent: bool = False) -> Tracked:
    typed = _tracked(data.get(part, ""), data.get(f"{part}_source", ""), what, percent, False)
    if typed is None:
        raise ValueError(f"{what}: enter a number, {TYPED}")
    return typed


def _add_element(s: Setup) -> None:
    d = s.data
    amount = _amount(d, "amount", "Amount")
    rate_source = d.get("rate_source", "") if d.get("uses_rate") else None
    cp.add_element(
        s.bid,
        element=d.get("element", ""),
        description=d.get("description", ""),
        amount=amount,
        by=s.user,
        allowability=d.get("allowability", ""),
        basis=d.get("basis", ""),
        rate_source=rate_source,
    )


def _add_rate(s: Setup) -> None:
    d = s.data
    rate = _amount(d, "rate", "Rate", percent=True)
    base = _amount(d, "base", "Base")
    cp.add_indirect_rate(s.bid, name=d.get("name", ""), rate=rate, base=base, by=s.user)


def _rate_words(row: CostElement) -> str:
    if row.rate_source is None:
        return "No rate"
    return row.rate_source or "Rate source missing"


def _element_row(r: CostElement) -> tuple[str, ...]:
    amount: Tracked = getattr(r, "amount")  # noqa: B009 (TrackedField property)
    return r.element, r.description, say(amount), r.allowability, r.basis, _rate_words(r)


def _rate_row(r: CostIndirectRate) -> tuple[str, ...]:
    rate: Tracked = getattr(r, "rate")  # noqa: B009 (TrackedField property)
    base: Tracked = getattr(r, "base")  # noqa: B009
    return r.name, say(rate, True), say(base), rate.source_ref or "Rate source missing"


@require_http_methods(["GET", "POST"])
def cost_proposal_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The latest version's cost elements and indirect rates (7.5b)."""
    s = _setup(request, bid_id)
    if isinstance(s, HttpResponse):
        return s
    action = s.data.get("action", "element" if s.header else "start")
    errors: list[str] = []
    if request.method == "POST":
        try:
            if s.blocked:
                raise GridInputError({"": s.blocked})
            if action != "start" and s.header is None:
                raise GridInputError({"": NOT_STARTED})
            if action == "start":
                cp.start(
                    s.bid,
                    by=s.user,
                    fccm_claimed=bool(s.data.get("fccm_claimed")),
                    cost_type_work=bool(s.data.get("cost_type_work")),
                )
            elif action == "rate":
                _add_rate(s)
            else:
                _add_element(s)
            return redirect("bid_cost_proposal", bid_id=bid_id)
        except GridInputError as refused:
            errors = _listed(refused.errors)
        except ValueError as refused:
            errors = [str(refused)]
    elements = [_element_row(r) for r in CostElement.objects.filter(proposal=s.header)
                .order_by("created_at")] if s.header else []  # fmt: skip
    rates = [_rate_row(r) for r in CostIndirectRate.objects.filter(proposal=s.header)
             .order_by("created_at")] if s.header else []  # fmt: skip
    context = {
        "bid": s.bid,
        "version": latest_version(s.bid),
        "header": s.header,
        "reasons": _reasons(s.bid),
        "elements": elements,
        "rates": rates,
        "element_names": COST_ELEMENT_NAMES,
        "allowability": ALLOWABILITY,
        "blocked": s.blocked,
        "started_blocked": s.blocked or ("" if s.header else NOT_STARTED),
        "action": action,
        "errors": errors,
        "entered": s.data if errors else {},
        "price": say(cp.proposed_price(s.bid).price) if s.header else "",
    }
    return render(request, "estimating/cost_proposal.html", context, status=400 if errors else 200)


def _decide(s: Setup) -> None:
    cp.decide_data_requirement(
        s.bid, s.data.get("data_requirement", ""), s.data.get("data_check", ""), by=s.user
    )


def _currency_date(s: Setup) -> None:
    day = _date(s.data.get("data_currency_date", ""), "Data-currency date")
    if day is None:
        raise ValueError("Data-currency date: enter a date as YYYY-MM-DD")
    cp.record_data_currency_date(s.bid, day, by=s.user)


@require_http_methods(["GET", "POST"])
def cost_data_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The data requirement, the data-currency date and the certificate (7.5b)."""
    s = _setup(request, bid_id)
    if isinstance(s, HttpResponse):
        return s
    blocked = s.blocked or ("" if s.header else NOT_STARTED)
    official = blocked or ("" if is_authorized_official(s.bid, s.user) else OFFICIAL_ONLY)
    action = s.data.get("action", "decide")
    errors: list[str] = []
    if request.method == "POST":
        try:
            if blocked:
                raise GridInputError({"": blocked})
            if action == "award":
                day = _date(s.data.get("award_date", ""), "Expected award date")
                source = s.data.get("award_source", "")
                thresholds.record_award_date(s.bid, day, by=s.user, source_ref=source)
            elif action == "date":
                _currency_date(s)
            elif action == "certificate":
                cp.record_certificate(s.bid, s.data.get("file_id", ""), by=s.user)
            else:
                _decide(s)
            return redirect("bid_cost_data", bid_id=bid_id)
        except GridInputError as refused:
            errors = _listed(refused.errors)
        except ValueError as refused:
            errors = [str(refused)]
    version = latest_version(s.bid)
    certified = s.header is not None and s.header.data_requirement == cp.CERTIFIED
    certificate = (
        BidApproval.objects.filter(
            bid=s.bid, version_id=s.header.version_id, action=BidAction.COST_DATA_CERTIFICATE
        )
        .select_related("evidence")
        .first()
        if s.header
        else None
    )
    context = {
        "bid": s.bid,
        "version": version,
        "header": s.header,
        "reasons": _reasons(s.bid),
        "decisions": DATA_REQUIREMENTS,
        "checks": RegulatoryCheck.objects.filter(bid=s.bid, version=version).order_by("citation"),
        "files": _files(s.bid),
        "certified": certified,
        "certificate": certificate,
        "blocked": blocked,
        "date_blocked": blocked
        or (
            ""
            if certified
            else "Recorded only when certified cost or pricing data is required (7.5b)."
        ),
        "official_blocked": official,
        "action": action,
        "errors": errors,
        "entered": s.data if errors else {},
        "award": thresholds.award_date(s.bid),
    }
    return render(request, "estimating/cost_data.html", context, status=400 if errors else 200)


@require_GET
def cost_workbook_download(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponseBase:
    """7.5b Output: the standard cost-element workbook (B150)."""
    return _download(
        request, bid_id, f"costelements:{bid_id}", costworkbook.file_name, costworkbook.export
    )
