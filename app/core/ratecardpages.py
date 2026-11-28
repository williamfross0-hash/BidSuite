"""Administration -> Company settings: Labor rate card and Service process rate card (4D.3).

B15c2. Administrators only (rate-card changes need no second approval, B15c). Each page
lists every card version of its kind with its lines; the new-card page saves a whole new
version. Logic, validation and logging live in app.core.ratecards.
"""

from datetime import date

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import ratecards as rc
from app.core.companypages import administrator_required
from app.core.companysettings import SettingRefused, business_unit_choices
from app.core.models import RateCardKind, RateCardLine
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

KINDS = {"labor": RateCardKind.LABOR, "service": RateCardKind.SERVICE_PROCESS}
TITLES = {"labor": "Labor rate card", "service": "Service process rate card"}


def _kind(slug: str) -> RateCardKind:
    try:
        return KINDS[slug]
    except KeyError:
        raise Http404 from None


def shown(value: Tracked, percent: bool = False) -> str:
    """A Tracked value in words: a blank rate reads Unknown, never zero (4D.3, 5.1)."""
    if value.value is None:
        return str(value.marker)
    number = value.value * 100 if percent else value.value
    text = f"{number.normalize():f}" + (" %" if percent else "")
    return f"{text} (Known zero)" if value.marker is Marker.KNOWN_ZERO else text


def _row(line: RateCardLine) -> tuple[str, str, str, str, str]:
    base, fringe, burden = rc.line_values(line)
    return (line.key, line.unit, shown(base), shown(fringe), shown(burden, percent=True))


def _date(text: str, what: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise SettingRefused(f"{what}: enter a date as YYYY-MM-DD") from None


@require_http_methods(["GET"])
@administrator_required
def rate_cards_page(request: HttpRequest, slug: str) -> HttpResponse:
    kind = _kind(slug)
    found = [(card, [_row(x) for x in card.lines.order_by("key")]) for card in rc.all_cards(kind)]
    context = {"slug": slug, "title": TITLES[slug], "cards": found, "today": date.today()}
    return render(request, "core/rate_cards.html", context)


@require_http_methods(["GET", "POST"])
@administrator_required
def rate_card_new(request: HttpRequest, slug: str) -> HttpResponse:
    kind = _kind(slug)
    context: dict[str, object] = {
        "slug": slug,
        "title": TITLES[slug],
        "units": business_unit_choices(),
        "processes": rc.PROCESSES,
        "tests": rc.TESTS,
        "service_units": rc.SERVICE_UNITS,
        "rows": range(1, rc.MAX_LINES + 1),
    }
    if request.method == "GET":
        return render(request, "core/rate_card_new.html", context)
    post = request.POST
    try:
        reason = post.get("reason", "")
        lines = rc.lines_from_form(kind, post, reason)
        to_text = post.get("effective_to", "").strip()
        rc.save_card(
            request.user,
            kind,
            post.get("unit", "") or None,
            post.get("name", ""),
            _date(post.get("effective_from", ""), "Effective from"),
            _date(to_text, "Effective to") if to_text else None,
            lines,
            reason,
            post.get("source_ref", ""),
        )
    except SettingRefused as refused:
        context["error"], context["entered"] = refused.reason, post
        return render(request, "core/rate_card_new.html", context, status=refused.status)
    return redirect("rate_cards", slug=slug)
