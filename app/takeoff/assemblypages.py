"""Assembly templates page and expanding a measured run (design 8.6; block B99).

/administration/company/assemblies/ (takeoff_assemblies, Administrators): the 8.6 templates
with their component lines. "Load the 8.6 templates" runs assemblies.seed_templates (once
per template ID; edits are kept); each component's wording, unit and "copies the measured
quantity" can be changed, and a component can be added ("Each template is editable").
POST /bids/<id>/takeoff/lines/<item_id>/expand/ (takeoff_line_expand, bid team): one
measured run becomes its component lines (assemblies.expand), then back to the run's page.

B109d: each component may carry a factor (quantity per unit of the run) and its basis
(assemblies.set_factor); blank means counted from the drawing.

TODO(design): 8.6 does not say who edits the templates; built for Administrators, like the
other company tables. 1A does not say whether the templates load at install; they load
from this page, because seed_templates records the person who loaded them.
"""

import uuid
from typing import Any
from urllib.parse import urlencode

from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from app.core.audit import audit_context
from app.core.companypages import administrator_required
from app.core.models import User
from app.estimating.pages import _open_bid
from app.takeoff import assemblies
from app.takeoff.models import (
    UNITS,
    AssemblyComponent,
    AssemblyTemplate,
    ComponentFactor,
    DetailLine,
)


def _templates() -> list[AssemblyTemplate]:
    found = list(AssemblyTemplate.objects.order_by("template_id").prefetch_related("components"))
    factors = {f.component_id: f for f in ComponentFactor.objects.all()}
    for t in found:
        for c in t.components.all():  # B109d: the factor shown on each component row
            row = factors.get(c.pk)
            value = getattr(row, "factor").value if row is not None else None  # noqa: B009
            setattr(c, "factor_text", "" if value is None else f"{value.normalize():f}")  # noqa: B010
            setattr(c, "factor_basis", row.basis if row is not None else "")  # noqa: B010
    return found


def _context(**extra: Any) -> dict[str, Any]:
    templates = _templates()
    missing = [t[1] for t in assemblies.TEMPLATES
               if t[0] not in {x.template_id for x in templates}]  # fmt: skip
    return {"templates": templates, "missing": missing, "units": UNITS} | extra


def _act(user: User, post: Any) -> str:
    action = post.get("action", "")
    if action == "load":
        added = assemblies.seed_templates(by=user)
        return f"{added} template(s) loaded."
    template = AssemblyTemplate.objects.filter(template_id=post.get("template", "")).first()
    if template is None:
        raise assemblies.AssemblyRefused("choose a template")
    takes = post.get("takes_measured") == "yes"
    factor, basis = post.get("factor", ""), post.get("basis", "")
    if action == "add":
        new = assemblies.add_component(
            template, description=post.get("description", ""), unit=post.get("unit", ""),
            takes_measured=takes, by=user,
        )  # fmt: skip
        assemblies.set_factor(new, factor, basis=basis, by=user)
        return f"Component added to {template.name}."
    if action == "change":
        component = template.components.filter(pk=post.get("component", "")).first() if (
            str(post.get("component", "")).isdigit()) else None  # fmt: skip
        if not isinstance(component, AssemblyComponent):
            raise assemblies.AssemblyRefused("choose a component of the template")
        assemblies.change_component(
            component, description=post.get("description", ""), unit=post.get("unit", ""),
            takes_measured=takes, by=user,
        )  # fmt: skip
        assemblies.set_factor(component, factor, basis=basis, by=user)
        return f"Component {component.position} of {template.name} changed."
    raise assemblies.AssemblyRefused("unknown action")


@require_http_methods(["GET", "POST"])
@administrator_required
def templates_page(request: HttpRequest) -> HttpResponse:
    if request.method == "GET":
        return render(request, "takeoff/assemblies.html", _context(done=request.GET.get("done")))
    user = request.user
    if not isinstance(user, User):  # administrator_required already let only accounts in
        raise Http404
    try:
        with transaction.atomic(), audit_context(source="admin", reason="assembly templates (8.6)"):
            done = _act(user, request.POST)
    except assemblies.AssemblyRefused as error:
        return render(request, "takeoff/assemblies.html", _context(error=str(error)), status=400)
    return redirect(f"{reverse('takeoff_assemblies')}?{urlencode({'done': done})}")


def expand_choices(line: DetailLine) -> list[AssemblyTemplate]:
    """The templates a line may be expanded with: none for a component line (8.6)."""
    if line.parent_item_id:
        return []
    return list(AssemblyTemplate.objects.order_by("template_id"))


@require_POST
def expand_line(request: HttpRequest, bid_id: uuid.UUID, item_id: str) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    line = DetailLine.objects.filter(bid=bid, item_id=item_id).first()
    if line is None:
        raise Http404
    url = reverse("takeoff_line", args=[bid.bid_id, item_id])
    try:
        made = assemblies.expand(line, request.POST.get("template", ""), by=user)
    except assemblies.AssemblyRefused as error:
        return redirect(f"{url}?{urlencode({'expand_error': str(error)})}")
    ids = ", ".join(m.item_id for m in made)
    return redirect(f"{url}?{urlencode({'expanded': ids})}")
