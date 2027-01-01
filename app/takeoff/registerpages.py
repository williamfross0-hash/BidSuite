"""The Sheet Register page and the viewer's scale check (design 8.1 steps 3 and 4, 8.3; B96).

    /bids/<bid_id>/takeoff/register/                         GET, POST
    /bids/<bid_id>/takeoff/sheets/<sheet_id>/scale-check/    POST (JSON, from the viewer)

Before B96 no page called register.register_file, register.record_scale_check or
aids.mark_revision (only tests and the AI evaluation kit did), so drawings uploaded to a bid
never reached the Sheet Register, no sheet could pass a scale check, and the Length, Area and
Volume tools stayed locked everywhere.

The register page lists the bid's current PDF documents not yet on the register, each with
Add to the Sheet Register (the analyzer adds one sheet per page, 8.1 step 3); every sheet on
the register with its sheet number, title, discipline, revision and date for a person to
fill (TKO-01 proposes them, 8.1 step 3), its scale state, a link to the viewer, and "This
sheet replaces" for a revised sheet (8.3: the old sheet's lines move with their Item IDs and
are flagged for re-measure). Every form posts an "action"; a refusal is shown beside it.

The scale check endpoint takes the two picked ends in PDF points, the stated scale and the
written value, and records pass or fail against the bid's tolerance (intake.scale_check_input,
register.record_scale_check). Only the bid team opens either (4A, _open_bid).

B109a: two more actions, posted from this page or the viewer (back=viewer returns there):
"progress" sets the 8.3a sheet progress (Not started, In progress, Complete, or Not used with
a reason; aids.set_progress), and "remeasure" clears a line's re-measure flag once a person
has checked it (8.2, 8.3; aids.remeasure_checked). Before B109a neither had a page, so a
sheet could never be marked Not used (QA check 1) and a revised sheet's lines blocked the
label for good (REMEASURE). The page shows the progress totals (8.3a "the register shows
totals") and each sheet's flagged lines.

TODO(design): 8.1 step 3 gives no rule for editing register fields after TKO-01; a person
edits them here (change-logged). The date is a calendar date or blank for Unknown.
"""

import json
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from app.core.models import BidFile, User
from app.estimating.grids import team_people
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.rules.contracts import Marker
from app.rules.tracked import TrackedDate
from app.takeoff import aids, intake, liveview, regions, register, scaleapply
from app.takeoff.contracts import Point
from app.takeoff.models import SHEET_PROGRESS, DetailLine, Sheet, SupersededLine

TEXT_FIELDS = ("sheet_number", "title", "discipline", "revision")
ADD_SET = "add_set"  # T16e: add, then match with the earlier sheets
ENTERED = "entered on the Sheet Register page"


class Refused(ValueError):
    """A register entry that cannot be read; the message says what to enter."""


def unregistered(bid: Bid) -> QuerySet[BidFile]:
    """The bid's current PDF documents with no sheet on the register yet."""
    registered = Sheet.objects.filter(bid=bid).values_list("bid_file_id", flat=True)
    return (
        BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False, name__iendswith=".pdf")
        .exclude(pk__in=registered)
        .order_by("name", "revision")
    )


def _sheet(bid: Bid, raw: str) -> Sheet:
    sheet = Sheet.objects.filter(bid=bid, pk=int(raw) if raw.isdecimal() else -1).first()
    if sheet is None:
        raise Refused("choose a sheet of this bid's register")
    return sheet


def _date(text: str) -> TrackedDate:
    text = text.strip()
    if not text:
        return TrackedDate.unknown("not entered")
    try:
        return TrackedDate(date.fromisoformat(text), Marker.NONE, source_ref=ENTERED)
    except ValueError:
        raise Refused("Date: enter a date as YYYY-MM-DD, or leave it blank for Unknown") from None


def _do(action: str, bid: Bid, user: User, p: Any) -> str:
    """Run one posted action; returns a short note for the page."""
    if action in ("add", ADD_SET):
        raw = p.get("file", "")
        row = unregistered(bid).filter(pk=int(raw) if raw.isdecimal() else -1).first()
        if row is None:
            raise Refused("choose a current PDF of this bid that is not on the register yet")
        sheets = register.register_file(bid, row, user)
        return f"{row.name}: {len(sheets)} sheet(s) added to the register."
    if action == "assign":  # T16f (8.9.5)
        chosen = [_sheet(bid, raw) for raw in p.getlist("sheets")]
        who = next((u for u in team_people(bid) if str(u.pk) == p.get("person")), None)
        if who is None and p.get("person") != "nobody":
            raise Refused("choose a person on this bid's team, or nobody")
        changed = liveview.assign(chosen, who, by=user)
        return f"{changed} sheet(s) assigned to {liveview.person_name(who) if who else 'nobody'}."
    sheet = _sheet(bid, p.get("sheet", ""))
    if action == "edit":
        for name in TEXT_FIELDS:
            setattr(sheet, name, p.get(name, "").strip())
        setattr(sheet, "sheet_date", _date(p.get("sheet_date", "")))  # noqa: B010
        sheet.updated_by = user
        sheet.save()
        return f"Sheet {sheet} saved."
    if action == "progress":
        aids.set_progress(sheet, p.get("progress", ""), by=user, reason=p.get("reason", ""))
        shown = sheet.progress + (f" ({sheet.not_used_reason})" if sheet.not_used_reason else "")
        return f"Sheet {sheet}: {shown}."
    if action == "remeasure":
        line = DetailLine.objects.filter(bid=bid, sheet=sheet, item_id=p.get("item", "")).first()
        if line is None:
            raise Refused("choose a line on this sheet")
        aids.remeasure_checked(line, by=user)
        return f"{line.item_id}: re-measure flag cleared."
    if action == "revision":
        old = _sheet(bid, p.get("replaces", ""))
        moved = aids.mark_revision(old, sheet, p.get("revision_tag", ""), by=user)
        gone = SupersededLine.objects.filter(line__in=moved).count()
        current = len(moved) - gone  # BS-016: a superseded line needs no new measurement
        return f"{sheet} replaces {old}: {current} line(s) moved and flagged for re-measure."
    raise Refused("unknown action")


def flagged(sheet: Sheet) -> list[DetailLine]:
    """The sheet's lines still flagged for re-measure (8.2, 8.3)."""
    return list(sheet.detail_lines.filter(remeasure=True).order_by("item_id"))


def _sets(sheets: list[Sheet]) -> list[BidFile]:
    """T16e: the files on the register that could replace sheets of another file."""
    files = {s.bid_file_id: s.bid_file for s in sheets}
    return sorted(files.values(), key=lambda f: f.pk, reverse=True) if len(files) > 1 else []


def _context(bid: Bid) -> dict[str, Any]:
    sheets = [(s, register.lock_reason(s)) for s in aids.register_sheets(bid.bid_id)]
    for s, _ in sheets:
        setattr(s, "flagged", flagged(s))  # noqa: B010  (shown under the sheet)
        name = liveview.person_name(s.assigned_to) if s.assigned_to else ""
        setattr(s, "assigned_name", name)  # noqa: B010
    return {"bid": bid, "files": unregistered(bid), "sheets": sheets,
            "people": [(u.pk, liveview.person_name(u)) for u in team_people(bid)],
            "assigned": liveview.assigned_totals(bid),
            "sets": _sets([s for s, _ in sheets]),
            "totals": aids.progress_totals(bid.bid_id), "progress": SHEET_PROGRESS}  # fmt: skip


@require_http_methods(["GET", "POST"])
def register_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    if request.method == "GET":
        return render(request, "takeoff/register.html",
                      _context(bid) | {"note": request.GET.get("saved", "")})  # fmt: skip
    action = request.POST.get("action", "")
    back = request.POST.get("back") == "viewer"
    try:
        note = _do(action, bid, user, request.POST)
    except (Refused, register.RegisterRefused, aids.AidRefused, liveview.AssignRefused) as e:
        if back:
            return redirect(_viewer(bid, request.POST.get("sheet", ""), error=str(e)))
        context = _context(bid) | {"error": str(e), "error_for": action,
                                   "error_sheet": request.POST.get("sheet", "")}  # fmt: skip
        return render(request, "takeoff/register.html", context, status=400)
    if back:
        return redirect(_viewer(bid, request.POST.get("sheet", ""), saved=note))
    if action == ADD_SET:
        to = reverse("takeoff_replace_set", args=[bid.bid_id, int(request.POST["file"])])
        return redirect(f"{to}?{urlencode({'saved': note})}")
    return redirect(f"{request.path}?{urlencode({'saved': note})}")


def _viewer(bid: Bid, sheet: str, **query: str) -> str:
    target = (
        reverse("takeoff_sheet_viewer", args=[bid.bid_id, int(sheet)])
        if sheet.isdecimal()
        else reverse("takeoff_register", args=[bid.bid_id])
    )
    return f"{target}?{urlencode(query)}"


def _point(raw: object) -> Point:
    if not isinstance(raw, list | tuple) or len(raw) != 2:
        raise Refused("pick the two ends of a written dimension")
    try:
        x, y = (Decimal(str(v)) for v in raw)
    except InvalidOperation:
        raise Refused("a picked point is not a number") from None
    if not (x.is_finite() and y.is_finite()):
        raise Refused("a picked point is not a number")
    return Point(x, y)


@require_POST
def scale_check(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    """Record one scale check (8.1 step 4): JSON {first: [x, y], second: [x, y],
    stated_scale, written_value}; answers the result and whether the tools are open.
    {apply_to: [sheet ids]} applies this sheet's passing check to those sheets (8.9.1)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = get_object_or_404(Sheet, pk=sheet_id, bid=bid, replaced_by__isnull=True)
    try:
        body = json.loads(request.body or b"{}")
        if not isinstance(body, dict):
            raise Refused("the request is not a JSON object")
        if "apply_to" in body:  # 8.9.1: this sheet's passing check, applied to other sheets
            rows = scaleapply.apply(sheet, body["apply_to"], user)
            return JsonResponse({"applied": [str(row.sheet) for row in rows]}, status=201)
        ends = [_point(body.get("first")), _point(body.get("second"))]
        entry = intake.scale_check_input(
            bid, ends, stated_scale=str(body.get("stated_scale", "")).strip(),
            written_value=str(body.get("written_value", "")).strip(),
        )  # fmt: skip
        region = None
        if body.get("region"):  # 8.9.1 Scale regions
            two = body["region"]
            if not isinstance(two, list) or len(two) != 2:
                raise Refused("the detail's rectangle is two opposite corners")
            region = regions.corners(_point(two[0]), _point(two[1]))
        row = register.record_scale_check(
            sheet, entry, user, view=str(body.get("view", "")), region=region
        )
    except (Refused, intake.IntakeRefused, ValueError) as e:  # ApplyRefused is a ValueError
        return JsonResponse({"error": str(e)}, status=400)
    reason = register.lock_reason(sheet)
    return JsonResponse(
        {"result": row.result, "scaled_tools_open": reason == "", "locked_because": reason},
        status=201,
    )
