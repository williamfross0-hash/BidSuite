"""Measurement endpoints for the viewer (design 8.1 step 6, 8.2; B35a).

GET lists a sheet's saved measurements with their geometry (so each can be highlighted
again) and whether the scaled tools are open; POST saves one measurement (JSON body: tool,
geometry, package, description, tag, depth) together with its Takeoff Detail line (B109a:
confidence and "fields", the T4 columns of the save panel; measuredline.save_measured_line).
A POST with "line_for" (an Item ID) makes the line of a measurement saved before B109a.
T4 (8.9.2): "also" on an Area saves its perimeter, wall area and volume as lines of their own;
"split" (an Item ID) with "at" splits a saved Length into two new lines.
Only the bid team opens them (4A, B17 _open_bid); Administrators are refused. Writes are
change-logged by the B12 signals.
"""

import json
import uuid
from typing import Any

from django.db import transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods, require_POST

from app.core.models import User
from app.estimating.pages import _open_bid
from app.takeoff import (
    bidtools,
    comparing,
    copytools,
    linetools,
    markups,
    quantitytables,
    spacelines,
    spaces,
    symbolsearch,
    viewerchoices,
)
from app.takeoff.measuredline import line_for, save_measured_line, typed_waste
from app.takeoff.measuring import MeasurementRefused, as_json, draw_typed
from app.takeoff.models import DetailLine, Measurement, Sheet
from app.takeoff.register import lock_reason


@require_http_methods(["POST"])
def sheet_markups(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    """B166: add a markup ({kind, geometry, text}) or remove one ({remove: id}). Bid team only."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = get_object_or_404(Sheet, pk=sheet_id, bid=bid)
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"error": "the request is not JSON"}, status=400)
    if not isinstance(body, dict):
        return JsonResponse({"error": "the request is not a JSON object"}, status=400)
    try:
        if "remove" in body:
            row = markups.remove(sheet, body["remove"], user)
            return JsonResponse({"removed": row.pk})
        row = markups.add(
            sheet, kind=str(body.get("kind", "")), geometry=body.get("geometry"),
            text=str(body.get("text", "")), by=user,
        )  # fmt: skip
    except markups.MarkupRefused as e:
        return JsonResponse({"error": str(e)}, status=400)
    return JsonResponse(markups.as_json(row), status=201)


@require_POST
def sheet_spaces(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    """8.9.3 Spaces: {name, parent, outline} makes one; {retire: id} retires one; {fill: true}
    fills the empty locations of this sheet's lines. Answers with the sheet's spaces."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = get_object_or_404(Sheet, pk=sheet_id, bid=bid)
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"error": "the request is not JSON"}, status=400)
    if not isinstance(body, dict):
        return JsonResponse({"error": "the request is not a JSON object"}, status=400)
    status = 200
    done: dict[str, Any]
    try:
        if "retire" in body:
            done = {"retired": spaces.retire(sheet, body["retire"], by=user).full_name}
        elif body.get("fill"):
            done = {"filled": [ln.item_id for ln in spacelines.fill_locations(sheet, by=user)]}
        else:
            row = spaces.add(sheet, name=body.get("name"), outline=body.get("outline"),
                             parent=body.get("parent"), by=user)  # fmt: skip
            status, done = 201, {"space": row.pk}
    except spaces.SpaceRefused as e:
        return JsonResponse({"error": str(e)}, status=400)
    return JsonResponse({**done, "spaces": spaces.for_viewer(sheet)}, status=status)


@require_http_methods(["GET", "POST"])
def sheet_tables(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    """8.9.3 Quantity tables. GET gives the sheet's tables, worked out now. POST {place,
    columns, scope, sheets, layers, packages, tool_set} places one; {freeze: id} keeps a copy
    as a markup; {remove: id} takes one off."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = get_object_or_404(Sheet, pk=sheet_id, bid=bid)
    done: dict[str, Any] = {}
    if request.method == "POST":
        try:
            body = json.loads(request.body or b"{}")
        except ValueError:
            return JsonResponse({"error": "the request is not JSON"}, status=400)
        if not isinstance(body, dict):
            return JsonResponse({"error": "the request is not a JSON object"}, status=400)
        try:
            if "freeze" in body:
                copy = quantitytables.freeze(sheet, body["freeze"], by=user)
                done["markup"] = markups.as_json(copy)
            elif "remove" in body:
                quantitytables.remove(sheet, body["remove"], by=user)
            else:
                done["table"] = quantitytables.place(sheet, body, by=user).pk
        except quantitytables.TableRefused as e:
            return JsonResponse({"error": str(e)}, status=400)
    done["tables"] = quantitytables.for_viewer(sheet)
    return JsonResponse(done, status=201 if {"markup", "table"} & done.keys() else 200)


@require_http_methods(["GET", "POST"])
def sheet_symbols(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    """8.9.5 Symbol search. POST {box: [[x, y], [x, y]], turned, sheets: [ids]} asks for one
    search on each sheet; GET ?search=<id> tells how one of this sheet is getting on, and GET
    alone lists the ones no count was saved from."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = get_object_or_404(Sheet, pk=sheet_id, bid=bid)
    try:
        if request.method == "GET":
            if "search" in request.GET:
                found = symbolsearch.search_of(sheet, request.GET["search"])
                return JsonResponse(symbolsearch.as_json(found))
            return JsonResponse({"searches": symbolsearch.open_on(sheet)})
        body = json.loads(request.body or b"{}")
        if not isinstance(body, dict):
            return JsonResponse({"error": "the request is not a JSON object"}, status=400)
        sheets = body.get("sheets") or []
        rows = symbolsearch.ask(
            sheet, box=body.get("box"), turned=bool(body.get("turned", True)),
            sheets=sheets if isinstance(sheets, list) else [], by=user,
        )  # fmt: skip
    except symbolsearch.SymbolSearchRefused as e:
        return JsonResponse({"error": str(e)}, status=400)
    except ValueError:
        return JsonResponse({"error": "the request is not JSON"}, status=400)
    return JsonResponse({"searches": [symbolsearch.as_json(r) for r in rows]}, status=201)


@require_http_methods(["GET", "POST"])
def sheet_comparison(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    """8.9.5: how the comparison with the earlier revision stands (GET), or compare again
    (POST {} or {pairs: [[old, new], [old, new]]}, the Estimator only)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = get_object_or_404(Sheet, pk=sheet_id, bid=bid)
    status = 200
    try:
        comparing.earlier(sheet)
        if request.method == "POST":
            body = json.loads(request.body or b"{}")
            if not isinstance(body, dict):
                return JsonResponse({"error": "the request is not a JSON object"}, status=400)
            comparing.ask_again(sheet, by=user, pairs=body.get("pairs"))
            status = 201
    except comparing.CompareRefused as e:
        return JsonResponse({"error": str(e)}, status=400)
    except ValueError:
        return JsonResponse({"error": "the request is not JSON"}, status=400)
    return JsonResponse(comparing.for_viewer(sheet), status=status)


@require_POST
def viewer_choices(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """8.9.3: keep the signed-in person's own viewer choices ({"captions": true, ...})."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    try:
        change = json.loads(request.body or b"{}")
        return JsonResponse(viewerchoices.keep(user, bid.bid_id, change))
    except viewerchoices.ChoiceRefused as e:
        return JsonResponse({"error": str(e)}, status=400)
    except ValueError:
        return JsonResponse({"error": "the request is not JSON"}, status=400)


LINE_ACTIONS = ("split", "split_spaces", "copy_as", "change_to", "offset")


def _from_line(
    old: DetailLine, action: str, body: dict[str, Any], user: User
) -> tuple[Measurement, DetailLine]:
    """8.9.2 Copy as, Change to and Offset. The body names the line under the action."""
    said = {k: str(body.get(k) or "") for k in ("package", "description")}
    if action == "offset":
        return copytools.offset(
            old, distance=str(body.get("distance") or ""), side=str(body.get("side") or ""),
            by=user, **said,
        )  # fmt: skip
    return copytools.copy_as(
        old, kind=str(body.get("kind") or ""), height=str(body.get("height") or ""),
        depth=str(body.get("depth") or ""), change=action == "change_to", by=user, **said,
    )  # fmt: skip


@require_http_methods(["GET", "POST"])
def sheet_measurements(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = get_object_or_404(Sheet, pk=sheet_id, bid=bid)
    if request.method == "POST":
        try:
            body = json.loads(request.body or b"{}")
        except ValueError:
            return JsonResponse({"error": "the request is not JSON"}, status=400)
        if not isinstance(body, dict):
            return JsonResponse({"error": "the request is not a JSON object"}, status=400)
        fields = body.get("fields") or {}
        if not isinstance(fields, dict):
            return JsonResponse({"error": "fields is a JSON object"}, status=400)
        confidence = str(body.get("confidence", ""))
        extras: list[dict[str, Any]] = []
        try:
            if body.get("draw_typed"):  # 8.9.2 Type the size: the points to draw; nothing saved
                asked = body.get("geometry")
                if not isinstance(asked, dict) or not asked.get("typed"):
                    return JsonResponse({"error": "type the size first"}, status=400)
                points = draw_typed(sheet, str(body.get("tool", "")), asked)
                return JsonResponse({"points": points})
            action = next((k for k in LINE_ACTIONS if body.get(k)), "")
            if action:  # 8.9.2: a new line, or two, from a saved line of this sheet
                old = DetailLine.objects.filter(
                    sheet=sheet, superseded__isnull=True, item_id=str(body[action])
                ).first()
                if old is None:
                    return JsonResponse({"error": "no such line on this sheet"}, status=404)
                if action == "split":
                    parts = linetools.split(old, body.get("at"), by=user)
                    return JsonResponse({"split": [as_json(m) for m, _ in parts]}, status=201)
                if action == "split_spaces":  # 8.9.3
                    parts = spacelines.split_by_space(old, by=user)
                    return JsonResponse({"split": [as_json(m) for m, _ in parts]}, status=201)
                made, made_line = _from_line(old, action, body, user)
                return JsonResponse(
                    as_json(made) | {"confidence": made_line.confidence}, status=201
                )
            if body.get("line_for"):
                row = Measurement.objects.filter(sheet=sheet, item_id=str(body["line_for"])).first()
                if row is None:
                    return JsonResponse({"error": "no such measurement on this sheet"}, status=404)
                line = line_for(row, confidence=confidence, by=user, fields=fields)
            else:
                with transaction.atomic():  # the area and what is also saved, or nothing
                    row, line = save_measured_line(
                        sheet,
                        tool=str(body.get("tool", "")),
                        geometry=body.get("geometry"),
                        package=str(body.get("package", "")),
                        description=str(body.get("description", "")),
                        tag=str(body.get("tag", "")),
                        depth=body.get("depth"),
                        confidence=confidence,
                        fields=fields,
                        by=user,
                        replaces=str(body.get("replaces", "")),
                        layer=str(body.get("layer") or ""),
                        saved_tool=bidtools.picked(bid, body.get("saved_tool")),
                    )
                    if body.get("symbol_search"):  # 8.9.5: which matches this count holds
                        asked_for = symbolsearch.search_of(sheet, body["symbol_search"])
                        symbolsearch.keep_answer(asked_for, row, by=user)
                    if body.get("also"):  # 8.9.2 Also save, on Area
                        extras = [
                            as_json(m) | {"confidence": ln.confidence}
                            for m, ln in linetools.also_save(
                                row, body["also"], confidence=confidence, by=user, fields=fields
                            )
                        ]
        except (MeasurementRefused, symbolsearch.SymbolSearchRefused) as e:
            return JsonResponse({"error": str(e)}, status=400)
        saved = as_json(row) | {
            "confidence": line.confidence, "waste": typed_waste(line), "also": extras,
            "location": line.location,
        }  # BS-105  # fmt: skip
        return JsonResponse(saved, status=201)
    rows = sheet.measurements.order_by("created_at", "pk")
    reason = lock_reason(sheet)
    return JsonResponse({
        "sheet": sheet.pk,
        "label": str(sheet),
        "scaled_tools_open": reason == "",
        "locked_because": reason,
        "measurements": [as_json(r) for r in rows],
    })  # fmt: skip
