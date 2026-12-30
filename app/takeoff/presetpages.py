"""Administration -> Company settings: Scale presets (design 8.9.1; decided by the design
owner 2026-12-29: Administrators edit the list).

One form holds the whole list: each preset's place in the order and whether it is offered,
and one new preset. It saves together, with a reason, and is logged as every company setting
is. A preset's text is never changed and a preset is never deleted: one no longer wanted is
hidden. Scale checks keep the text they were saved with, so no change here touches a bid.
"""

from django.db import transaction
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.audit import audit_context
from app.core.companypages import administrator_required
from app.core.companysettings import SettingRefused
from app.takeoff.models import ScalePreset
from app.takeoff.scale import real_inches_per_paper_inch


def _key(text: str) -> str:
    return "".join(text.split()).replace("’", "'").replace("”", '"').lower()


def _new_text(raw: str, rows: list[ScalePreset]) -> str:
    text = " ".join(raw.split())
    if not text:
        return ""
    try:
        real_inches_per_paper_inch(text)
    except ValueError, ArithmeticError:
        raise SettingRefused(
            f'{text} cannot be read as a scale. Write it like 1/4" = 1\'-0", 1" = 20\' or 1:100'
        ) from None
    if any(_key(r.text) == _key(text) for r in rows):
        raise SettingRefused(f"{text} is in the list already; tick Offered to use it again", 409)
    return text


@transaction.atomic
def save_presets(person: str, form: QueryDict) -> int:
    """Save the order, what is offered and a new preset; returns how many rows changed."""
    reason = form.get("reason", "").strip()
    if not reason:
        raise SettingRefused("enter a reason")
    rows = list(ScalePreset.objects.select_for_update().order_by("position", "pk"))
    asked: list[tuple[int, int, ScalePreset]] = []
    for n, row in enumerate(rows):
        raw = form.get(f"place_{row.pk}", "").strip()
        if not (raw.isascii() and raw.isdigit() and 1 <= int(raw) <= 9999):
            raise SettingRefused(f"{row.text}: the place is a whole number, 1 or more")
        asked.append((int(raw), n, row))
    new = _new_text(form.get("text", ""), rows)
    changed = 0
    with audit_context(person=person, reason=reason):
        ordered = [row for _, _, row in sorted(asked, key=lambda a: a[:2])]
        for position, row in enumerate(ordered, start=1):
            active = form.get(f"offered_{row.pk}") == "yes"
            if (row.position, row.active) != (position, active):
                row.position, row.active = position, active
                row.save(update_fields=["position", "active"])
                changed += 1
        if new:
            ScalePreset.objects.create(text=new, position=len(rows) + 1)
            changed += 1
    if not changed:
        raise SettingRefused("nothing was changed")
    return changed


@require_http_methods(["GET", "POST"])
@administrator_required
def presets_page(request: HttpRequest) -> HttpResponse:
    context: dict[str, object] = {}
    status = 200
    if request.method == "POST":
        try:
            save_presets(str(request.user.pk), request.POST)
            return redirect("takeoff_scale_presets")
        except SettingRefused as refused:
            context, status = {"error": refused.reason, "entered": request.POST}, refused.status
    rows = []
    for row in ScalePreset.objects.all():
        place, offered = str(row.position), row.active
        if status != 200:  # keep what was typed beside the refusal
            place = request.POST.get(f"place_{row.pk}", place)
            offered = request.POST.get(f"offered_{row.pk}") == "yes"
        rows.append({"pk": row.pk, "text": row.text, "place": place, "offered": offered})
    context["rows"] = rows
    return render(request, "takeoff/scale_presets.html", context, status=status)
