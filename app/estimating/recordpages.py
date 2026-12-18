"""Company records page and citing past performance on a bid (design 7.14, 7.9b; B101).

/company-records/ (company_records): Bid Managers and Administrators keep the company's past
performance records (7.14) and company credentials (7.9b A5): a list of the current rows and
an entry form for each; a correction or renewal names the row it replaces, which is marked
superseded (never edited or deleted). Before B101 both were services only.
/bids/<id>/past-performance/ (bid_past_performance): the bid team cites a current record;
it is listed in T11 as a reference volume item (pastperformance.cite).

TODO(design): 7.14 and 7.9b name no page; the company page sits beside Reports (Bid
Managers) and Administration (Administrators), who keep these records.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.core.access import is_administrator
from app.core.models import User
from app.estimating import companyrecords, pastperformance
from app.estimating.grids import GridInputError
from app.estimating.models import CredentialKind
from app.estimating.pages import _open_bid
from app.estimating.reports import is_bid_manager
from app.rules.contracts import Marker
from app.rules.tracked import Tracked


class _Bad(ValueError):
    pass


def _date(text: str, label: str) -> date | None:
    text = text.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Bad(f"{label}: enter a date, for example 2026-06-30.") from None


def _uuid(text: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(text) if text.strip() else None
    except ValueError:
        raise _Bad("Choose a record from the list to replace.") from None


def _money(text: str) -> Tracked | None:
    text = text.strip().replace(",", "").removeprefix("$")
    if not text:
        return None  # Unknown, never zero (5.1)
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise _Bad("Contract value: enter dollars, for example 1250000.") from None
    return Tracked(value, Marker.NONE, source_ref=pastperformance.SOURCE)


def _keeper(request: HttpRequest) -> User | HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    user = request.user
    if not isinstance(user, User) or not (is_bid_manager(user) or is_administrator(user)):
        raise PermissionDenied("Company records are kept by Bid Managers and Administrators")
    return user


def _save(user: User, p: Any) -> str:
    if p.get("kind_of_record") == "past_performance":
        pastperformance.record(
            user, customer=p.get("customer", ""), contract_number=p.get("contract_number", ""),
            value=_money(p.get("value", "")),
            period_start=_date(p.get("period_start", ""), "Period start"),
            period_end=_date(p.get("period_end", ""), "Period end"),
            scope=p.get("scope", ""), poc_name=p.get("poc_name", ""),
            poc_contact=p.get("poc_contact", ""),
            poc_agreed=_date(p.get("poc_agreed", ""), "Date the contact agreed to be named"),
            rating=p.get("rating", ""), rating_evidence=p.get("rating_evidence", ""),
            relevance_tags=p.get("tags", "").split(","), replaces=_uuid(p.get("replaces", "")),
        )  # fmt: skip
        return "Past performance record saved."
    companyrecords.record_credential(
        user, p.get("kind", ""), holder=p.get("holder", ""), issuer=p.get("issuer", ""),
        number=p.get("number", ""), issued=_date(p.get("issued", ""), "Issue date"),
        expires=_date(p.get("expires", ""), "Expiry or re-check date"),
        document_id=p.get("document_id", ""), owner=user,
        replaces=_uuid(p.get("replaces", "")),
    )  # fmt: skip
    return "Company credential saved."


@require_http_methods(["GET", "POST"])
def company_records_page(request: HttpRequest) -> HttpResponse:
    user = _keeper(request)
    if isinstance(user, HttpResponse):
        return user
    error, saved = "", request.GET.get("saved", "")
    if request.method == "POST":
        try:
            done = _save(user, request.POST)
        except (_Bad, pastperformance.RecordRefused, companyrecords.RecordRefused) as e:
            error = str(e)
        else:
            return redirect(f"{reverse('company_records')}?saved={done}")
    context = {
        "records": pastperformance.records(request.GET.get("tag", "").strip()),
        "credentials": companyrecords.credentials(),
        "kinds": CredentialKind.values,
        "error": error,
        "saved": saved,
        "is_admin": is_administrator(user),
    }
    return render(request, "estimating/company_records.html", context, status=400 if error else 200)


@require_http_methods(["GET", "POST"])
def bid_past_performance(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    if request.method == "POST":
        try:
            pastperformance.cite(bid, request.POST.get("record_id", ""), by=user)
        except GridInputError as e:
            error = "; ".join(e.errors.values())
        else:
            return redirect("bid_past_performance", bid_id=bid.bid_id)
    cited = pastperformance.cited(bid)
    cited_ids = {c.record_id for c in cited}
    context = {
        "bid": bid,
        "cited": cited,
        "records": [
            r
            for r in pastperformance.records(request.GET.get("tag", "").strip())
            if r.record_id not in cited_ids
        ],  # fmt: skip
        "error": error,
    }
    return render(request, "estimating/bid_past_performance.html", context,
                  status=400 if error else 200)  # fmt: skip
