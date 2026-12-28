"""The Administrator's threshold table page (B150, BS-072; 4D.4 D). It saves only through
thresholds.add_row() and record_check(); rows are never deleted or their amounts edited.

    /administration/thresholds/   GET the rows; POST action "add" or "check"

TODO(design): 4D.3 names no Company page for the table (RegulatoryThreshold): this one.
"""

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.access import administrator_required
from app.core.models import User
from app.estimating import thresholds
from app.estimating.grids import GridInputError
from app.estimating.models import BASELINE_BASES, THRESHOLD_DATE_RULES, RegulatoryThreshold
from app.estimating.regpages import _date, _listed, _tracked


def _save(user: User, d: dict[str, str]) -> None:
    effective = _date(d.get("effective_from", ""), "Effective date")
    if d.get("action") == "add":
        amount = _tracked(d.get("amount", ""), d.get("citation", ""), "Amount", False, False)
        if amount is None:
            raise ValueError("Amount: enter a number")
        thresholds.add_row(
            user,
            key=d.get("key", ""),
            amount=amount,
            baseline_basis=d.get("baseline_basis", ""),
            deviation=d.get("deviation", ""),
            date_rule=d.get("date_rule", ""),
            effective_from=effective,
            citation=d.get("citation", ""),
        )
        return
    checked = _date(d.get("checked_date", ""), "Checked date")
    if checked is None:
        raise ValueError("Checked date: enter a date as YYYY-MM-DD")
    thresholds.record_check(
        user,
        d.get("threshold_id", ""),
        official_source=d.get("official_source", ""),
        url=d.get("url", ""),
        checked_date=checked,
        citation=d.get("citation", ""),
        date_rule=d.get("date_rule", ""),
        effective_from=effective,
        alternate_reason=d.get("alternate_reason", ""),
    )


@require_http_methods(["GET", "POST"])
@administrator_required
def thresholds_page(request: HttpRequest) -> HttpResponse:
    data = {k: str(v).strip() for k, v in request.POST.items()} if request.method == "POST" else {}
    errors: list[str] = []
    if request.method == "POST":
        user = request.user
        if not isinstance(user, User):
            raise Http404
        try:
            _save(user, data)
            return redirect("thresholds_page")
        except GridInputError as refused:
            errors = _listed(refused.errors)
        except ValueError as refused:
            errors = [str(refused)]
    rows = [
        (r, thresholds.amount_of(r).value, thresholds.state(r)[1])
        for r in RegulatoryThreshold.objects.order_by("key", "effective_from", "created_at")
    ]
    context = {
        "rows": rows,
        "bases": BASELINE_BASES,
        "rules": THRESHOLD_DATE_RULES,
        "key": thresholds.CERTIFIED_DATA,
        "errors": errors,
        "entered": data if errors else {},
    }
    status = 400 if errors else 200
    return render(request, "estimating/thresholds.html", context, status=status)
