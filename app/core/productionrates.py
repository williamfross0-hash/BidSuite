"""The company's production rates and their page (block B160; design 7.6, 4D.3).

/administration/company/production-rates/: Administrators add, replace and retire rates. An
estimator picks one on a T5 line (estimategrid), which copies the rate, its source and date to
the line, so a later change of the list never changes a bid already priced.
"""

from collections.abc import Mapping
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from app.core.audit import audit_context
from app.core.companypages import administrator_required
from app.core.companysettings import AnyUser, SettingRefused
from app.core.licences import _admin
from app.core.models import RATE_UNITS, ProductionRate
from app.rules.contracts import Marker
from app.rules.tracked import Tracked


def current() -> list[ProductionRate]:
    """The rates offered on a bid: not retired and not replaced."""
    rows = ProductionRate.objects.filter(retired_at__isnull=True, replaced_by__isnull=True)
    return list(rows.order_by("task", "unit", "rate_id"))


def label(rate: ProductionRate) -> str:
    where = f", {rate.conditions}" if rate.conditions else ""
    return f"{rate} {rate.task}{where} ({rate.per_hour.normalize():f} {rate.unit} per hour)"


def pick(text: str) -> ProductionRate | None:
    return next((r for r in current() if label(r) == text), None)


def value(rate: ProductionRate) -> Tracked:
    return Tracked(rate.per_hour, Marker.NONE, source_ref=f"Company production rate {rate}",
                   as_of=rate.as_of)  # fmt: skip


def basis(rate: ProductionRate) -> str:
    parts = [f"{rate} {rate.task}", rate.conditions, rate.source, f"as of {rate.as_of}"]
    return "; ".join(p for p in parts if p)


def add(user: AnyUser, data: Mapping[str, str]) -> ProductionRate:
    """Add a rate; with replaces, it takes the place of that one. Administrators only."""
    text = {k: data.get(k, "").strip() for k in ("task", "unit", "per_hour", "wage_class",
                                                 "conditions", "source", "as_of")}  # fmt: skip
    me, _ = _admin(user, text["source"] or "production rate")
    for key, words in (("task", "the task"), ("source", "where the rate comes from")):
        if not text[key]:
            raise SettingRefused(f"give {words}")
    if text["unit"] not in RATE_UNITS:
        raise SettingRefused("choose the unit")
    try:
        per_hour = Decimal(text["per_hour"].replace(",", ""))
        fits = per_hour.is_finite() and Decimal(0) < per_hour < Decimal(10) ** 10
        fits = fits and per_hour == per_hour.quantize(Decimal("0.0001"))
    except ArithmeticError:
        fits = False
    if not fits:
        raise SettingRefused("units per labor-hour: a number above 0 with at most 4 decimals")
    try:
        as_of = date.fromisoformat(text["as_of"])
    except ValueError:
        raise SettingRefused("give the date the rate was measured") from None
    for key, size in (("task", 200), ("wage_class", 120), ("conditions", 300)):
        if len(text[key]) > size:
            raise SettingRefused(f"{key.replace('_', ' ')}: use at most {size} characters")
    old = None
    if data.get("replaces"):
        old = next((r for r in current() if str(r.rate_id) == data["replaces"]), None)
        if old is None:
            raise SettingRefused("that rate is already replaced or retired")
    with transaction.atomic(), audit_context(person=me, reason=text["source"]):
        return ProductionRate.objects.create(
            task=text["task"], unit=text["unit"], per_hour=per_hour, as_of=as_of, replaces=old,
            wage_class=text["wage_class"], conditions=text["conditions"], source=text["source"],
            created_by=me,
        )  # fmt: skip


def retire(user: AnyUser, rate_id: str) -> None:
    me, _ = _admin(user, "production rate retired")
    rate = next((r for r in current() if str(r.rate_id) == rate_id), None)
    if rate is None:
        raise SettingRefused("that rate is already replaced or retired")
    with transaction.atomic(), audit_context(person=me, reason="production rate retired"):
        rate.retired_at, rate.retired_by = timezone.now(), me
        rate.save()


@require_http_methods(["GET", "POST"])
@administrator_required
def production_rates_page(request: HttpRequest) -> HttpResponse:
    error, status = "", 200
    data = {k: str(v) for k, v in request.POST.items()}
    if request.method == "POST":
        try:
            if data.get("action") == "retire":
                retire(request.user, data.get("rate", ""))
            else:
                add(request.user, data)
            return redirect("production_rates")
        except SettingRefused as refused:
            error, status = refused.reason, refused.status
    rows = current()
    chosen = next((r for r in rows if str(r.rate_id) == request.GET.get("replace")), None)
    if not error and chosen is not None:
        names = ("task", "unit", "wage_class", "conditions")
        data = {n: getattr(chosen, n) for n in names} | {"replaces": str(chosen.rate_id)}
    return render(request, "core/production_rates.html", {
        "rows": rows, "units": RATE_UNITS, "entered": data, "error": error,
        "old": ProductionRate.objects.exclude(pk__in=[r.pk for r in rows]).order_by("-rate_id"),
        "today": timezone.localdate(),
    }, status=status)  # fmt: skip
