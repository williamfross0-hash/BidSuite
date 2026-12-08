"""Service-quote working pages (design 7.11 steps 1 and 3 to 5, 7.4b T5-S, 4D.3, 5.1, 11.2a;
block B33c2). Every page needs a full sign-in and opens only for the bid's creator and team
(B17b _open_bid); every change goes through lines.save_line, which refuses anyone off the
bid team. Refusals answer 400.

- /service-quotes/<uuid>/lines/ (service_quote_lines): every T5-S line with its Item ID, Q
  and AB and the 4D.4 G intake still Unknown; a new line. .../lines/<item_id>/
  (service_quote_line): change one line. Every TEXT_COLUMNS and TRACKED_INPUTS value.
- /service-quotes/<uuid>/catalog/ (service_quote_catalog): the service catalog; picking a
  step fills the line's Process (J) and Test (K); the labor rate offered from the 4D.3
  service process rate card, with "Use this rate" (P).
- /service-quotes/<uuid>/trials/ (service_quote_trials): record a trial, its results and the
  process it proves, link it to a line's column AD.
- /service-quotes/<uuid>/deliverables/ (service_quote_deliverables): each line's W, X and
  linked T1 rows (deliverables.deliverables).

Tracked inputs (5.1): blank = Unknown; Not verified needs a value; Not applicable and Known
zero need a reason; a plain 0 is refused (choose Known zero). An unchanged value keeps its
source and as-of date (so a card rate keeps "Company rate card").

TODO(design): 7.11 step 3 a step carries a Process or a Test (or neither, "Skids"): picking
it fills only the columns the step has and keeps the line's other column.
TODO(design): 4D.3 service process rate card rows are keyed "process | test": the rate is
read only with both J and K filled, on today's date, for the quote's business unit. A row
whose unit is not HR is not offered as T5-S P ($/hr): the offer is Unknown with that reason.
TODO(design): 1A the example catalog is loaded by catalog.seed_catalog(example_pack=True);
the install hook that calls it is outside app/servicequote (installer). Until then the
catalog page says the catalog is empty.
"""

import uuid
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from app.core.models import RateCardKind, User
from app.core.ratecards import SEPARATOR, rates_in_effect
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.servicequote import catalog, deliverables, lines
from app.servicequote.contracts import (
    TEXT_COLUMNS,
    TRACKED_INPUTS,
    LineInputs,
    LineRefused,
    QuoteRefused,
    TrialInputs,
)
from app.servicequote.models import CatalogStep, ServiceLine

PAGE_SOURCE = "T5-S lines page"
RATE_UNIT = "HR"  # T5-S P is "Labor Rate ($/hr)" (7.4b)
LABELS: Mapping[str, str] = {
    "customer": "Customer (B)",
    "rfq_po_ref": "Customer RFQ/PO Ref (C)",
    "part": "Part or Assembly (D)",
    "part_number": "Part Number (E)",
    "quantity": "Quantity (F)",
    "material": "Material (G)",
    "customer_spec": "Required Specification, customer-supplied (H)",
    "cleanliness_requirement": "Cleanliness Requirement (I)",
    "process": "Process Step (J)",
    "test_type": "Test Type (K)",
    "test_pressure": "Test Pressure (L)",
    "test_medium": "Test Medium (M)",
    "shop_field": "Shop or Field (N)",
    "labor_hours": "Labor Hours (O)",
    "labor_rate": "Labor Rate, $/hr (P)",
    "clean_room_cost": "Clean-Room or Test-Stand Cost (R)",
    "consumables_cost": "Consumables Cost (S)",
    "lab_cost": "Lab Analysis Cost (T)",
    "lab_source": "Lab Analysis Source, In-house or Outside Quote ID (U)",
    "packaging_cost": "Packaging Cost (V)",
    "documentation": "Documentation, CoC/Test Report/FAI (W)",
    "documentation_cost": "Documentation Cost (X)",
    "mobilization_cost": "Mobilization Cost, Field (Y)",
    "crew_days": "Crew Days, Field (Z)",
    "equipment_cost": "Equipment Cost (AA)",
    "lead_time": "Lead Time (AC)",
    "trial_id": "Trial ID (AD)",
    "marker": "Marker (AE)",
}
MARKERS = ("", Marker.NOT_VERIFIED.value, Marker.NOT_APPLICABLE.value, Marker.KNOWN_ZERO.value)


def show(value: Tracked) -> str:
    """A Tracked value in words: the number, with its marker when it has one."""
    if value.value is None:
        return value.marker.value
    return f"{value.value} ({value.marker.value})" if value.marker.value else str(value.value)


def _number(text: str) -> Decimal:
    value = Decimal(text.replace(",", "").removeprefix("$"))
    if not value.is_finite():
        raise InvalidOperation
    return value


def parse_tracked(post: Mapping[str, str], name: str, old: Tracked | None) -> Tracked:
    """One Tracked input from the form (5.1). Raises ValueError with the reason."""
    text = post.get(name, "").strip()
    marker = post.get(f"{name}_m", "")
    reason = post.get(f"{name}_reason", "").strip()
    if marker not in MARKERS:
        raise ValueError("choose a marker from the list")
    if marker == Marker.NOT_APPLICABLE.value:
        if text:
            raise ValueError("Not applicable carries no value")
        new = Tracked.not_applicable(reason)
    elif marker == Marker.KNOWN_ZERO.value:
        if text and _number(text) != 0:
            raise ValueError("Known zero must be 0")
        new = Tracked.known_zero(reason)
    elif not text:
        if marker:
            raise ValueError("Not verified needs a value; leave it blank for Unknown")
        return (
            old
            if old is not None and old.marker is Marker.UNKNOWN
            else Tracked.unknown("not entered")
        )
    else:
        try:
            value = _number(text)
        except InvalidOperation:
            raise ValueError("enter a number, or leave it blank for Unknown") from None
        if value == 0:
            raise ValueError("0 only for a known zero: choose Known zero and give a reason")
        new = Tracked(value, Marker(marker), source_ref=PAGE_SOURCE, reason=reason or None)
    if old is not None and (old.value, old.marker) == (new.value, new.marker):
        if new.marker not in (Marker.NOT_APPLICABLE, Marker.KNOWN_ZERO) or old.reason == reason:
            return old  # unchanged: keep its source and as-of date
    return new


def inputs_from_post(post: Mapping[str, str], line: ServiceLine | None) -> LineInputs:
    texts = {n: post.get(n, "").strip() for n in TEXT_COLUMNS}
    values: dict[str, Tracked] = {}
    errors: dict[str, str] = {}
    for name in TRACKED_INPUTS:
        try:
            values[name] = parse_tracked(post, name, lines.tracked(line, name) if line else None)
        except ValueError as exc:
            errors[name] = str(exc)
    if errors:
        raise LineRefused(errors)
    return LineInputs(texts, values)


def resave(
    bid: Bid,
    line: ServiceLine,
    by: User,
    texts: Mapping[str, str] | None = None,
    values: Mapping[str, Tracked] | None = None,
) -> str:
    """Change some columns of a line, keeping every other value (save_line replaces all)."""
    old_texts = {n: getattr(line, n) for n in TEXT_COLUMNS}
    old_values = {n: lines.tracked(line, n) for n in TRACKED_INPUTS}
    inputs = LineInputs(old_texts | dict(texts or {}), old_values | dict(values or {}))
    return lines.save_line(bid, line.item_id, inputs, by=by)


def card_rate(bid: Bid, process: str, test: str) -> tuple[Tracked, str]:
    """The labor rate the 4D.3 service process rate card offers for a process and test."""
    if not process or not test:
        why = "Process (J) and Test Type (K) are both needed: card rows are keyed process | test"
        return Tracked.unknown(why), why
    key = f"{process}{SEPARATOR}{test}"
    rows = rates_in_effect(
        bid.business_unit_id, timezone.localdate(), RateCardKind.SERVICE_PROCESS.value
    )
    row = next((r for r in rows if r.key == key), None)
    if row is None:
        why = f"the service process rate card has no row for {key}"
        return Tracked.unknown(why), why
    if row.unit != RATE_UNIT:
        why = f"the card row for {key} is per {row.unit}, not per hour (T5-S P is $/hr)"
        return Tracked.unknown(why), why
    return row.base_rate, f"{row.source}: {row.card_name}, as of {row.as_of}"


def _errors(exc: Exception) -> list[str]:
    if isinstance(exc, LineRefused):
        return [f"{LABELS.get(k, 'Line')}: {v}" if k else v for k, v in exc.errors.items()]
    return [str(exc)]


def _line(bid: Bid, item_id: str) -> ServiceLine:
    line = ServiceLine.objects.filter(bid=bid, item_id=item_id).first()
    if line is None:
        raise QuoteRefused(f"{item_id} is not a T5-S line of this quote")
    return line


def _open(request: HttpRequest, bid_id: uuid.UUID) -> tuple[User, Bid] | HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    try:
        lines.quote_of(opened[1])
    except QuoteRefused:
        raise Http404 from None
    return opened


def _form_fields(line: ServiceLine | None, post: QueryDict | None, bid: Bid) -> dict[str, Any]:
    choices = dict(lines.LISTS) | {"trial_id": tuple(t.trial_id for t in catalog.trials(bid))}
    texts = []
    for n in TEXT_COLUMNS:
        value = post.get(n, "") if post is not None else (getattr(line, n) if line else "")
        texts.append({"name": n, "label": LABELS[n], "value": value, "choices": choices.get(n)})
    values = []
    for n in TRACKED_INPUTS:
        old = lines.tracked(line, n) if line else None
        if post is not None:
            value, marker, reason = (post.get(k, "") for k in (n, f"{n}_m", f"{n}_reason"))
        elif old is not None and old.marker is not Marker.UNKNOWN:
            value = "" if old.value is None or old.marker is Marker.KNOWN_ZERO else old.value
            marker, reason = old.marker.value, old.reason or ""
        else:
            value, marker, reason = "", "", ""
        values.append(
            {
                "name": n,
                "label": LABELS[n],
                "value": value,
                "marker": marker,
                "reason": reason,
                "source": old.source_ref if old else "",
            }
        )
    return {"texts": texts, "values": values, "markers": MARKERS}


@require_http_methods(["GET", "POST"])
def lines_page(request: HttpRequest, bid_id: uuid.UUID, item_id: str = "") -> HttpResponse:
    opened = _open(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    line = ServiceLine.objects.filter(bid=bid, item_id=item_id).first() if item_id else None
    if item_id and line is None:
        raise Http404
    errors: list[str] = []
    if request.method == "POST":
        try:
            saved = lines.save_line(
                bid, item_id or None, inputs_from_post(request.POST, line), by=user
            )
            return redirect(reverse("service_quote_lines", args=[bid_id]) + f"#{saved}")
        except LineRefused as exc:
            errors = _errors(exc)
    rows = [
        {
            "line": row,
            "q": show(lines.tracked(row, "labor_cost")),
            "ab": show(lines.tracked(row, "line_total")),
            "intake": lines.unknown_intake(row),
        }
        for row in lines.lines(bid)
    ]
    context = {"bid": bid, "rows": rows, "line": line, "errors": errors}
    context |= _form_fields(line, request.POST if errors else None, bid)
    return render(request, "servicequote/lines.html", context, status=400 if errors else 200)


def _post_catalog(request: HttpRequest, bid: Bid, user: User) -> str:
    post = request.POST
    line = _line(bid, str(post.get("item_id", "")))
    if post.get("action") == "pick":
        step = CatalogStep.objects.filter(name=str(post.get("step", ""))).first()
        if step is None:
            raise QuoteRefused("choose a step from the service catalog")
        process, test = catalog.step_lists(step)
        texts = {k: v for k, v in (("process", process), ("test_type", test)) if v}
        return resave(bid, line, user, texts=texts)
    if post.get("action") == "use_rate":
        rate, why = card_rate(bid, line.process, line.test_type)
        if rate.value is None:
            raise QuoteRefused(f"no card rate to use: {why}")
        return resave(bid, line, user, values={"labor_rate": rate})
    raise QuoteRefused("unknown action")


@require_http_methods(["GET", "POST"])
def catalog_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    if request.method == "POST":
        try:
            saved = _post_catalog(request, bid, user)
            return redirect(reverse("service_quote_catalog", args=[bid_id]) + f"?line={saved}")
        except (LineRefused, QuoteRefused) as exc:
            errors = _errors(exc)
    chosen = ServiceLine.objects.filter(bid=bid, item_id=request.GET.get("line", "")).first()
    offer = None
    if chosen is not None:
        rate, why = card_rate(bid, chosen.process, chosen.test_type)
        offer = {
            "rate": show(rate),
            "known": rate.value is not None,
            "why": why,
            "current": show(lines.tracked(chosen, "labor_rate")),
        }
    context = {
        "bid": bid,
        "steps": catalog.catalog(),
        "lines": lines.lines(bid),
        "chosen": chosen,
        "offer": offer,
        "errors": errors,
    }
    return render(request, "servicequote/catalog.html", context, status=400 if errors else 200)


def _post_trial(request: HttpRequest, bid: Bid, user: User) -> str:
    post = {k: str(v).strip() for k, v in request.POST.items()}
    action = post.get("action", "")
    if action == "record":
        trial = TrialInputs(
            post.get("parts", ""), post.get("results", ""), post.get("process_proven", "")
        )
        return f"{catalog.record_trial(bid, trial, by=user)} recorded."
    if action == "results":
        row = catalog.update_trial(
            bid,
            post.get("trial_id", ""),
            results=post.get("results", ""),
            process_proven=post.get("process_proven", ""),
            by=user,
        )
        return f"{row.trial_id} results recorded."
    if action == "link":
        line = _line(bid, post.get("item_id", ""))
        resave(bid, line, user, texts={"trial_id": post.get("trial_id", "")})
        return f"{line.item_id} linked to {post.get('trial_id') or 'no trial'}."
    raise QuoteRefused("unknown action")


@require_http_methods(["GET", "POST"])
def trials_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    done = ""
    if request.method == "POST":
        try:
            done = _post_trial(request, bid, user)
        except (LineRefused, QuoteRefused) as exc:
            errors = _errors(exc)
    all_lines = lines.lines(bid)
    trials = [
        {"trial": t, "lines": [ln.item_id for ln in all_lines if ln.trial_id == t.trial_id]}
        for t in catalog.trials(bid)
    ]
    context = {"bid": bid, "trials": trials, "lines": all_lines, "errors": errors, "done": done}
    return render(request, "servicequote/trials.html", context, status=400 if errors else 200)


@require_GET
def deliverables_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    bid = opened[1]
    rows = [{"row": d, "cost": show(d.documentation_cost)} for d in deliverables.deliverables(bid)]
    return render(request, "servicequote/deliverables.html", {"bid": bid, "rows": rows})
