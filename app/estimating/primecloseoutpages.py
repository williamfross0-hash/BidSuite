"""The prime contract closeout page (block B125; bsbugs BS-040; design 7.12a, 11.6, 11.2a).

/bids/<uuid>/contract-closeout/ (bid_contract_closeout; whoever may open the bid): the
checklist, the final payment that starts the retention clock, what still stops the approval,
and the retention end date. POST action=open|row|mark|payment|approve. Every rule is
primecloseout.py's (B74a); a refusal is shown with status 400, and the forms are disabled
with the reason for anyone but the bid's Contracts Lead (11.2a).
"""

from __future__ import annotations

import uuid
from datetime import date

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import retention
from app.core.models import User
from app.estimating import primecloseout, regulatory
from app.estimating.changepages import _files
from app.estimating.models import Bid, ComplianceReq, PrimeCloseout, RegulatoryCheck
from app.estimating.pages import _open_bid
from app.estimating.primecloseout import LEAD, CloseoutRefused
from app.estimating.steps import _may_act
from app.rules.contracts import Marker
from app.rules.status import BidStatus

RESULTS = ("Passed", "Not applicable", "Open")


def _verified(bid: Bid) -> list[RegulatoryCheck]:
    checks = RegulatoryCheck.objects.filter(bid=bid).order_by("citation")
    current = regulatory.current_ids(bid)
    return [c for c in checks if regulatory.state(c, current)[0] is Marker.NONE]


def _payment(bid: Bid, user: User, data: dict[str, str]) -> None:
    try:
        on = date.fromisoformat(data.get("paid_on", ""))
    except ValueError:
        raise CloseoutRefused("enter the final payment date") from None
    if not data.get("evidence", "").isdecimal():
        raise CloseoutRefused("the final payment needs an evidence file of this bid")
    years, chosen = data.get("years", ""), data.get("check", "")
    if years and (not years.isdecimal() or int(years) == 0):
        raise CloseoutRefused("the regulatory period is a whole number of years")
    check = next((c for c in _verified(bid) if str(c.pk) == chosen), None)
    if bool(years) != (check is not None):
        raise CloseoutRefused(
            "give the regulatory period together with its verified regulatory check, or neither"
        )
    primecloseout.record_final_payment(
        bid,
        on,
        data["evidence"],
        by=user,
        regulatory_check=check,
        regulatory_years=int(years) if years else None,
    )


def _act(bid: Bid, user: User, data: dict[str, str], req_ids: tuple[str, ...]) -> None:
    action = data.get("action", "")
    if action == "open":
        primecloseout.open_closeout(bid, by=user, req_ids=req_ids)
    elif action == "row":
        if not data.get("label", ""):
            raise CloseoutRefused("describe the checklist row")
        primecloseout.add_row(bid, data["label"], by=user)
    elif action == "mark":
        number = data.get("row_no", "")
        found = PrimeCloseout.objects.filter(bid=bid).first()
        if (
            found is None
            or not number.isdecimal()
            or not found.rows.filter(row_no=int(number)).exists()
        ):
            raise CloseoutRefused("choose a checklist row")
        primecloseout.mark_row(
            bid, int(number), data.get("result", ""), by=user, reason=data.get("reason", "")
        )
    elif action == "payment":
        _payment(bid, user, data)
    elif action == "approve":
        primecloseout.approve(bid, by=user)
    else:
        raise CloseoutRefused("choose an action")


def _why_not(bid: Bid, user: User, closeout: PrimeCloseout | None) -> str:
    if bid.status != BidStatus.AWARDED.value:
        return "Only an awarded contract is closed out"
    if closeout is not None and closeout.approved_at is not None:
        return "The closeout is approved"
    return "" if _may_act(bid, str(user.pk), LEAD) else "Only the Contracts Lead can do this"


def _retention(bid: Bid) -> str:
    """When the bid's records may be purged, in words (11.6)."""
    end = retention.end_date(str(bid.bid_id))
    if end.ends_on is None:
        return f"Retention end date Unknown: {end.why}"
    return f"Records are kept until {end.ends_on.isoformat()}"


@require_http_methods(["GET", "POST"])
def contract_closeout_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    if request.method == "POST":
        data = {k: str(v).strip() for k, v in request.POST.items()}
        req_ids = tuple(str(r) for r in request.POST.getlist("req_ids"))
        try:
            _act(bid, user, data, req_ids)
        except CloseoutRefused as refused:
            error = str(refused)
        else:
            return redirect("bid_contract_closeout", bid_id=bid_id)
    closeout = PrimeCloseout.objects.filter(bid=bid).first()
    context = {
        "bid": bid,
        "closeout": closeout,
        "rows": closeout.rows.order_by("row_no") if closeout else [],
        "problems": primecloseout.problems(bid) if closeout and not closeout.approved_at else [],
        "why_not": _why_not(bid, user, closeout),
        "retention": _retention(bid),
        "reqs": ComplianceReq.objects.filter(bid=bid).order_by("req_id"),
        "results": RESULTS,
        "checks": _verified(bid),
        "files": _files(bid),
        "error": error,
    }
    return render(
        request, "estimating/contract_closeout.html", context, status=400 if error else 200
    )
