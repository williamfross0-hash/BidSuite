"""Administration -> Company settings: Saved tools (design 8.9.3; block T9a).

/administration/company/tool-sets/            the company's tool sets; make one or import one
/administration/company/tool-sets/<id>/       one set: add, change, move or remove a tool
/administration/company/tool-sets/<id>/export/   the set as a JSON file (logged)

Administrators only. Every save is a new version with a reason (app.takeoff.toolsets).
"""

import hashlib
from typing import Any
from urllib.parse import urlencode

from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from app.core.audit import record_download
from app.core.companypages import administrator_required
from app.core.companysettings import SettingRefused
from app.takeoff import measure, toolsets
from app.takeoff.models import CONFIDENCE, ToolSet, ToolSetVersion
from app.takeoff.toolsets import COLUMNS, KINDS, ToolRefused

SLOPE = ("rise", "run", "degrees", "percent")
PLAIN = ("name", "tool", "package", "description", "tag", "layer", "colour", "shape", "mark_size",
         "hatch", "depth", "height", "waste", "confidence")  # fmt: skip


def posted_tool(post: QueryDict) -> dict[str, Any]:
    """The tool form as toolsets.clean_tool reads it."""
    tool: dict[str, Any] = {n: post.get(n, "") for n in PLAIN}
    tool["slope"] = {n: post.get(f"slope_{n}", "") for n in SLOPE if post.get(f"slope_{n}")}
    tool["columns"] = {n: post.get(f"column_{n}", "") for n in COLUMNS}
    return tool


def _changed(post: QueryDict, tools: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
    """The set's tools after one action, and what was done."""
    action, raw = post.get("action", ""), post.get("at", "")
    at = int(raw) if raw.isascii() and raw.isdigit() else -1
    if action != "add" and not 0 <= at < len(tools):
        raise ToolRefused("choose a tool of this set")
    tools = list(tools)
    if action == "add":
        tools.append(toolsets.clean_tool(posted_tool(post)))
        return tools, f"{tools[-1]['name']} added."
    if action == "change":
        tools[at] = toolsets.clean_tool(posted_tool(post))
        return tools, f"{tools[at]['name']} changed."
    if action == "remove":
        gone = tools.pop(at)
        return tools, f"{gone['name']} removed."
    if action in ("up", "down"):
        to = at + (1 if action == "down" else -1)
        if not 0 <= to < len(tools):
            raise ToolRefused(f"{tools[at]['name']} cannot move further")
        tools[at], tools[to] = tools[to], tools[at]
        return tools, f"{tools[to]['name']} moved."
    raise ToolRefused("unknown action")


@require_http_methods(["GET", "POST"])
@administrator_required
def sets_page(request: HttpRequest) -> HttpResponse:
    context: dict[str, Any] = {"done": request.GET.get("done", "")}
    status = 200
    if request.method == "POST":
        post, upload = request.POST, request.FILES.get("file")
        try:
            if post.get("action") == "import":
                if upload is None:
                    raise ToolRefused("choose a file")
                name, tools = toolsets.from_json(upload.read(toolsets.MOST_BYTES + 1))
            else:
                name, tools = post.get("name", ""), []
                if ToolSet.objects.filter(name__iexact=" ".join(name.split())).exists():
                    raise ToolRefused(f"there is a tool set named {name} already")
            saved = toolsets.save_set(request.user, name, tools, reason=post.get("reason", ""))
            done = f"{saved.tool_set} saved as version {saved.version}."
            return redirect(f"{reverse('takeoff_tool_set', args=[saved.tool_set_id])}"
                            f"?{urlencode({'done': done})}")  # fmt: skip
        except ToolRefused as e:
            context, status = {"error": str(e), "entered": post}, 400
        except SettingRefused as e:
            context, status = {"error": e.reason, "entered": post}, e.status
    context["sets"] = toolsets.company_sets()
    return render(request, "takeoff/tool_sets.html", context, status=status)


def _set_context(version: ToolSetVersion, **extra: Any) -> dict[str, Any]:
    return {
        "set": version.tool_set,
        "version": version,
        "history": version.tool_set.versions.select_related("created_by").order_by("-version"),
        "kinds": KINDS,
        "shapes": measure.MARK_SHAPES,
        "colours": measure.MARK_COLOURS,
        "hatches": measure.HATCHES,
        "confidences": CONFIDENCE,
    } | extra


def _form(tool: dict[str, Any]) -> dict[str, Any]:
    """What the tool form shows: the tool's values and its columns with their labels."""
    held = tool.get("columns") or {}
    columns = [(n, n.replace("_", " ").capitalize(), held.get(n, "")) for n in COLUMNS]
    return {"tool": tool, "columns": columns}


@require_http_methods(["GET", "POST"])
@administrator_required
def set_page(request: HttpRequest, pk: int) -> HttpResponse:
    version = toolsets.latest(get_object_or_404(ToolSet, pk=pk))
    if request.method == "GET":
        raw = request.GET.get("edit", "")
        at = int(raw) if raw.isascii() and raw.isdigit() else -1
        editing = 0 <= at < len(version.tools)
        extra = _form(version.tools[at]) | {"at": at} if editing else _form({})
        extra["done"] = request.GET.get("done", "")
        return render(request, "takeoff/tool_set.html", _set_context(version, **extra))
    post = request.POST
    try:
        active = version.active
        if post.get("action") in ("retire", "restore"):
            active, tools = post["action"] == "restore", version.tools
            done = "New bids get this set." if active else "New bids no longer get this set."
        else:
            tools, done = _changed(post, version.tools)
        base = post.get("base", "")
        saved = toolsets.save_set(
            request.user, version.tool_set.name, tools, reason=post.get("reason", ""),
            active=active, base=int(base) if base.isascii() and base.isdigit() else 0,
        )  # fmt: skip
    except (ToolRefused, SettingRefused) as e:
        status = e.status if isinstance(e, SettingRefused) else 400
        extra = _form(posted_tool(post)) if post.get("action") in ("add", "change") else _form({})
        if post.get("action") == "change":
            extra["at"] = post.get("at")
        context = _set_context(version, error=str(e), reason=post.get("reason", ""), **extra)
        return render(request, "takeoff/tool_set.html", context, status=status)
    done = f"{done} Saved as version {saved.version}."
    return redirect(f"{reverse('takeoff_tool_set', args=[pk])}?{urlencode({'done': done})}")


@require_GET
@administrator_required
def export_set(request: HttpRequest, pk: int) -> HttpResponse:
    version = toolsets.latest(get_object_or_404(ToolSet, pk=pk))
    data = toolsets.to_json(version.tool_set.name, version.tools)
    safe = "".join(c if c.isascii() and (c.isalnum() or c in "._-") else "_"
                   for c in version.tool_set.name)  # fmt: skip
    name = f"Tool_set_{safe}.json"
    detail = {"name": name, "version": version.version, "size": len(data),
              "sha256": hashlib.sha256(data).hexdigest()}  # fmt: skip
    record_download(request.user.pk, f"tool-set:{pk}", allowed=True, detail=detail)
    response = HttpResponse(data, content_type="application/json")
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
