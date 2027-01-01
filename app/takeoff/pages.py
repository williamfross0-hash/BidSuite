"""The takeoff viewer page (design 8.1 step 6, 8.3a rows 1-3, 11.2a; B35b).

One sheet is shown with the PDF.js viewer served by BidSuite (CLAUDE.md 3, design 4.1). The
page loads the sheet's PDF through the B13b checked download (permission-checked and logged),
draws with the Count, Length, Area (with Add deduction) and Volume tools and saves each
measurement through the B35a endpoint (takeoff_sheet_measurements). The sheet's saved
measurements are embedded in the page so each is highlighted again on its sheet.

Length, Area and Volume are shown locked, with the reason, on a failed or not-to-scale sheet
(8.1 step 4, B34 lock_reason); the endpoint refuses them as well. Only the bid team opens the
page (4A, estimating.pages._open_bid); Administrators are refused.

PDF.js (npm pdfjs-dist 6.5.438, Apache-2.0, LICENSE beside it) and the viewer script are
served by asset() from a fixed list, so the viewer works without a static-files setting
(production has no STATIC_ROOT or static route).

The package list shows the bid's intake quote packages (8.1 step 1; B67b), each by its Item ID
prefix and scope description.
B109a: the save panel also takes the line's confidence and T4 columns (cost code, system,
size, material/spec, schedule/class, detail, location, purchase unit and units per purchase
unit, linked RFI, notes), so each measurement is saved with its Takeoff Detail line
(measuredline.save_measured_line). The page lists the lines on this sheet with a Highlight
button, the sheet's progress (8.3a) and its lines flagged for re-measure (8.3), each posted
to the Sheet Register page with back=viewer. Package, system, size and the other fields
are remembered between measurements and across reloads in the browser (8.3a; localStorage,
never sent anywhere), except the package, which starts blank after a reload unless the bid
has one package (8.1 step 6).
"""

import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_GET

from app.estimating.models import Bid
from app.estimating.pages import _open_bid, _signed_in_user
from app.takeoff import (
    bidtools,
    comparing,
    intake,
    liveview,
    markups,
    measure,
    quantitytables,
    scaleapply,
    spaces,
    symbolsearch,
    viewerchoices,
)
from app.takeoff.aids import register_sheets
from app.takeoff.contracts import ScaleResult
from app.takeoff.legends import symbol_options
from app.takeoff.linetools import segments
from app.takeoff.measure import HATCHES, MARK_COLOURS, MARK_SHAPES
from app.takeoff.measuredline import LINE_FIELDS, line_settings
from app.takeoff.measuring import as_json
from app.takeoff.models import (
    CONFIDENCE,
    MARKUP_KINDS,
    SHEET_PROGRESS,
    TABLE_COLUMNS,
    DetailLine,
    Measurement,
    Sheet,
)
from app.takeoff.register import detail_checks, latest_check, lock_reason

STATIC = Path(__file__).resolve().parent / "static" / "takeoff"
ASSETS: dict[str, str] = {
    "pdfjs/pdf.min.mjs": "text/javascript",
    "pdfjs/pdf.worker.min.mjs": "text/javascript",
    "pdfjs/LICENSE": "text/plain; charset=utf-8",
    "viewer.mjs": "text/javascript",
    "vectors.mjs": "text/javascript",  # T16a the drawing's own lines, for Snap (8.9.5)
    "fill.mjs": "text/javascript",  # T16b Fill (8.9.5)
    "splitview.mjs": "text/javascript",  # B83d2b2 split view (11.2a)
}
TOOLS = ("Count", "Length", "Area", "Volume")
SCALED = ("Length", "Area", "Volume")
CHOOSE = "- Choose a package -"  # 8.1 step 6
FIELD_LABELS = {
    "cost_code": "Cost Code",
    "system": "System",
    "size": "Size",
    "material_spec": "Material/Spec Ref",
    "schedule_class": "Schedule/Class/Rating",
    "detail": "Detail",
    "location": "Location (floor, area, grid)",
    "purchase_unit": "Purchase Unit",
    "units_per_purchase": "Units per Purchase Unit",
    "linked_rfi_id": "Linked RFI ID",
    "notes": "Notes",
}  # fmt: skip  (8.2 / 7.4b T4 names)
if set(FIELD_LABELS) != {*LINE_FIELDS, "units_per_purchase"}:  # kept in step with measuredline
    raise ImportError("FIELD_LABELS must name every viewer line field")


MARKUP_TOOLS = (  # B166: the button and what it says when pointed at
    ("Note", "Type the text, then click where the note goes"),
    ("Arrow", "Click the tail, then the tip; the text sits at the tail"),
    ("Cloud", "Click two opposite corners around what changed or needs a question"),
    ("Highlight", "Click two opposite corners of the part to highlight"),
    ("Dimension", "Click two points; the distance is shown and kept as a markup"),
)
CHECK_TOOLS = (  # 8.9.2: look-only; "Keep as a note" saves a Check markup
    ("Angle", "Angle", "Click a point on one line, the corner, then a point on the other line"),
    ("Diameter", "Diameter", "Click two points across the circle"),
    ("Radius", "Radius", "Click the centre, then a point on the edge"),
    ("Radius3", "3-point radius", "Click three points on the edge of a curve"),
)
if tuple(k for k, _ in MARKUP_TOOLS) != MARKUP_KINDS:
    raise ImportError("MARKUP_TOOLS must name every markup kind")


def sheet_lines(sheet: Sheet) -> list[DetailLine]:
    """The current (not superseded) Takeoff Detail lines on this sheet."""
    return list(
        sheet.detail_lines.filter(superseded__isnull=True)
        .select_related("measurement__space")
        .order_by("item_id")
    )


def packages(bid: Bid) -> list[tuple[str, str]]:
    """(Item ID prefix, scope description) of the bid's intake quote packages (8.1 step 1)."""
    return [(p.prefix, p.scope_description) for p in intake.packages(bid)]


def package_choices(bid: Bid) -> tuple[list[tuple[str, str]], str]:
    """The package list and the one chosen at the start: "" (CHOOSE) unless exactly one."""
    found = packages(bid)
    return found, found[0][0] if len(found) == 1 else ""


def readout_scale(sheet: Sheet, reason: str) -> dict[str, str]:
    """Real length per PDF point for the readout (a display aid; the endpoint recomputes the
    saved quantity in Decimal). Empty while the scaled tools are locked."""
    check = latest_check(sheet)
    if reason or check is None:
        return {"per_point": "", "unit": ""}
    per_point = measure._real_per_point(check.stated_scale, check.metric)  # noqa: SLF001
    return {"per_point": str(per_point), "unit": "M" if check.metric else "LF"}


def detail_views(sheet: Sheet, reason: str) -> list[dict[str, Any]]:
    """B167: the sheet's detail views with a passing scale check, for the "Scale used" list and
    the readout (a display aid, as readout_scale)."""
    if reason:
        return []
    out: list[dict[str, Any]] = []
    for check in detail_checks(sheet):
        passed = check.result == ScaleResult.PASS
        if not passed and check.region is None:
            continue
        per_point = ""  # 8.9.1: a region whose check failed is shown, and measures nothing
        if passed:
            per_point = str(measure.real_per_point(check.stated_scale, check.metric))
        region = None if check.region is None else [str(v) for v in check.region]
        out.append({"name": check.view, "scale": check.stated_scale, "per_point": per_point,
                    "unit": "M" if check.metric else "LF", "region": region})  # fmt: skip
    return out


def layer_names(bid: Bid) -> list[str]:
    """8.9.3: the layers already named on this bid, to choose from; a package is always one."""
    named = Measurement.objects.filter(bid=bid).exclude(layer="").order_by("layer")
    return list(named.values_list("layer", flat=True).distinct())


def earlier_revision(sheet: Sheet) -> dict[str, object] | None:
    """B167: the sheet this one replaced (8.3 Revisions), to lay under it for comparison."""
    old = Sheet.objects.filter(replaced_by=sheet).select_related("bid_file").order_by("-pk").first()
    if old is None:
        return None
    pdf = reverse(
        "bid_file_download",
        kwargs={"bid_ref": old.bid_file.bid_ref, "file_id": old.bid_file.file_id},
    )
    return {
        "pdf": pdf,
        "page": old.page,
        "label": f"{old} revision {old.revision or 'Unknown'}",
        "compare_url": reverse("takeoff_sheet_comparison", args=[sheet.bid_id, sheet.pk]),
        "compared": comparing.for_viewer(sheet),
    }


def neighbours(sheet: Sheet) -> tuple[Sheet | None, Sheet | None]:
    """B109h: the sheets before and after this one in the register order (8.3; Linux port).
    TODO(design): 8.1 names no sheet-to-sheet links on the viewer; register order is used."""
    order = list(register_sheets(sheet.bid_id))
    if sheet not in order:  # a replaced sheet: no neighbours
        return None, None
    i = order.index(sheet)
    return (order[i - 1] if i else None), (order[i + 1] if i + 1 < len(order) else None)


def shown_measurements(sheet: Sheet) -> list[dict[str, Any]]:
    """B167: a measurement whose line was superseded (for example measured again) is not drawn."""
    gone = DetailLine.objects.filter(bid=sheet.bid, superseded__isnull=False).values("item_id")
    rows = sheet.measurements.exclude(item_id__in=gone).order_by("created_at", "pk")
    return [as_json(r) for r in rows]


def shown_lines(sheet: Sheet) -> list[DetailLine]:
    """sheet_lines() with what only the page shows: feet and inches, and where to split."""
    lines = sheet_lines(sheet)
    feet = intake.in_feet_and_inches(sheet.bid)  # 8.9.1: shown only, never stored
    for ln in lines:  # 8.9.2 Split a run: where a measured Length on this sheet can be split
        m = ln.measurement
        parts = segments(m) if m is not None and m.sheet_id == sheet.pk else []
        unit = m.unit if m is not None else ""
        split_at = []
        for n in range(1, len(parts)):
            size = sum(parts[:n], Decimal(0))
            said = measure.feet_inches(size) if feet and unit == "LF" else f"{size} {unit}"
            split_at.append((n, f"after segment {n} ({said})"))
        quantity = getattr(ln, "raw_quantity").value  # noqa: B009
        in_feet = feet and ln.unit == "LF" and quantity is not None
        setattr(ln, "in_feet", measure.feet_inches(quantity) if in_feet else "")  # noqa: B010
        setattr(ln, "split_choices", split_at)  # noqa: B010 (a page-only value, not a field)
    return lines


def line_facts(sheet: Sheet, lines: list[DetailLine]) -> list[dict[str, Any]]:
    return [
        {"item_id": ln.item_id, **line_settings(ln),
         "drawn_here": ln.measurement is not None and ln.measurement.sheet_id == sheet.pk}
        for ln in lines
    ]  # fmt: skip


def scale_facts(sheet: Sheet) -> dict[str, Any]:
    """T16f: when this changes, the page has to be loaded again to measure."""
    reason = lock_reason(sheet)
    return {
        "locked_because": reason,
        "scale": readout_scale(sheet, reason),
        "views": detail_views(sheet, reason),
    }


@require_GET
def viewer(request: HttpRequest, bid_id: uuid.UUID, sheet_id: int) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    sheet = get_object_or_404(
        Sheet.objects.select_related("bid", "bid_file", "assigned_to"), pk=sheet_id, bid=bid
    )
    reason = lock_reason(sheet)
    choices, chosen = package_choices(bid)
    tools = [
        {"name": t, "locked": reason if t in SCALED else ""} for t in TOOLS
    ]  # fmt: skip
    shown_version = liveview.version(sheet)  # read first: a save meanwhile shows within seconds
    measurements = shown_measurements(sheet)
    lines = shown_lines(sheet)
    feet = intake.in_feet_and_inches(bid)  # 8.9.1: shown only, never stored
    before, after = neighbours(sheet)
    pdf_url = reverse(
        "bid_file_download",
        kwargs={"bid_ref": sheet.bid_file.bid_ref, "file_id": sheet.bid_file.file_id},
    )
    config = {
        "pdf": pdf_url,
        "page": sheet.page,
        "measurements_url": reverse("takeoff_sheet_measurements", args=[bid.bid_id, sheet.pk]),
        "scale_check_url": reverse("takeoff_scale_check", args=[bid.bid_id, sheet.pk]),
        "pdfjs": reverse("takeoff_asset", args=["pdfjs/pdf.min.mjs"]),
        "vectors": reverse("takeoff_asset", args=["vectors.mjs"]),
        "fill": reverse("takeoff_asset", args=["fill.mjs"]),
        "worker": reverse("takeoff_asset", args=["pdfjs/pdf.worker.min.mjs"]),
        "locked_because": reason,
        "scale": readout_scale(sheet, reason),
        "measurements": measurements,
        "views": detail_views(sheet, reason),
        "feet_inches": feet,
        "choices": viewerchoices.choices_of(user, bid.bid_id),
        "tool_sets": bidtools.for_viewer(bid),
        "tools_url": reverse("takeoff_bid_tools", args=[bid.bid_id]),
        "tables": quantitytables.for_viewer(sheet),
        "table_options": quantitytables.options(bid),
        "tables_url": reverse("takeoff_sheet_tables", args=[bid.bid_id, sheet.pk]),
        "sheet_id": sheet.pk,
        "symbols_url": reverse("takeoff_sheet_symbols", args=[bid.bid_id, sheet.pk]),
        "symbol_searches": symbolsearch.open_on(sheet),
        "spaces": spaces.for_viewer(sheet),
        "spaces_url": reverse("takeoff_sheet_spaces", args=[bid.bid_id, sheet.pk]),
        "choices_url": reverse("takeoff_viewer_choices", args=[bid.bid_id]),
        "earlier": earlier_revision(sheet),
        "markups_url": reverse("takeoff_sheet_markups", args=[bid.bid_id, sheet.pk]),
        "markups": [markups.as_json(m) for m in markups.shown(sheet)],
        "lines": line_facts(sheet, lines),
        "live_url": reverse("takeoff_sheet_live", args=[bid.bid_id, sheet.pk]),
        "version": shown_version,
    }  # fmt: skip
    return render(request, "takeoff/viewer.html", {
        "bid": bid,
        "sheet": sheet,
        "tools": tools,
        "packages": choices,
        "chosen": chosen,
        "choose": CHOOSE,
        "locked_because": reason,
        "measurements": measurements,
        "markups": config["markups"],
        "markup_tools": MARKUP_TOOLS,
        "table_columns": TABLE_COLUMNS,
        "check_tools": CHECK_TOOLS,
        "symbols": symbol_options(sheet),
        "scales_found": sheet.scales_found,
        "last_check": latest_check(sheet),
        "detail_checks": detail_checks(sheet),
        "has_regions": any(c.region for c in detail_checks(sheet)),
        "scale_choices": scaleapply.choices(sheet),
        "apply_offers": scaleapply.offers(sheet),
        "applied_note": scaleapply.applied_note(sheet),
        "earlier": config["earlier"],
        "previous_sheet": before,
        "next_sheet": after,
        "config": config,
        "viewer_js": reverse("takeoff_asset", args=["viewer.mjs"]),
        "licence": reverse("takeoff_asset", args=["pdfjs/LICENSE"]),
        "lines": lines,
        "hatches": HATCHES,
        "layer_names": layer_names(bid),
        "mark_shapes": MARK_SHAPES,
        "mark_colours": MARK_COLOURS,
        "unlined": [m for m in measurements if not m["has_line"]],
        "confidence": CONFIDENCE,
        "field_labels": FIELD_LABELS,
        "progress": SHEET_PROGRESS,
        "assigned": liveview.person_name(sheet.assigned_to) if sheet.assigned_to else "",
        "saved": request.GET.get("saved", ""),
        "error": request.GET.get("error", ""),
    })  # fmt: skip


@require_GET
def asset(request: HttpRequest, name: str) -> HttpResponseBase:
    """One file of the fixed list (PDF.js, its LICENSE, the viewer script), signed in only."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    content_type = ASSETS.get(name)
    if content_type is None:
        raise Http404
    response = FileResponse((STATIC / name).open("rb"), content_type=content_type)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, max-age=86400"
    return response
