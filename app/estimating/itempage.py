"""One page for one item: /bids/<uuid>/items/<item ID>/ (bid_item; block B133; design 6.2,
11.2a "Find anything"; bsbugs BS-UI-1 phase UI-4).

It gathers what the bid holds on one Item ID: the item itself, its takeoff line, every grid row
that names it (estimate, quotes, RFIs, compliance, risks, scope and so on) and its latest
changes. Each row links to where it is changed. The page reads only: it adds no record and works
out no figure of its own.

TODO(design): 11.2 lists no item page and 6.2 names none: this is the owner's request (BS-UI-1).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.apps import apps as django_apps
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from app.core.models import ChangeLog, Item, User
from app.estimating.grids import GRIDS, Grid
from app.estimating.gridshow import shown, tracked_shown
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.rules.tracked import Tracked

CHANGES = 20  # the newest changes listed; the change log keeps them all
FIRST = 8  # values shown at once per row; the others are folded
# The order of the work: what it is, what it costs, who quotes it, then what is open on it.
ORDER = ("scope-assignments", "estimate", "quotes", "quote-coverage", "rfi", "compliance",
         "risks", "exclusions", "allowances")  # fmt: skip


@dataclass(frozen=True)
class Record:
    """One row that names the item."""

    name: str
    url: str
    values: tuple[tuple[str, str], ...]  # (label, text), the filled ones first
    more: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Part:
    key: str
    title: str
    url: str  # the grid, or the takeoff
    records: tuple[Record, ...]


@dataclass(frozen=True)
class ItemChange:
    on: datetime
    person: str
    record: str
    field: str
    old: str
    new: str


def _split(values: Iterable[tuple[str, str]]) -> dict[str, tuple[tuple[str, str], ...]]:
    filled = tuple((label, text) for label, text in values if text)
    return {"values": filled[:FIRST], "more": filled[FIRST:]}


def _grid_rows(grid: Grid, bid: Bid, item_id: str) -> list[Any]:
    """The grid's rows that name the item; an empty list when it has no item column."""
    linked = next((c for c in grid.columns if c.kind == "items"), None)
    if linked is not None:
        found = linked.target._default_manager.filter(bid=bid, item_id=item_id)  # type: ignore[union-attr]
        key = grid.id_column.name
        return list(grid.of(bid).filter(**{f"{key}__in": found.values(key)}).order_by(key))
    if grid.column("item_id") is None:
        return []
    return list(grid.of(bid).filter(item_id=item_id).order_by(*grid.key_names))


def quantity(line: Any) -> Tracked:
    """The measured quantity of a takeoff line (a TrackedField, read as its Tracked value)."""
    value: Tracked = line.raw_quantity
    return value


def _takeoff(bid: Bid, item_id: str) -> tuple[Part, list[Any]]:
    """The takeoff line (app.takeoff imports estimating, not back)."""
    model = django_apps.get_model("takeoff", "DetailLine")
    lines = list(model.objects.filter(bid=bid, item_id=item_id))
    records = tuple(
        Record(
            item_id,
            reverse("takeoff_line", args=[bid.bid_id, item_id]),
            **_split(
                (
                    ("Description", line.description),
                    ("Measured quantity", tracked_shown(quantity(line))),
                    ("Unit", line.unit),
                    ("Sheet", line.sheet_ref),
                    ("Detail", line.detail),
                    ("Location", line.location),
                    ("System", line.system),
                    ("Size", line.size),
                    ("Material", line.material_spec),
                    ("How it was measured", line.method),
                    ("Confidence", line.confidence),
                    ("RFI", line.linked_rfi_id),
                    ("Notes", line.notes),
                )
            ),
        )
        for line in lines
    )
    return Part("takeoff", "Takeoff", reverse("takeoff_page", args=[bid.bid_id]), records), lines


def parts(bid: Bid, item_id: str) -> tuple[list[Part], list[Any]]:
    """Every part of the bid with a record of the item, and the records themselves."""
    takeoff, seen = _takeoff(bid, item_id)
    found = [takeoff]
    for key in sorted(GRIDS, key=lambda k: (ORDER.index(k) if k in ORDER else len(ORDER), k)):
        grid = GRIDS[key]
        rows = _grid_rows(grid, bid, item_id)
        if not rows:
            continue
        grid.preload(rows)
        seen += rows
        skip = {"item_id", *(c.name for c in grid.columns if c.kind == "items")}
        cols = [c for c in grid.columns if c.listed and c.name not in skip]
        records = tuple(
            Record(
                grid.ident(row),
                reverse("bid_grid_row", args=[bid.bid_id, key, grid.ident(row)]),
                **_split((c.header, shown(bid, row, c).text) for c in cols),
            )
            for row in rows
        )
        found.append(Part(key, grid.title, reverse("bid_grid", args=[bid.bid_id, key]), records))
    return [p for p in found if p.records], seen


def _plain(text: str, linked: str = "another record") -> str:
    """A logged value as a person reads it (BS-125): no long record number, no fractions of a
    second, Yes and No. The change log itself is not touched."""
    text = re.sub(r"(\bbid )?\b[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", linked, text).strip()
    text = re.sub(r"^(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d):\d\d[\d.]*(\+00:00|Z)?$", r"\1 \2 UTC", text)
    return {"True": "Yes", "False": "No"}.get(text, text)


def changes(records: Iterable[Any]) -> list[ItemChange]:
    """The newest changes of the item and of its records, from the change log (6.1)."""
    wanted = Q()
    for record in records:
        wanted |= Q(record_type=record._meta.label, record_id=str(record.pk))
    rows = list(
        ChangeLog.objects.filter(wanted, old__isnull=False).order_by("-change_id")[:CHANGES]
    )
    people = {int(r.person) for r in rows if r.person.isdecimal()}
    names = {str(k): v for k, v in User.objects.filter(pk__in=people).values_list("pk", "username")}
    return [
        ItemChange(r.timestamp, names.get(r.person, r.person or "BidSuite"), _plain(r.record, ""),
                   r.field.replace("_", " "), _plain(r.old or ""), _plain(r.new or ""))
        for r in rows
    ]  # fmt: skip


@require_GET
def item_page(request: HttpRequest, bid_id: uuid.UUID, item_id: str) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    _user, bid = opened
    item = Item.objects.filter(bid=bid, item_id=item_id).first()
    if item is None:
        raise Http404
    found, records = parts(bid, item_id)
    context = {
        "bid": bid,
        "item": item,
        "parts": found,
        "children": Item.objects.filter(bid=bid, parent_item_id=item_id).order_by("item_id"),
        "changes": changes([item, *records]),
    }
    return render(request, "estimating/item.html", context)
