"""Saved tools and tool sets (design 8.9.3, 4D.3; block T9a; AT-T38).

A saved tool is what the Estimator would otherwise enter before measuring: a name, the
measuring tool, and any of the fields below. clean_tool() checks one and writes it in its
one stored form, with only the values given: a value left blank is not in the tool and stays
blank on the line (8.9.0 rule 1), so a Volume tool with no depth gives an Unknown depth.

Company tool sets are a Setting kept by Administrators: save_set() makes a new version each
time, with a reason. copy_to_bid() gives a bid its own copy when its intake is completed; a
later company change does not alter it. to_json() and from_json() are the export file.

A bid whose intake was completed earlier gets the sets it lacks from a button (design owner,
2026-12-30; app.takeoff.valuepages): missing() names them and copy_to_bid() adds them.
"""

import json
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction

from app.core.audit import audit_context
from app.core.companysettings import AnyUser, SettingRefused, _admin
from app.core.models import User
from app.estimating.models import Bid
from app.takeoff import measure
from app.takeoff.models import CONFIDENCE, BidToolSet, ToolSet, ToolSetVersion

KINDS = ("Count", "Length", "Area", "Volume", "Wall")  # the viewer's measuring tools
TEXTS = ("package", "description", "tag", "layer")
# The remembered Takeoff Detail columns (8.2), as the viewer's save panel names them.
COLUMNS = (
    "cost_code", "system", "size", "material_spec", "schedule_class", "detail", "location",
    "purchase_unit", "units_per_purchase", "linked_rfi_id", "notes",
)  # fmt: skip
# Fields that only some measuring tools have.
ONLY = {
    "colour": ("Count",), "shape": ("Count",), "mark_size": ("Count",),
    "hatch": ("Area",), "depth": ("Volume",),
    "height": ("Wall",), "slope": ("Length", "Area"),
}  # fmt: skip
FIELDS = ("name", "tool", *TEXTS, *ONLY, "waste", "confidence", "columns")
FORMAT = "BidSuite tool set 1"
MOST_TEXT, MOST_NAME, MOST_LAYER, MOST_TOOLS, MOST_BYTES = 500, 60, 60, 300, 1_000_000


class ToolRefused(ValueError):
    """A saved tool or a tool set cannot be kept; the message says why."""


def _text(raw: object, what: str, most: int = MOST_TEXT) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str | int | float | Decimal) or isinstance(raw, bool):
        raise ToolRefused(f"{what} is text")
    text = " ".join(str(raw).split())
    if len(text) > most:
        raise ToolRefused(f"keep {what} to {most} characters")
    return text


def _number(raw: object, what: str, *, zero_ok: bool = False) -> str:
    text = _text(raw, what)
    if not text:
        return ""
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal("NaN")
    if not value.is_finite() or value < 0 or (value == 0 and not zero_ok):
        least = "0 or more" if zero_ok else "above 0"
        raise ToolRefused(f"{what} is a number {least}, or blank")
    return text


def _package(raw: object) -> str:
    text = _text(raw, "the package prefix").rstrip("-").upper()
    if text and not (len(text) <= 8 and text.isascii() and text.isalnum()):
        raise ToolRefused("the package prefix is 1 to 8 of A-Z and 0-9, or blank")
    return text


def _slope(raw: object) -> dict[str, str]:
    if not raw or (isinstance(raw, dict) and not any(str(v).strip() for v in raw.values())):
        return {}
    try:
        return measure.slope_ratio(raw)[1]
    except measure.GeometryRefused as e:
        raise ToolRefused(str(e)) from None


def _columns(raw: object) -> dict[str, str]:
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict) or (unknown := set(raw) - set(COLUMNS)):
        named = ", ".join(sorted(map(str, unknown))) if isinstance(raw, dict) else "columns"
        raise ToolRefused(f"not a Takeoff Detail column: {named}")
    out = {n: _text(raw.get(n), n.replace("_", " ")) for n in COLUMNS}
    out["units_per_purchase"] = _number(out["units_per_purchase"], "units per purchase unit")
    return {n: v for n, v in out.items() if v}


def clean_tool(raw: object) -> dict[str, Any]:
    """The one stored form of a saved tool; refused with a reason when a value is wrong."""
    if not isinstance(raw, dict):
        raise ToolRefused("a saved tool is a list of named values")
    if unknown := set(raw) - set(FIELDS):
        raise ToolRefused(f"not part of a saved tool: {', '.join(sorted(map(str, unknown)))}")
    name = _text(raw.get("name"), "the tool's name", MOST_NAME)
    if not name:
        raise ToolRefused("enter the tool's name")
    kind = raw.get("tool")
    if kind not in KINDS:
        raise ToolRefused(f"{name}: choose what it measures: {', '.join(KINDS)}")
    try:
        style = measure.mark_style({"shape": raw.get("shape"), "colour": raw.get("colour")})
        out: dict[str, Any] = {
            "package": _package(raw.get("package")),
            "description": _text(raw.get("description"), "the description"),
            "tag": _text(raw.get("tag"), "the tag"),
            "layer": _text(raw.get("layer"), "the layer's name", MOST_LAYER),
            "colour": style["colour"],
            "shape": style["shape"] if raw.get("shape") else "",
            "mark_size": _number(raw.get("mark_size"), "the mark's real size"),
            "hatch": measure.hatch(raw["hatch"]) if raw.get("hatch") else "",
            "depth": _number(raw.get("depth"), "the depth"),
            "height": _number(raw.get("height"), "the height"),
            "slope": _slope(raw.get("slope")),
            "waste": _number(raw.get("waste"), "the waste %", zero_ok=True),
            "confidence": raw.get("confidence") or "",
            "columns": _columns(raw.get("columns")),
        }
        if out["confidence"] and out["confidence"] not in CONFIDENCE:
            raise ToolRefused(f"confidence: one of {', '.join(CONFIDENCE)}, or blank")
        for field, tools in ONLY.items():
            if out[field] and kind not in tools:
                raise ToolRefused(f"a {kind} tool has no {field.replace('_', ' ')}")
    except (ToolRefused, measure.GeometryRefused) as e:
        raise ToolRefused(f"{name}: {e}") from None
    return {"name": name, "tool": kind} | {k: v for k, v in out.items() if v}


def clean_tools(raw: object) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise ToolRefused("a tool set is a list of saved tools")
    if len(raw) > MOST_TOOLS:
        raise ToolRefused(f"a tool set holds at most {MOST_TOOLS} tools")
    tools = [clean_tool(t) for t in raw]
    seen: set[str] = set()
    for t in tools:
        if t["name"].casefold() in seen:
            raise ToolRefused(f"two tools are named {t['name']}; each needs its own name")
        seen.add(t["name"].casefold())
    return tools


def set_name(raw: object) -> str:
    name = _text(raw, "the tool set's name", MOST_NAME)
    if not name:
        raise ToolRefused("enter the tool set's name")
    return name


def latest(tool_set: ToolSet) -> ToolSetVersion:
    found = tool_set.versions.order_by("-version").first()
    if found is None:  # save_set() makes a set and its first version together
        raise ToolRefused(f"{tool_set} has no version")
    return found


@transaction.atomic
def save_set(
    user: AnyUser,
    name: str,
    tools: object,
    *,
    reason: str,
    active: bool = True,
    base: int | None = None,
) -> ToolSetVersion:
    """Save a company tool set as a new version (version 1 of a new one). base is the version
    the person was looking at: refused when someone else has saved since."""
    me = _admin(user)
    assert isinstance(user, User)  # _admin lets only accounts through  # noqa: S101
    try:
        name, cleaned = set_name(name), clean_tools(tools)
    except ToolRefused as e:
        raise SettingRefused(str(e)) from None
    if not (reason := reason.strip()):
        raise SettingRefused("enter a reason")
    with audit_context(person=me, reason=reason):
        row = ToolSet.objects.select_for_update().filter(name__iexact=name).first()
        if row is None:
            row = ToolSet.objects.create(name=name, created_by=user)
            number = 1
        else:
            old = latest(row)
            if base is not None and base != old.version:
                raise SettingRefused(
                    f"{row} was changed by someone else (now version {old.version}); "
                    "look at it again before saving",
                    409,
                )
            if (old.tools, old.active) == (cleaned, active):
                raise SettingRefused("nothing was changed")
            number = old.version + 1
        return ToolSetVersion.objects.create(
            tool_set=row, version=number, tools=cleaned, active=active, reason=reason,
            created_by=user,
        )  # fmt: skip


def company_sets() -> list[ToolSetVersion]:
    """Every company tool set in its latest version, by name."""
    rows = ToolSetVersion.objects.select_related("tool_set", "created_by").order_by("version")
    newest = {row.tool_set_id: row for row in rows}
    return sorted(newest.values(), key=lambda v: v.tool_set.name.casefold())


def missing(bid: Bid) -> list[str]:
    """The names of the company tool sets in use that the bid does not have."""
    have = {n.casefold() for n in BidToolSet.objects.filter(bid=bid).values_list("name", flat=True)}
    names = [v.tool_set.name for v in company_sets() if v.active]
    return [n for n in names if n.casefold() not in have]


def copy_to_bid(bid: Bid, *, by: User) -> list[BidToolSet]:
    """The bid's own copy of each company tool set in use (8.9.3). A set the bid already has
    is left as it is."""
    have = {n.casefold() for n in BidToolSet.objects.filter(bid=bid).values_list("name", flat=True)}
    return [
        BidToolSet.objects.create(
            bid=bid, name=v.tool_set.name, tools=v.tools, company_version=v, created_by=by
        )
        for v in company_sets()
        if v.active and v.tool_set.name.casefold() not in have
    ]


def to_json(name: str, tools: list[dict[str, Any]]) -> bytes:
    """The export file: the set's name and its tools in order."""
    data = {"format": FORMAT, "name": name, "tools": tools}
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def from_json(data: bytes) -> tuple[str, list[dict[str, Any]]]:
    """The name and tools of an export file, checked as if they were typed."""
    if len(data) > MOST_BYTES:
        raise ToolRefused("the file is larger than 1 MB")
    try:
        found = json.loads(data.decode("utf-8-sig"), parse_float=Decimal)
    except ValueError, RecursionError:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        raise ToolRefused("the file is not a BidSuite tool set") from None
    if not isinstance(found, dict) or found.get("format") != FORMAT:
        raise ToolRefused("the file is not a BidSuite tool set")
    return set_name(found.get("name")), clean_tools(found.get("tools"))
