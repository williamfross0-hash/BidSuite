"""What other people save on a sheet that is open, and who a sheet is assigned to (design
8.9.5; T16f).

    /bids/<bid_id>/takeoff/sheets/<sheet_id>/live/?version=<version>    GET

The viewer asks every few seconds while its page is in sight (no push channel: decision 3).
version() is a fingerprint of everything saved on the sheet. While it is the same the answer
is the version alone; when it differs the answer holds what the page shows: the measurements,
markups, spaces and quantity tables, the rows of the lists under the drawing, and who else
made what. Nothing is saved and nobody is told who is looking.

The question is asked by the page, not by the person, so it is not use of BidSuite: the
session is left exactly as it was, and the idle time of 11.1 runs on.

assign() records who takes off a sheet. It says who does what; it locks nobody out.
"""

import hashlib
import uuid
from collections.abc import Sequence
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.http import require_GET

from app.core.models import User
from app.estimating.grids import team_people
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.takeoff import markups, quantitytables, spaces
from app.takeoff.aids import register_sheets
from app.takeoff.models import DetailLine, Measurement, Sheet, SupersededLine


class AssignRefused(ValueError):
    """The sheets cannot be assigned as asked; the message says why."""


def person_name(user: User) -> str:
    return user.get_full_name() or user.get_username()


@transaction.atomic
def assign(sheets: Sequence[Sheet], person: User | None, *, by: User) -> int:
    """Assign sheets to a person on the bid, or to nobody; how many changed."""
    if not sheets:
        raise AssignRefused("tick at least one sheet")
    changed = 0
    for sheet in sheets:
        if sheet.replaced_by_id is not None:
            raise AssignRefused(f"{sheet.label} has been replaced by a revision")
        if person is not None and person not in team_people(sheet.bid):
            raise AssignRefused("choose a person on this bid's team")
        if sheet.assigned_to_id != (person.pk if person else None):
            sheet.assigned_to = person
            sheet.updated_by = by
            sheet.save()
            changed += 1
    return changed


def assigned_totals(bid: Bid) -> list[tuple[str, int]]:
    """How many register sheets each person has, then how many nobody has."""
    counts: dict[str, int] = {}
    nobody = 0
    for sheet in register_sheets(bid.bid_id).select_related("assigned_to"):
        if sheet.assigned_to is None:
            nobody += 1
        else:
            name = person_name(sheet.assigned_to)
            counts[name] = counts.get(name, 0) + 1
    return [*sorted(counts.items()), ("Nobody", nobody)] if counts else []


def version(sheet: Sheet) -> str:
    """Changes when anything the viewer shows of this sheet is saved, changed or removed. Every
    row's own time counts, not the newest alone: two people's saves may end out of order."""
    lines = DetailLine.objects.filter(
        Q(sheet=sheet) | Q(measurement__sheet=sheet)
        if not sheet.quantity_tables.exists()
        else Q(bid_id=sheet.bid_id)  # a quantity table may cover other sheets
    )
    parts = [
        lines.order_by("pk").values_list("pk", "updated_at"),
        SupersededLine.objects.filter(line__in=lines).order_by("pk").values_list("pk"),
        sheet.measurements.order_by("pk").values_list("pk"),
        *(
            rows.order_by("pk").values_list("pk", "updated_at")
            for rows in (sheet.markups, sheet.spaces, sheet.quantity_tables, sheet.scale_checks)
        ),
        Sheet.objects.filter(pk=sheet.pk).values_list("replaced_by_id", "not_to_scale"),
    ]
    digest = hashlib.sha256()
    for part in parts:
        digest.update(repr(list(part)).encode())
    return digest.hexdigest()[:24]


def _others(sheet: Sheet, me: User) -> dict[str, dict[str, str]]:
    """Who else made each measurement, markup and replacement on this sheet."""
    made = Measurement.objects.filter(sheet=sheet).exclude(created_by=me)
    gone = SupersededLine.objects.filter(line__measurement__sheet=sheet).exclude(created_by=me)
    marked = sheet.markups.exclude(created_by=me).select_related("created_by")
    return {
        "made": {m.item_id: person_name(m.created_by) for m in made.select_related("created_by")},
        "gone": {
            s.line.item_id: person_name(s.created_by)
            for s in gone.select_related("created_by", "line")
        },
        "markups": {
            str(m.pk): person_name(m.created_by) for m in marked.select_related("created_by")
        },
    }


@require_GET
def live(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    from app.takeoff import pages  # noqa: PLC0415 (pages imports this module)

    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = get_object_or_404(Sheet.objects.select_related("bid"), pk=sheet_id, bid=bid)
    now = version(sheet)  # read first: a save while this answer is made shows in the next one
    answer: dict[str, Any] = {"version": now}
    if request.GET.get("version") != now:
        lines = pages.shown_lines(sheet)
        context: dict[str, Any] = {
            "bid": bid,
            "sheet": sheet,
            "lines": lines,
            "measurements": pages.shown_measurements(sheet),
            "markups": [markups.as_json(m) for m in markups.shown(sheet)],
        }
        new = sheet.replaced_by
        answer |= {
            "measurements": context["measurements"],
            "markups": context["markups"],
            "spaces": spaces.for_viewer(sheet),
            "tables": quantitytables.for_viewer(sheet),
            "lines": pages.line_facts(sheet, lines),
            "scale": pages.scale_facts(sheet),
            "others": _others(sheet, user),
            "replaced": None if new is None else {
                "name": str(new), "url": reverse("takeoff_sheet_viewer", args=[bid.bid_id, new.pk])
            },
            "rows": {
                name: render_to_string(f"takeoff/_viewer_{name}_rows.html", context, request)
                for name in ("line", "taken", "markup")
            },
        }  # fmt: skip
    del request.session  # not use of BidSuite: no new "last seen", nothing saved (11.1)
    return JsonResponse(answer)
