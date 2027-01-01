"""Administration -> Company settings: Cost Summary scopes (design 7.15.1; block CS1).

One form holds the whole list: each scope's place, whether it is offered, and one new scope.
A scope is never renamed or deleted, so a bid that uses it keeps it.
"""

from collections.abc import Mapping

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.access import is_administrator
from app.core.audit import audit_context, record_event
from app.core.companypages import administrator_required
from app.core.companysettings import AnyUser, SettingRefused
from app.core.models import AuditKind, WorkScope


def offered() -> list[WorkScope]:
    return list(WorkScope.objects.filter(active=True))


def _new_name(raw: str, rows: list[WorkScope]) -> str:
    name = " ".join(raw.split())
    if len(name) > 80:
        raise SettingRefused("a scope's name has at most 80 characters")
    if name and any(r.name.casefold() == name.casefold() for r in rows):
        raise SettingRefused(f"{name} is in the list already; tick Offered to use it again", 409)
    return name


@transaction.atomic
def save_scopes(user: AnyUser, form: Mapping[str, str]) -> int:
    """Save the order, what is offered and a new scope; returns how many rows changed."""
    if not is_administrator(user):
        raise SettingRefused("only an Administrator changes company settings", 403)
    me, reason = str(user.pk), form.get("reason", "").strip()
    if not reason:
        raise SettingRefused("give a reason for the change")
    rows = list(WorkScope.objects.select_for_update().order_by("position", "pk"))
    asked: list[tuple[int, int, WorkScope]] = []
    for n, row in enumerate(rows):
        raw = form.get(f"place_{row.pk}", "").strip()
        if not (raw.isascii() and raw.isdigit() and 1 <= int(raw) <= 9999):
            raise SettingRefused(f"{row.name}: the place is a whole number, 1 or more")
        asked.append((int(raw), n, row))
    new, changed = _new_name(form.get("name", ""), rows), 0
    with audit_context(person=me, reason=reason):
        ordered = [row for _, _, row in sorted(asked, key=lambda a: a[:2])]
        for position, row in enumerate(ordered, start=1):
            active = form.get(f"offered_{row.pk}") == "yes"
            if (row.position, row.active) != (position, active):
                row.position, row.active = position, active
                row.save()
                changed += 1
        if new:
            WorkScope.objects.create(name=new, position=len(rows) + 1)
            changed += 1
        if not changed:
            raise SettingRefused("nothing was changed")
        record_event(
            AuditKind.ADMIN_ACTION, "Cost Summary scopes saved", person=me,
            detail={"offered": [r.name for r in offered()], "reason": reason},
        )  # fmt: skip
    return changed


@require_http_methods(["GET", "POST"])
@administrator_required
def work_scopes_page(request: HttpRequest) -> HttpResponse:
    error, status = "", 200
    if request.method == "POST":
        try:
            save_scopes(request.user, {k: str(v) for k, v in request.POST.items()})
            return redirect("work_scopes")
        except SettingRefused as refused:
            error, status = refused.reason, refused.status
    rows = []
    for row in WorkScope.objects.all():
        place, on = str(row.position), row.active
        if error:  # keep what was typed beside the refusal
            place = request.POST.get(f"place_{row.pk}", place)
            on = request.POST.get(f"offered_{row.pk}") == "yes"
        rows.append({"pk": row.pk, "name": row.name, "place": place, "offered": on})
    context = {"rows": rows, "error": error, "entered": request.POST}
    return render(request, "core/work_scopes.html", context, status=status)
