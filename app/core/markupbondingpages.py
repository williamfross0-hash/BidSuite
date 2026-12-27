"""Administration -> Company settings: Standard markup bases and Bonding (4D.3).

B15c3b. Administrators only (no second approval, plan Q8). Each page shows what is in effect
today and every version; its form saves a new version. Logic, validation and logging live in
app.core.markupbonding. A blank value reads Unknown, never zero (Appendix B B.3).
"""

from datetime import date

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from app.core import markupbonding as mb
from app.core.access import administrator_required
from app.core.companysettings import SettingRefused, business_unit_choices
from app.core.models import BondingVersion, MarkupBase, MarkupBasis
from app.core.ratecardpages import shown
from app.core.templatetags.ui import dollars
from app.rules.tracked import Tracked


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise SettingRefused("Effective from: enter a date as YYYY-MM-DD") from None


def rate_shown(basis: str | None, rate: Tracked) -> str:
    """A markup rate in words: percent for "% of Cost", dollars otherwise; blank = Unknown."""
    if basis is None or rate.value is None:
        return "Unknown"
    if basis == MarkupBasis.PERCENT_OF_COST:
        return shown(rate, percent=True)
    per = " per duration (unit Unknown)" if basis == MarkupBasis.PER_DURATION else ""
    return "$" + shown(rate) + per


def money_shown(value: Tracked) -> str:
    return "Unknown" if value.value is None else dollars(value.value)


def _markup_version(v: MarkupBase) -> tuple[MarkupBase, str, str]:
    return v, v.basis or "Unknown", rate_shown(v.basis or None, getattr(v, "rate"))  # noqa: B009


@require_http_methods(["GET", "POST"])
@administrator_required
def markup_bases_page(request: HttpRequest) -> HttpResponse:
    rows = [(m, m.basis or "Unknown", rate_shown(m.basis, m.rate)) for m in mb.markups()]
    versions = MarkupBase.objects.order_by("category", "unit_id", "-effective_from", "-markup_id")
    context: dict[str, object] = {
        "today": timezone.localdate(),
        "rows": rows,
        "versions": [_markup_version(v) for v in versions],
        "categories": mb.CATEGORIES,
        "bases": mb.BASES,
        "units": business_unit_choices(),
    }
    if request.method == "GET":
        return render(request, "core/markup_bases.html", context)
    post = request.POST
    try:
        mb.save_markup(
            request.user,
            post.get("category", ""),
            post.get("unit", "") or None,
            _date(post.get("effective_from", "")),
            post.get("basis", ""),
            post.get("rate", ""),
            post.get("reason", ""),
        )
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        return render(request, "core/markup_bases.html", context, status=refused.status)
    return redirect("markup_bases")


def _bonding_version(v: BondingVersion) -> tuple[BondingVersion, str, str]:
    single, aggregate = (getattr(v, f) for f in ("single_capacity", "aggregate_capacity"))
    return v, money_shown(single), money_shown(aggregate)


@require_http_methods(["GET", "POST"])
@administrator_required
def bonding_page(request: HttpRequest) -> HttpResponse:
    now = mb.bonding_in_effect()
    context: dict[str, object] = {
        "today": timezone.localdate(),
        "now": now,
        "single": money_shown(now.single_capacity),
        "aggregate": money_shown(now.aggregate_capacity),
        "versions": [_bonding_version(v) for v in mb.bonding_history()],
    }
    if request.method == "GET":
        return render(request, "core/bonding.html", context)
    post = request.POST
    try:
        mb.save_bonding(
            request.user,
            _date(post.get("effective_from", "")),
            post.get("single_capacity", ""),
            post.get("aggregate_capacity", ""),
            post.get("surety_contact", ""),
            post.get("reason", ""),
        )
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        return render(request, "core/bonding.html", context, status=refused.status)
    return redirect("bonding")
