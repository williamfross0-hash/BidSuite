"""Manual takeoff line form (design 8.7a "Line form", 8.2, 11.2a; B39b).

    /bids/<bid_id>/takeoff/lines/new/          GET, POST  a new manual line
    /bids/<bid_id>/takeoff/lines/<item_id>/    GET, POST  a manual line saved again

One line at a time with every 8.2 field. The package list starts blank ("- Choose a
package -") unless the bid has one package (8.1 step 6, pages.package_choices). The sheet
list is the bid's Sheet Register; with no sheet the line cites another bid document and a
short reason. The quantity is typed, or worked out from the Formula or Dimensions text; a
quantity that cannot be found is Unknown with a linked RFI. A refusal re-renders the form
with the reason (status 400) and the typed values. Only the bid team opens the page.

B109b: the same page changes a line that was not entered by hand (measured, uploaded or an
accepted proposal): its description and 8.2 columns, Confidence, Waste % and Units per
Purchase Unit (lineedit.edit_columns); the quantity, method, unit and source stay disabled.
action=copy makes typical copies (8.3a, aids.copy_typical; one location per line) and
action=supersede marks the line superseded with a reason (lineedit.mark_superseded). A
superseded line shows why and takes no more changes.
"""

import uuid
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.core.fixes import TAKEOFF_ENTER, say
from app.core.models import User
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import (
    aids,
    assemblies,
    assemblypages,
    columnvalues,
    detail,
    intakepages,
    lineedit,
    specs,
)
from app.takeoff.manual import SOURCE as MANUAL
from app.takeoff.manual import entry_of, save_manual
from app.takeoff.models import CONFIDENCE, METHODS, TEXT_COLUMNS, UNITS, DetailLine, SupersededLine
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

# Errors that say the fix (11.2a; B83d2b1): the words of a refusal that name a field, that
# field, the label the fix starts with and what to enter. The first match wins.
# TODO(design): a refusal is one message (manual.save_manual raises the first it finds), so
# the form marks one field at a time; a message no rule matches stays in the summary only.
LINE_FIXES = (
    ("needs a linked RFI", "linked_rfi_id", "Linked RFI ID", TAKEOFF_ENTER["Linked RFI ID"]),
    ("is not an RFI of this bid", "linked_rfi_id", "Linked RFI ID",
     TAKEOFF_ENTER["Linked RFI ID"]),
    ("Known zero needs a reason", "quantity_reason", "Raw Quantity",
     "Enter in Marker reason why the quantity is known to be zero"),
    ("choose a marker", "quantity_m", "Raw Quantity", "Choose a marker from the list"),
    ("formula refused", "formula", "Formula or Dimensions", TAKEOFF_ENTER["Formula or Dimensions"]),
    ("open the takeoff intake", "formula", "Formula or Dimensions",
     "Open the takeoff intake first, or type the Raw Quantity"),
    ("does not match the formula", "quantity", "Raw Quantity",
     "Leave Raw Quantity blank to use the formula's quantity, or correct the formula"),
    ("Raw Quantity", "quantity", "Raw Quantity", TAKEOFF_ENTER["Raw Quantity"]),
    ("enter the quantity or a formula", "quantity", "Raw Quantity", TAKEOFF_ENTER["Raw Quantity"]),
    ("never 0", "quantity", "Raw Quantity", TAKEOFF_ENTER["Raw Quantity"]),
    ("Waste %", "waste", "Waste %",
     "Enter a percentage such as 5 for 5 %, or leave it blank for the waste-factor table"),
    ("Units per Purchase Unit", "units_per_purchase", "Units per Purchase Unit",
     "Enter a number above 0, or leave it blank for Unknown"),
    ("cite a registered drawing sheet", "source_document", "Source",
     "Choose a sheet, or enter another document of the bid and a short reason"),
    ("Scaled", "sheet", "Sheet",
     "Choose a sheet whose scale check passed, or choose another Method"),
    ("sheet", "sheet", "Sheet", "Choose a sheet from the bid's Sheet Register"),
    ("method must be", "method", "Method", "Choose a method from the list"),
    ("unit must be", "unit", "Unit", "Choose a unit from the list"),
    ("confidence must be", "confidence", "Confidence", "Choose a confidence from the list"),
    ("package", "package", "Package", "Choose a package from the list"),
    ("description is required", "description", "Description",
     "Enter a short description of the line"),
)  # fmt: skip


def line_fix(message: str) -> dict[str, str]:
    """The field a refusal names and its fix ({} when no rule names a field)."""
    for words, name, label, enter in LINE_FIXES:
        if words in message:
            return {"field": name, "text": say(label, message, enter), "id": f"{name}-error"}
    return {}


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
        "spec_options": specs.options(bid),  # B91a: Material/Spec Ref pick list (8.3d)
        "entry": None,
    }
    if line is not None:
        entry = entry_of(line)
        context |= {
            "entry": entry,
            "made_elsewhere": entry is None or entry.way != MANUAL,  # B109b (lineedit)
            "superseded": SupersededLine.objects.filter(line=line).first(),
            "quantity_with_waste": detail.quantity_with_waste(line),
            "purchase_quantity": detail.purchase_quantity(line),
            "assembly_templates": assemblypages.expand_choices(line),  # B99 (8.6)
            "reminders": assemblies.reminders(line),  # B109d (8.3a)
            "custom": columnvalues.rows_for(bid, [line])[line.pk],  # T13b (8.9.4)
        }
    return context | extra


def _save(bid: Bid, user: User, post: Mapping[str, str], line: DetailLine | None) -> DetailLine:
    if line is not None:
        lineedit.refuse_superseded(line)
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
    entry = entry_of(line) if line is not None else None
    if line is not None and (entry is None or entry.way != MANUAL):  # B109b: any line
        return lineedit.edit_columns(
            line, by=user, description=post.get("description", ""), texts=texts,
            confidence=post.get("confidence", ""), waste=waste,
            units_per_purchase=_per(post.get("units_per_purchase", "")),
        )  # fmt: skip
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
        expanded = {k: request.GET.get(k, "") for k in ("expanded", "expand_error", "note")}
        return render(request, "takeoff/manual_line.html",
                      _context(bid, line, _form(line), saved=saved, **expanded))  # fmt: skip
    action = request.POST.get("action", "")
    if line is not None and action in ("copy", "supersede"):
        return _line_action(request, user, line, action)
    try:
        saved_line = _save(bid, user, request.POST, line)
    except ValueError as e:
        context = _context(bid, line, request.POST.dict(), error=str(e), fix=line_fix(str(e)))
        return render(request, "takeoff/manual_line.html", context, status=400)
    url = reverse("takeoff_line", args=[bid.bid_id, saved_line.item_id])
    return redirect(f"{url}?saved=1")


def _line_action(request: HttpRequest, user: User, line: DetailLine, action: str) -> HttpResponse:
    """B109b: typical copies (8.3a, aids.copy_typical) and Mark superseded (lineedit)."""
    try:
        lineedit.refuse_superseded(line)
        if action == "copy":
            wanted = request.POST.get("locations", "").splitlines()
            copies = aids.copy_typical(line, [w for w in wanted if w.strip()], by=user)
            note = "Typical copies: " + ", ".join(c.item_id for c in copies) + "."
        else:
            lineedit.mark_superseded(line, reason=request.POST.get("reason", ""), by=user)
            note = f"{line.item_id} marked superseded."
    except ValueError as e:
        context = _context(line.bid, line, _form(line), error=str(e))
        return render(request, "takeoff/manual_line.html", context, status=400)
    url = reverse("takeoff_line", args=[line.bid.bid_id, line.item_id])
    return redirect(f"{url}?{urlencode({'note': note})}")
