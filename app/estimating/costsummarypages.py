"""The Cost Summary page of a bid (block CS2b; design 7.15.2, 7.15.3, 11.2a).

/bids/<uuid>/cost-summary/ (bid_cost_summary): the settings on the left, the price beside them.
POST actions: compare_on / compare_off show the price before and after the switch of 7.15.3 and
switch_on / switch_off do it (CS2d); start, add_year, save, and preview, which works out what is
typed and saves nothing; the page asks for it while a person types, so there is one set of sums,
here.
"""

from __future__ import annotations

import uuid
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.workscopes import offered
from app.estimating import costsummary as cs
from app.estimating import costsummarybid as csb
from app.estimating import costsummaryprice as csp
from app.estimating.models import Bid, CostSummary
from app.estimating.pages import _open_bid
from app.rules.tracked import Tracked

PRICE_NAMES = {
    "material": "Material",
    "small_tools": "Small tools, on labor",
    "sales_tax": "Sales tax, on material and small tools",
    "labor": "Labor",
    "overhead": "Overhead",
    "profit": "Profit, on cost plus overhead",
    "subcontractors": "Subcontractors",
    "sub_markup": "Subcontractor markup",
    "equipment": "Equipment and other direct cost",
    "equipment_markup": "Equipment markup",
}


def _shown(value: Tracked) -> str:
    return "" if value.value is None else f"{value.value.normalize():f}"


def _worked_out(draft: csb.Draft, found: csb.Costs) -> dict[str, Any]:
    try:
        made = csb.result(draft, found)
    except cs.SharesRefused as refused:
        return {"problem": str(refused)}
    hundred = csb.HUNDRED
    return {
        "made": made,
        "price": [(PRICE_NAMES[x.key], x.rate * hundred if x.rate and x.rate.value is not None
                   else x.rate, x.amount) for x in made.price.lines],
        "share": made.added_share * hundred,
        "bond_rate": draft.values["bond_pct"],
        "gaps": [(what, t.unknown_count) for what, t in (
            ("material cost", found.material), ("subcontractor cost", found.subcontractors),
            ("equipment or other cost", found.equipment)) if not t.complete],
    }  # fmt: skip


def _fields(names: tuple[str, ...], draft: csb.Draft, form: Any) -> list[dict[str, str]]:
    return [
        {"name": n, "label": csb.FIELDS[n][0],
         "value": form.get(n, "") if form else _shown(draft.values[n])}
        for n in names
    ]  # fmt: skip


def _page(
    request: HttpRequest, bid: Bid, error: str, status: int, compared: csp.Comparison | None = None
) -> HttpResponse:
    context: dict[str, Any] = {"bid": bid, "error": error, "compared": compared}
    context["user_may"] = csb.may_change(bid, request.user)  # type: ignore[arg-type]
    summary = CostSummary.objects.select_related("scope").filter(bid=bid).first()
    if summary is None:
        context |= {"scopes": offered(), "entered": request.POST}
        return render(request, "estimating/cost_summary.html", context, status=status)
    form = request.POST if error and request.POST.get("action") == "save" else None
    draft, found = csb.read(summary), csb.costs(bid)
    names = csb.classes(draft, found)
    years = []
    for y in draft.years:
        rows = []
        for n, name in enumerate(names):
            rates = y.rates.get(name)
            regular = _shown(rates.regular) if rates else ""
            premium = _shown(rates.ot_premium) if rates else ""
            if form:
                regular = form.get(f"regular_{y.year}_{n}", "")
                premium = form.get(f"premium_{y.year}_{n}", "")
            source = rates.regular.source_ref if rates else "No rate for this class and year"
            rows.append((n, name, regular, premium, source or "No rate entered"))
        share = form.get(f"share_{y.year}", "") if form else _shown(y.share)
        years.append((y.year, share, rows))
    known = dict.fromkeys([*names, *(c for y in draft.years for c in y.rates)])
    context |= {
        "summary": summary, "years": years, "names": names, "known": list(known),
        "foreman": form.get("foreman_class", "") if form else draft.foreman_class,
        "apprentice": form.get("apprentice_class", "") if form else draft.apprentice_class,
        "labor_fields": _fields(csb.LABOR_FIELDS[2:], draft, form),
        "crew": {f["name"]: f for f in _fields(csb.LABOR_FIELDS[:2], draft, form)},
        "price_fields": _fields(csb.PRICE_FIELDS, draft, form),
        "project_fields": _fields(csb.PROJECT_FIELDS, draft, form),
        "hours": found.hours.items(),
    } | _worked_out(draft, found)  # fmt: skip
    return render(request, "estimating/cost_summary.html", context, status=status)


def _preview(request: HttpRequest, bid: Bid) -> HttpResponse:
    summary = CostSummary.objects.filter(bid=bid).first()
    if summary is None:
        return HttpResponse(status=400)
    found = csb.costs(bid)
    try:
        context = _worked_out(csb.typed(csb.read(summary), found, request.POST), found)
    except csb.CostSummaryRefused as refused:
        context = {"problem": refused.reason}
    return render(request, "estimating/_cost_summary_price.html", context)


@require_http_methods(["GET", "POST"])
def cost_summary_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error, status = "", 200
    if request.method == "POST":
        action, post = request.POST.get("action", ""), request.POST
        if action == "preview":
            return _preview(request, bid)
        try:
            if action == "start":
                csb.start(bid, user, post.get("year", ""), post.get("scope", ""))
            elif action == "add_year":
                csb.add_year(bid, user, post.get("year", ""), post.get("revision", ""))
            elif action in ("compare_on", "compare_off"):
                found = csp.compare(bid, user, action == "compare_on")
                return _page(request, bid, "", 200, found)
            elif action in ("switch_on", "switch_off"):
                csp.switch(bid, user, action == "switch_on", post.get("shown", ""))
            elif action == "save":
                csb.save(bid, user, {k: str(v) for k, v in post.items()})
            else:
                raise csb.CostSummaryRefused("unknown action")
            return redirect("bid_cost_summary", bid_id=bid.bid_id)
        except csb.CostSummaryRefused as refused:
            error, status = refused.reason, refused.status
    return _page(request, bid, error, status)
