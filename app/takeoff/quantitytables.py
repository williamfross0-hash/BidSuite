"""Quantity tables on a sheet (design 8.9.3; block T12; AT-T41).

A quantity table lists, per description and unit, the quantity of the current takeoff lines
in its scope (this sheet, chosen sheets or the whole bid), with optional Tag, Package, Size
and Location columns, and may be limited to layers, packages or one tool set. Nothing of the
result is stored: rows() works it out with total() each time it is shown, so an Unknown is
never 0 and the known subtotal is shown with the count of Unknown lines.

freeze() keeps what a table shows as a dated markup (kind Table) that does not change.

"One tool set" means the lines measured with a saved tool of that set; Measurement.tool_set
records it. Limits are joined: a line must meet each limit that is set.

TODO(design): 8.9.3 says "the quantity"; it is the Raw Quantity, before waste.
TODO(design): 8.9.3 does not say what a line entered by hand is under a layer limit; it has no
layer, so a layer limit leaves it out. It counts for the sheet it names, if any.
"""

from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.rules.tracked import Tracked, total
from app.takeoff import measure
from app.takeoff.detail import current_lines
from app.takeoff.measure import GeometryRefused
from app.takeoff.models import (
    TABLE_COLUMNS,
    TABLE_KIND,
    TABLE_SCOPES,
    BidToolSet,
    DetailLine,
    QuantityTable,
    Sheet,
    SheetMarkup,
)
from app.takeoff.takeoffexports import layer_of, total_text

MOST_TABLES, MOST_LIMITS, MOST_TEXT = 20, 200, 60


class TableRefused(ValueError):
    """A quantity table cannot be placed, frozen or removed; the message says why."""


@dataclass(frozen=True)
class Row:
    sample: dict[str, Any] | None  # how the first measured line of the row is drawn
    description: str
    extra: tuple[str, ...]  # the optional columns, in TABLE_COLUMNS order
    quantity: str
    unit: str


def _texts(raw: object, what: str) -> list[str]:
    if raw in (None, ""):
        return []
    if not isinstance(raw, list) or len(raw) > MOST_LIMITS:
        raise TableRefused(f"{what} is a list of at most {MOST_LIMITS} names")
    out = []
    for text in raw:
        if not isinstance(text, str) or not text.strip() or len(text) > MOST_TEXT:
            raise TableRefused(f"{what} is a list of names")
        out.append(text.strip())
    return sorted(set(out))


def _sheets(sheet: Sheet, raw: object) -> list[int]:
    if not isinstance(raw, list) or not raw or len(raw) > MOST_LIMITS:
        raise TableRefused("choose at least one sheet")
    ids = {int(str(v)) for v in raw if str(v).isdecimal()}
    found = set(Sheet.objects.filter(bid_id=sheet.bid_id, pk__in=ids).values_list("pk", flat=True))
    if len(ids) != len({str(v) for v in raw}) or found != ids:
        raise TableRefused("a chosen sheet is not on this bid")
    return sorted(ids)


@transaction.atomic
def place(sheet: Sheet, raw: dict[str, Any], *, by: User) -> QuantityTable:
    Sheet.objects.select_for_update().get(pk=sheet.pk)
    if sheet.replaced_by_id is not None:
        raise TableRefused(f"{sheet} was replaced by a revision: use the current sheet")
    try:
        at = measure.points([raw.get("place")], 1, "a quantity table")[0]
    except GeometryRefused as e:
        raise TableRefused(str(e)) from None
    columns = raw.get("columns") or []
    if not isinstance(columns, list) or not all(c in TABLE_COLUMNS for c in columns):
        raise TableRefused(f"the extra columns are {', '.join(TABLE_COLUMNS)}")
    scope = raw.get("scope")
    if scope not in TABLE_SCOPES:
        raise TableRefused("choose this sheet, chosen sheets or the whole bid")
    tool_set = str(raw.get("tool_set") or "").strip()
    if tool_set and not BidToolSet.objects.filter(bid_id=sheet.bid_id, name=tool_set).exists():
        raise TableRefused(f"{tool_set} is not a tool set of this bid")
    if len(shown(sheet)) >= MOST_TABLES:
        raise TableRefused(f"a sheet holds at most {MOST_TABLES} quantity tables")
    with audit_context(person=str(by.pk), reason=f"Quantity table placed on {sheet}"):
        return QuantityTable.objects.create(
            bid_id=sheet.bid_id, sheet=sheet, place=[str(at.x), str(at.y)],
            columns=[c for c in TABLE_COLUMNS if c in columns], scope=scope,
            sheets=_sheets(sheet, raw.get("sheets")) if scope == "Chosen sheets" else [],
            layers=_texts(raw.get("layers"), "layers"),
            packages=_texts(raw.get("packages"), "packages"),
            tool_set=tool_set, created_by=by,
        )  # fmt: skip


def shown(sheet: Sheet) -> list[QuantityTable]:
    return list(QuantityTable.objects.filter(sheet=sheet, removed_at__isnull=True).order_by("pk"))


def find(sheet: Sheet, raw: object) -> QuantityTable:
    row = None
    if str(raw).isdecimal():
        row = next((t for t in shown(sheet) if t.pk == int(str(raw))), None)
    if row is None:
        raise TableRefused("no such quantity table on this sheet")
    return row


@transaction.atomic
def remove(sheet: Sheet, raw: object, *, by: User) -> None:
    row = find(sheet, raw)
    row.removed_by, row.removed_at, row.updated_by = by, timezone.now(), by
    with audit_context(person=str(by.pk), reason=f"Quantity table removed from {sheet}"):
        row.save()


def lines(table: QuantityTable) -> list[DetailLine]:
    """The current lines the table counts."""
    found = current_lines(table.bid).select_related("measurement")
    if table.scope == "This sheet":
        found = found.filter(sheet_id=table.sheet_id)
    elif table.scope == "Chosen sheets":
        found = found.filter(sheet_id__in=table.sheets)
    if table.packages:
        found = found.filter(package__in=table.packages)
    if table.tool_set:
        found = found.filter(measurement__tool_set=table.tool_set)
    rows = list(found.order_by("item_id"))
    return [ln for ln in rows if layer_of(ln) in table.layers] if table.layers else rows


def _extra(line: DetailLine, column: str) -> str:
    if column == "Tag":
        return line.measurement.tag if line.measurement else ""
    value: str = getattr(line, column.lower())
    return value


def _sample(held: list[DetailLine]) -> dict[str, Any] | None:
    m = next((ln.measurement for ln in held if ln.measurement), None)
    if m is None:
        return None
    geo = m.geometry
    return {
        "tool": "Wall" if geo.get("wall") else m.tool,
        "tag": m.tag,
        "mark": geo.get("mark"),
        "hatch": geo.get("hatch", ""),
    }


def rows(table: QuantityTable) -> list[Row]:
    groups: dict[tuple[str, tuple[str, ...], str], list[DetailLine]] = {}
    for line in lines(table):
        key = (line.description, tuple(_extra(line, c) for c in table.columns), line.unit)
        groups.setdefault(key, []).append(line)
    out = []
    for key in sorted(groups, key=lambda k: (k[0].casefold(), k)):
        held = groups[key]
        raw: list[Tracked] = [getattr(ln, "raw_quantity") for ln in held]  # noqa: B009
        out.append(Row(_sample(held), key[0], key[1], total_text(total(raw)), key[2]))
    return out


def title(table: QuantityTable) -> str:
    """What the table covers, in words."""
    where = table.scope.lower()
    if table.scope == "Chosen sheets":
        named = {s.pk: str(s) for s in Sheet.objects.filter(pk__in=table.sheets)}
        where = ", ".join(named[pk] for pk in table.sheets if pk in named)
    limits = [
        *([f"layers {', '.join(table.layers)}"] if table.layers else []),
        *([f"packages {', '.join(table.packages)}"] if table.packages else []),
        *([f"tool set {table.tool_set}"] if table.tool_set else []),
    ]
    return " · ".join([f"Quantity table: {where}", *limits])


def _content(table: QuantityTable) -> dict[str, Any]:
    return {
        "title": title(table),
        "columns": list(table.columns),
        "rows": [
            {"sample": r.sample, "description": r.description, "extra": list(r.extra),
             "quantity": r.quantity, "unit": r.unit}
            for r in rows(table)
        ],
    }  # fmt: skip


@transaction.atomic
def freeze(sheet: Sheet, raw: object, *, by: User) -> SheetMarkup:
    """Keep what the table shows now as a dated markup; the table itself stays."""
    table = find(sheet, raw)
    content = _content(table)
    day = timezone.localdate().isoformat()
    content["title"] = f"{content['title']} · frozen {day}"
    with audit_context(person=str(by.pk), reason=f"Quantity table frozen on {sheet}"):
        return SheetMarkup.objects.create(
            bid_id=sheet.bid_id, sheet=sheet, kind=TABLE_KIND, created_by=by,
            text=content["title"], geometry={"points": [table.place], "table": content},
        )  # fmt: skip


def for_viewer(sheet: Sheet) -> list[dict[str, Any]]:
    return [{"id": t.pk, "place": t.place, **_content(t)} for t in shown(sheet)]


def options(bid: Bid) -> dict[str, list[Any]]:
    """What a table may be limited to: the bid's current sheets, and the layers, packages and
    tool sets of its lines."""
    held = list(current_lines(bid).select_related("measurement"))
    sheets = Sheet.objects.filter(bid=bid, replaced_by__isnull=True).order_by("pk")
    return {
        "sheets": [[s.pk, str(s)] for s in sheets],
        "layers": sorted({name for ln in held if (name := layer_of(ln))}),
        "packages": sorted({ln.package for ln in held}),
        "tool_sets": sorted(BidToolSet.objects.filter(bid=bid).values_list("name", flat=True)),
    }
