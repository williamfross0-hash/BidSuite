"""Limitations-on-subcontracting page (block B119; design 7.4f, 4D.5 G-18, 11.2a; BS-024).

/bids/<uuid>/subcontracting-limit/ (bid_subcontracting_limit) saves only through B71a's
app.estimating.los, which keeps the rules (bid team only, files of the bid, the cap Not
verified until checked on the bid). Three forms: the category and clause row (record_los), the
cap check (verify_cap) and one performer's similarly situated status with its evidence
(record_status). The share, the cap and every G-18 reason are shown at the top. A refusal is
listed (id="errors") with status 400; an action the person may not take is shown disabled with
the reason (11.2a). Only people who may open the bid open the page (pages._open_bid).

TODO(design): 7.4f takes similarly_situated "from the Vendors table", which exists only after
award (B71a): the status is recorded here by performer name.
TODO(design): 11.2a "One main action per page": the category is the main action until it is
recorded; the cap and the performers are secondary forms on the same page.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating import los, regulatory
from app.estimating.changepages import _files
from app.estimating.grids import GridInputError
from app.estimating.models import (
    Bid,
    ComplianceReq,
    LosCategory,
    LosPerformer,
    LosRecord,
    QuoteLevel,
    ScopeAssignment,
    SimilarlySituated,
)
from app.estimating.pages import _open_bid
from app.estimating.regpages import _listed
from app.estimating.release import latest_version
from app.estimating.statepages import _on_team, _post
from app.estimating.typedsnapshots import say

TEAM_ONLY = "Only the bid team records limitations-on-subcontracting data."
FIRST = "Record the category and the clause first."


@dataclass(frozen=True)
class Performer:
    """One subcontractor as the page shows it."""

    name: str
    quotes: str  # "L-01 68400 · L-02 …", "" when none is selected
    status: str
    evidence: str
    basis: str


def performers(bid: Bid) -> list[Performer]:
    """Bidders of selected quotes on items a subcontractor performs, and every performer with
    a recorded status (a teaming partner, for one)."""
    subbed = set(
        ScopeAssignment.objects.filter(
            bid=bid, version=latest_version(bid), performer__in=(*los.SUBCONTRACTED, "Supplier")
        ).values_list("item_id", flat=True)
    )
    quotes: dict[str, list[str]] = {}
    for q in QuoteLevel.objects.filter(bid=bid, selected=True).order_by("level_id"):
        if q.item_id in subbed:
            amount = say(getattr(q, "leveled_amount"))  # noqa: B009
            quotes.setdefault(q.bidder.strip(), []).append(f"{q.level_id} {amount}")
    recorded = {
        p.performer.casefold(): p
        for p in LosPerformer.objects.filter(bid=bid).select_related("evidence")
    }
    names = {n.casefold(): n for n in quotes} | {k: p.performer for k, p in recorded.items()}
    lines = {name.casefold(): " · ".join(found) for name, found in quotes.items()}
    out = []
    for key in sorted(names):
        row = recorded.get(key)
        file = row.evidence.name if row is not None and row.evidence is not None else ""
        status = SimilarlySituated.UNKNOWN.value if row is None else row.similarly_situated
        basis = "" if row is None else row.basis
        out.append(Performer(names[key], lines.get(key, ""), status, file, basis))
    return out


def _cap(text: str) -> Decimal:
    try:
        return Decimal(text)
    except InvalidOperation:
        raise GridInputError({"cap": "enter the cap as a fraction (50 % as 0.50)"}) from None


def _save(bid: Bid, user: User, data: dict[str, str]) -> None:
    action = data.get("action", "category")
    if action == "cap":
        rationale = data.get("rationale", "")
        los.verify_cap(
            bid, by=user, cap=_cap(data.get("cap", "")), rationale=rationale, official=data
        )
    elif action == "performer":
        los.record_status(
            bid, data.get("performer", ""), data.get("similarly_situated", ""), by=user,
            evidence_id=data.get("evidence_id") or None, basis=data.get("basis", ""),
        )  # fmt: skip
    else:
        category, req_id = data.get("los_category", ""), data.get("req_id", "")
        los.record_los(bid, by=user, los_category=category, req_id=req_id)


@require_http_methods(["GET", "POST"])
def subcontracting_limit_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """Gate G-18's records: the category, the cap and each performer's status (7.4f)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    blocked = "" if _on_team(bid, user) else TEAM_ONLY
    data = _post(request) if request.method == "POST" else {}
    errors: list[str] = []
    if request.method == "POST":
        try:
            if blocked:
                raise GridInputError({"": blocked})
            _save(bid, user, data)
            return redirect("bid_subcontracting_limit", bid_id=bid_id)
        except GridInputError as refused:
            errors = _listed(refused.errors)
    record = LosRecord.objects.filter(bid=bid).select_related("cap_check").first()
    share, clauses = los.share(bid), los.clause_rows(bid)
    failed, unverified = los.problems(bid)
    context = {
        "bid": bid,
        "record": record,
        # BS-031: the clause's own words, not the short list labels
        "category": "" if record is None else record.los_category,
        "cap_waits": "" if record is None else regulatory.state(record.cap_check)[1],
        "clauses": clauses,
        "rows": clauses or ComplianceReq.objects.filter(bid=bid).order_by("req_id"),
        "categories": [(v, v) for v in LosCategory.values],
        "share": share,
        "share_text": los._percent(share.share),
        "cap_text": los._percent(share.cap),
        "paid": say(share.paid),
        "base": say(share.base),
        "reasons": failed + unverified,
        "performers": performers(bid),
        "statuses": SimilarlySituated.values,
        "files": _files(bid),
        "blocked": blocked,
        "cap_blocked": blocked or ("" if record is not None else FIRST),
        "errors": errors,
        "entered": data if errors else {},
    }
    status = 400 if errors else 200
    return render(request, "estimating/subcontracting_limit.html", context, status=status)
