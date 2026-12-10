"""Manual takeoff line form (design 8.7a "Line form", 8.2, 11.2a; B39b).

    /bids/<bid_id>/takeoff/lines/new/          GET, POST  a new manual line
    /bids/<bid_id>/takeoff/lines/<item_id>/    GET, POST  a manual line saved again

One line at a time with every 8.2 field. The package list starts blank ("- Choose a
package -") unless the bid has one package (8.1 step 6, pages.package_choices). The sheet
list is the bid's Sheet Register; with no sheet the line cites another bid document and a
short reason. The quantity is typed, or worked out from the Formula or Dimensions text; a
quantity that cannot be found is Unknown with a linked RFI. A refusal re-renders the form
with the reason (status 400) and the typed values. Only the bid team opens the page.
"""

import uuid
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import aids, detail, intakepages
from app.takeoff.manual import entry_of, save_manual
from app.takeoff.models import CONFIDENCE, METHODS, TEXT_COLUMNS, UNITS, DetailLine
from app.takeoff.pages import CHOOSE, package_choices

PAGE = "typed on the manual line form"
QUANTITY_MARKERS = ("", Marker.NOT_VERIFIED.value, Marker.UNKNOWN.value, Marker.KNOWN_ZERO.value)
LABELS = {
    "cost_code": "Cost Code",
    "system": "System",
    "size": "Size",
    "material_spec": "Material/Spec Ref",
    "schedule_class": "Schedule/Class/Rating",
    "detail": "Detail",
    "location": "Location (floor, area, grid)",
    "purchase_unit": "Purchase Unit",
    "linked_rfi_id": "Linked RFI ID",
    "notes": "Notes",
}  # fmt: skip  (8.2 / 7.4b T4 names)
FREE_TEXTS = tuple(LABELS)


def _number(text: str, label: str) -> Decimal:
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation:
        raise ValueError(f"{label}: enter a number") from None
    if not value.is_finite():
        raise ValueError(f"{label}: enter a number")
    return value


def quantity_from(post: Mapping[str, str]) -> Tracked | None:
    """Raw Quantity: a number (Not verified if chosen), Unknown, or Known zero with a reason.
    Blank with no marker is None: the formula gives it, or the save is refused (8.7a)."""
    text, marker = post.get("quantity", "").strip(), post.get("quantity_m", "")
    reason = post.get("quantity_reason", "").strip()
    if marker not in QUANTITY_MARKERS:
        raise ValueError("Raw Quantity: choose a marker from the list")
    if marker == Marker.UNKNOWN.value:
        if text:
            raise ValueError("Raw Quantity: Unknown carries no number")
        return Tracked.unknown(reason or "quantity cannot be found")
    if marker == Marker.KNOWN_ZERO.value:
        if not reason:
            raise ValueError("Raw Quantity: Known zero needs a reason")
        return Tracked.known_zero(reason)
    if not text:
        return None
    return Tracked(_number(text, "Raw Quantity"), Marker(marker), source_ref=PAGE)


def _per(text: str) -> Tracked:
    if not text.strip():
        return Tracked.unknown("units per purchase unit not entered")
    return Tracked(_number(text.strip(), "Units per Purchase Unit"), Marker.NONE, source_ref=PAGE)


def _form(line: DetailLine | None) -> dict[str, str]:
    """The form's values for a saved line (or blanks for a new one)."""
    if line is None:
        return {}
    raw: Tracked = getattr(line, "raw_quantity")  # noqa: B009
    per: Tracked = getattr(line, "units_per_purchase")  # noqa: B009
    waste: Tracked = getattr(line, "waste")  # noqa: B009
    entry = entry_of(line)
    values = {c: str(getattr(line, c)) for c in TEXT_COLUMNS}
    values |= {
        "method": line.method, "unit": line.unit, "confidence": line.confidence,
        "quantity": "" if raw.value is None or line.formula else str(raw.value),
        "quantity_m": raw.marker.value, "quantity_reason": raw.reason or "",
        "units_per_purchase": "" if per.value is None else str(per.value),
        "waste": intakepages.shown(waste), "sheet": str(line.sheet_id or ""),
        "source_document": entry.source_document if entry else "",
        "source_reason": entry.source_reason if entry else "",
    }  # fmt: skip
    return values


def _context(
    bid: Bid, line: DetailLine | None, values: Mapping[str, str], **extra: object
) -> dict[str, object]:
    choices, chosen = package_choices(bid)
    context: dict[str, object] = {
        "bid": bid,
        "line": line,
        "v": values,
        "packages": choices,
        "choose": CHOOSE,
        "package": values.get("package", chosen),
        "sheets": aids.register_sheets(bid.bid_id),
        "methods": METHODS,
        "units": UNITS,
        "confidences": CONFIDENCE,
        "markers": QUANTITY_MARKERS,
        "free_fields": [(n, label, values.get(n, "")) for n, label in LABELS.items()],
        "entry": None,
    }
    if line is not None:
        context |= {
            "entry": entry_of(line),
            "quantity_with_waste": detail.quantity_with_waste(line),
            "purchase_quantity": detail.purchase_quantity(line),
        }
    return context | extra


def _save(bid: Bid, user: User, post: Mapping[str, str], line: DetailLine | None) -> DetailLine:
    sheet_id = post.get("sheet", "")
    sheet = None
    if sheet_id:
        sheet = aids.register_sheets(bid.bid_id).filter(pk=int(sheet_id)).first() if (
            sheet_id.isdigit()) else None  # fmt: skip
        if sheet is None:
            raise ValueError("choose a sheet from the bid's Sheet Register")
    waste_text = post.get("waste", "").strip()
    waste = intakepages.percent(waste_text, label="Waste %") if waste_text else None
    texts = {c: post.get(c, "").strip() for c in FREE_TEXTS}
    if line is None:
        texts["parent_item_id"] = post.get("parent_item_id", "").strip()
        if not texts["parent_item_id"]:
            del texts["parent_item_id"]
    if sheet is None:
        texts["revision"] = post.get("revision", "").strip()
    return save_manual(
        bid, by=user,
        package=post.get("package", "").strip(), description=post.get("description", ""),
        method=post.get("method", ""), unit=post.get("unit", ""),
        confidence=post.get("confidence", ""), quantity=quantity_from(post),
        formula=post.get("formula", ""), sheet=sheet,
        source_document=post.get("source_document", ""),
        source_reason=post.get("source_reason", ""), waste=waste,
        units_per_purchase=_per(post.get("units_per_purchase", "")), texts=texts, line=line,
    )  # fmt: skip


@require_http_methods(["GET", "POST"])
def line_form(request: HttpRequest, bid_id: uuid.UUID, item_id: str = "") -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    line = None
    if item_id:
        line = DetailLine.objects.filter(bid=bid, item_id=item_id).first()
        if line is None:
            raise Http404
    if request.method == "GET":
        saved = request.GET.get("saved") == "1"
        return render(request, "takeoff/manual_line.html",
                      _context(bid, line, _form(line), saved=saved))  # fmt: skip
    try:
        saved_line = _save(bid, user, request.POST, line)
    except ValueError as e:
        context = _context(bid, line, request.POST.dict(), error=str(e))
        return render(request, "takeoff/manual_line.html", context, status=400)
    url = reverse("takeoff_line", args=[bid.bid_id, saved_line.item_id])
    return redirect(f"{url}?saved=1")
