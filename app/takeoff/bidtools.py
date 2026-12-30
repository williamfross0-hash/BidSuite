"""A bid's own saved tools in the viewer (design 8.9.3; block T9b; AT-T38).

for_viewer() lists the bid's tool sets for the viewer's "Use a saved tool" list; the browser
fills the panel from a tool and leaves blank what the tool leaves blank, so a blank depth is
saved as Unknown (8.9.0 rule 1). save_as_tool() makes a bid tool from a saved line.

A line's Detail, Location and Linked RFI belong to that one place, so they are not kept in
the tool. Its waste is kept only when a person typed it: one that came from the bid's waste
table is left blank, so the table still decides.

TODO(design): 8.9.3 "may add its own" does not name the set a bid's own tool goes into; a set
called "This bid" is made for them. It names no way to remove a bid tool, so there is none.
"""

import uuid
from typing import Any

from django.db import transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.http import require_POST

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.takeoff import toolsets
from app.takeoff.measuredline import LINE_FIELDS, typed_waste
from app.takeoff.measuring import MeasurementRefused
from app.takeoff.models import BidToolSet, DetailLine
from app.takeoff.toolsets import ToolRefused

OWN = "This bid"
ONE_PLACE = ("detail", "location", "linked_rfi_id")


def for_viewer(bid: Bid) -> list[dict[str, Any]]:
    """The bid's tool sets that hold a tool, its own first."""
    rows = [s for s in BidToolSet.objects.filter(bid=bid) if s.tools]
    rows.sort(key=lambda s: (s.name != OWN, s.name.casefold()))
    return [{"name": s.name, "tools": s.tools} for s in rows]


def picked(bid: Bid, raw: object) -> tuple[str, str]:
    """The tool set and saved tool the viewer measured with ({set, name}); ("", "") for none."""
    if not raw:
        return "", ""
    if isinstance(raw, dict):
        for s in for_viewer(bid):
            if s["name"] == raw.get("set") and any(
                t["name"] == raw.get("name") for t in s["tools"]
            ):
                return str(raw["set"]), str(raw["name"])
    raise MeasurementRefused("the saved tool is not one of this bid's; choose it again")


def tool_from_line(line: DetailLine, name: str) -> dict[str, Any]:
    """The saved tool that would enter this measured line again somewhere else."""
    m = line.measurement
    if m is None:
        raise ToolRefused(f"{line.item_id} was not measured on a drawing")
    geo, mark = m.geometry, m.geometry.get("mark") or {}
    kind = "Wall" if geo.get("wall") else m.tool
    depth = getattr(m, "depth").value if kind == "Volume" else None  # noqa: B009
    columns = {f: getattr(line, f) for f in LINE_FIELDS if f not in ONE_PLACE}
    per = getattr(line, "units_per_purchase").value  # noqa: B009
    columns["units_per_purchase"] = "" if per is None else f"{per.normalize():f}"
    # a plain circle coloured by tag is what a Count has when nothing is chosen
    shape = "" if mark.get("shape") == "circle" else mark.get("shape", "")
    return toolsets.clean_tool({
        "name": name, "tool": kind, "package": line.package, "description": line.description,
        "tag": m.tag, "layer": m.layer, "colour": mark.get("colour", ""), "shape": shape,
        "mark_size": mark.get("size", ""), "hatch": geo.get("hatch", ""),
        "depth": "" if depth is None else f"{depth.normalize():f}",
        "height": (geo.get("wall") or {}).get("height", ""), "slope": geo.get("slope") or {},
        "waste": typed_waste(line), "confidence": line.confidence, "columns": columns,
    })  # fmt: skip


@transaction.atomic
def save_as_tool(bid: Bid, line: DetailLine, name: str, *, by: User) -> dict[str, Any]:
    """Add a tool made from a saved line to the bid's own set; the company's sets and the
    other bids are not touched."""
    tool = tool_from_line(line, name)
    with audit_context(person=str(by.pk), reason=f"Save as a tool from {line.item_id}"):
        Bid.objects.select_for_update().get(pk=bid.pk)  # one save at a time on a bid
        row = BidToolSet.objects.filter(bid=bid, name=OWN).first()
        if row is None:
            row = BidToolSet(bid=bid, name=OWN, tools=[], created_by=by)
        row.tools = toolsets.clean_tools([*row.tools, tool])
        row.updated_by = by
        row.save()
    return tool


@require_POST
def save_tool(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """POST item (an Item ID) and name; answers with the bid's tool sets."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    line = (
        DetailLine.objects.filter(
            bid=bid, superseded__isnull=True, item_id=request.POST.get("item", "")
        )
        .select_related("measurement")
        .first()
    )
    if line is None:
        return JsonResponse({"error": "no such line on this bid"}, status=404)
    try:
        tool = save_as_tool(bid, line, request.POST.get("name", ""), by=user)
    except ToolRefused as e:
        return JsonResponse({"error": str(e)}, status=400)
    return JsonResponse({"tool": tool, "set": OWN, "sets": for_viewer(bid)}, status=201)
