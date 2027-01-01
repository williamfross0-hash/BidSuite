"""Administration -> Company settings: Labor rates by year (design 7.15.1; block CS1).

The list shows the rates in use for every year. The form starts from a saved set (?from=):
the same year to change it, or, with &next=1, as the start of the year after it.
"""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import yearrates as yr
from app.core.companypages import administrator_required
from app.core.companysettings import SettingRefused, business_unit_choices
from app.core.models import YearRateLine, YearRateSet
from app.core.ratecardpages import shown
from app.core.ratecards import MAX_LINES
from app.rules.tracked import Tracked


def _typed(value: Tracked) -> str:
    return "" if value.value is None else f"{value.value.normalize():f}"


def _row(line: YearRateLine) -> dict[str, str]:
    regular, premium = yr.values(line)
    return {"name": line.labor_class, "regular": shown(regular), "premium": shown(premium)}


@require_http_methods(["GET"])
@administrator_required
def year_rates_page(request: HttpRequest) -> HttpResponse:
    in_use = yr.sets_in_use()
    used = {r.pk for r in in_use}
    context = {
        "sets": [(r, [_row(x) for x in r.lines.order_by("line_id")]) for r in in_use],
        "old": [(r, [_row(x) for x in r.lines.order_by("line_id")])
                for r in YearRateSet.objects.prefetch_related("lines").order_by(
                    "-year", "unit_id", "-version") if r.pk not in used],
    }  # fmt: skip
    return render(request, "core/year_rates.html", context)


def _start(request: HttpRequest) -> dict[str, str]:
    """What the form opens with: blank, or copied from a saved set."""
    raw = request.GET.get("from", "")
    found = (
        YearRateSet.objects.filter(pk=int(raw)).first()
        if raw.isdecimal() and len(raw) < 19
        else None
    )
    if found is None:
        return {"shown": "0"}
    following = request.GET.get("next") == "1"
    year = found.year + 1 if following else found.year
    now = yr.newest(found.unit_id, year)
    data = {"unit": found.unit_id or "", "year": str(year), "source_ref": found.source_ref,
            "shown": str(now.version if now else 0)}  # fmt: skip
    for n, line in enumerate(found.lines.order_by("line_id"), start=1):
        regular, premium = yr.values(line)
        data |= {f"class_{n}": line.labor_class, f"regular_{n}": _typed(regular),
                 f"ot_premium_{n}": _typed(premium)}  # fmt: skip
    return data


@require_http_methods(["GET", "POST"])
@administrator_required
def year_rates_new(request: HttpRequest) -> HttpResponse:
    data, error, status = _start(request), "", 200
    if request.method == "POST":
        data = {k: str(v) for k, v in request.POST.items()}
        try:
            year, base = data.get("year", "").strip(), data.get("shown", "")
            reason = data.get("reason", "")
            yr.save_set(
                request.user, data.get("unit") or None,
                int(year) if year.isascii() and year.isdecimal() else 0,
                yr.lines_from_form(data, reason), reason,
                shown=int(base) if base.isascii() and base.isdecimal() else 0,
                source_ref=data.get("source_ref", ""),
            )  # fmt: skip
            return redirect("year_rates")
        except SettingRefused as refused:
            error, status = refused.reason, refused.status
    rows = [(n, data.get(f"class_{n}", ""), data.get(f"regular_{n}", ""),
             data.get(f"ot_premium_{n}", "")) for n in range(1, MAX_LINES + 1)]  # fmt: skip
    context = {"entered": data, "rows": rows, "error": error, "units": business_unit_choices()}
    return render(request, "core/year_rates_new.html", context, status=status)
