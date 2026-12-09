"""Measurement endpoints for the viewer (design 8.1 step 6, 8.2; B35a).

GET lists a sheet's saved measurements with their geometry (so each can be highlighted
again) and whether the scaled tools are open; POST saves one measurement (JSON body: tool,
geometry, package, description, tag, depth). Only the bid team opens them (4A, B17
_open_bid); Administrators are refused. Writes are change-logged by the B12 signals.
"""

import json
import uuid

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods

from app.estimating.pages import _open_bid
from app.takeoff.measuring import MeasurementRefused, as_json, save_measurement
from app.takeoff.models import Sheet
from app.takeoff.register import lock_reason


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
        try:
            row = save_measurement(
                sheet,
                tool=str(body.get("tool", "")),
                geometry=body.get("geometry"),
                package=str(body.get("package", "")),
                description=str(body.get("description", "")),
                tag=str(body.get("tag", "")),
                depth=body.get("depth"),
                by=user,
            )
        except MeasurementRefused as e:
            return JsonResponse({"error": str(e)}, status=400)
        return JsonResponse(as_json(row), status=201)
    rows = sheet.measurements.order_by("created_at", "pk")
    reason = lock_reason(sheet)
    return JsonResponse({
        "sheet": sheet.pk,
        "label": str(sheet),
        "scaled_tools_open": reason == "",
        "locked_because": reason,
        "measurements": [as_json(r) for r in rows],
    })  # fmt: skip
