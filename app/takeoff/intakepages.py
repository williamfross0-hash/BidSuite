"""Takeoff intake pages (design 8.1 step 1, 8.3b, 4D.3, 11.2a; B67b).

- defaults_page: Administrator -> Company settings -> Takeoff intake defaults. One optional
  company answer per intake question and the company scale-check tolerance as a percentage,
  saved as a new version with a reason through app.core.intakedefaults (B67a). The view lives
  in app.takeoff so app.core never imports the takeoff question list.
- intake_page: the bid intake page. The nine questions with Use defaults for the rest and
  Complete intake (the one main action), the units, scope included and excluded, the
  scale-check tolerance as a percentage, the cost-code system in effect (B15e), the quote
  packages with their Item ID prefix, scope description, inclusions and exclusions, and the
  waste-factor table with Fill blank waste. Only the bid team opens it (4A, _open_bid).
  Every form posts an "action"; a refusal is shown beside that form (11.2a).

Tolerance and waste are stored as fractions (B34, B36) and shown and entered as percentages.

TODO(design): 8.1 step 1 "Answers already in the bid record are carried over" names no field.
Built as the design owner chose on 2026-12-09: Bidding role <- bid.role and Project basics
<- bid name, location, owner/agency and due date are pre-filled as suggestions marked "from
the bid record"; nothing is written until a person presses Save. Other questions start blank.
TODO(design): 8.1 step 1 puts the cost-code system on the intake page, 4D.3 makes it a company
setting "Required before takeoff intake". Built: the page shows the company system in effect
(read only, link for Administrators); Complete intake records its version (B67a).
"""

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import costcodes, intakedefaults
from app.core.companypages import administrator_required
from app.core.companysettings import SettingRefused
from app.core.models import User
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import intake, waste
from app.takeoff.models import (
    LENGTH_DISPLAYS,
    UNIT_SYSTEMS,
    UNITS,
    TakeoffAssumption,
    TakeoffIntake,
)

ENTERED = "entered on the takeoff intake page"
FROM_BID = "from the bid record"


class Refused(ValueError):
    """A page entry that cannot be read; the message says what to enter."""


def percent(text: str, *, label: str, allow_blank: bool = False) -> Tracked:
    """A percentage typed on a page -> a Tracked fraction (2 -> 0.02); blank -> Unknown."""
    text = text.strip().rstrip("%").strip()
    if not text:
        if allow_blank:
            return Tracked.unknown(f"{label} not entered")
        raise Refused(f"{label} must be a number of 0 % or more")
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise Refused(f"{label} must be a number, for example 2 for 2 %") from None
    if not value.is_finite() or value < 0:
        raise Refused(f"{label} must be a number of 0 % or more")
    if value == 0:
        return Tracked.known_zero(f"0 % {ENTERED}")
    return Tracked(value.scaleb(-2), Marker.NONE, source_ref=ENTERED)


def shown(value: Tracked) -> str:
    """A Tracked fraction as a percentage for the page ("" when it has no value)."""
    if value.value is None:
        return ""
    return format(value.value.scaleb(2).normalize(), "f")


# --- Company settings -> Takeoff intake defaults (8.3b) ---


def _defaults_context() -> dict[str, Any]:
    row = intakedefaults.current()
    saved = intakedefaults.answers()
    tolerance = intakedefaults.scale_tolerance()
    return {
        "questions": [(k, label, saved.get(k, "")) for k, label in intake.QUESTIONS],
        "tolerance": shown(tolerance),
        "tolerance_unknown": tolerance.value is None,
        "version": row,
    }


@require_http_methods(["GET", "POST"])
@administrator_required
def defaults_page(request: HttpRequest) -> HttpResponse:
    if request.method == "GET":
        return render(request, "takeoff/intake_defaults.html", _defaults_context())
    p = request.POST
    try:
        tolerance = percent(p.get("tolerance", ""), label="Tolerance", allow_blank=True)
        answers = {k: p.get(f"q_{k}", "") for k in intake.KEYS}
        intakedefaults.set_defaults(
            request.user, answers, tolerance, p.get("reason", ""), known_keys=intake.KEYS
        )
    except (Refused, SettingRefused) as e:
        status = e.status if isinstance(e, SettingRefused) else 400
        context = _defaults_context() | {"error": str(e)}
        return render(request, "takeoff/intake_defaults.html", context, status=status)
    return redirect("takeoff_intake_defaults")


# --- The bid intake page (8.1 step 1) ---


def carried_over(bid: Bid) -> dict[str, str]:
    """Suggested answers from the bid record (see the TODO in the module docstring)."""
    due = bid.due_utc.strftime("%Y-%m-%d %H:%M UTC")
    return {
        "role": bid.role,
        "basics": f"{bid.name}; {bid.location}; owner/agency {bid.owner_agency}; due {due}",
    }


def _tracked(row: object, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _intake_context(bid: Bid) -> dict[str, Any]:
    row = TakeoffIntake.objects.filter(bid=bid).first()
    context: dict[str, Any] = {"bid": bid, "intake": row, "unit_systems": UNIT_SYSTEMS}
    if row is None:
        return context
    done, defaults, suggested = intake.answers(bid), intakedefaults.answers(), carried_over(bid)
    questions = []
    for key, label in intake.QUESTIONS:
        saved = done.get(key)
        questions.append({
            "key": key,
            "label": label,
            "answer": saved.answer if saved else suggested.get(key, ""),
            "source": saved.source if saved else (FROM_BID if key in suggested else ""),
            "saved": saved is not None,
            "default": defaults.get(key, ""),
        })  # fmt: skip
    tolerance = _tracked(row, "tolerance")
    return context | {
        "questions": questions,
        "unanswered": intake.unanswered(bid),
        "with_default": [label for key, label in intake.QUESTIONS if defaults.get(key)],
        "tolerance": shown(tolerance),
        "tolerance_source": tolerance.source_ref or tolerance.reason or "",
        "cost_codes": costcodes.cost_code_system(),
        "packages": intake.packages(bid),
        "factors": [(f, shown(_tracked(f, "waste"))) for f in waste.factors(bid)],
        "units": UNITS,
        "length_displays": LENGTH_DISPLAYS,
        "assumptions": TakeoffAssumption.objects.filter(bid=bid).order_by("number"),
    }


def _do(action: str, bid: Bid, user: User, p: Any) -> str:
    """Run one posted action; returns a short note for the page."""
    if action == "open":
        intake.open_intake(bid, units=p.get("units", ""), by=user)
        return "Intake opened."
    if action == "answers":
        for key in intake.KEYS:
            text = p.get(f"q_{key}", "").strip()
            current = intake.answers(bid).get(key)
            if text and (current is None or current.answer != text):
                intake.answer(bid, key, text, by=user)
        return "Answers saved."
    if action == "defaults":
        written = intake.use_defaults_for_the_rest(bid, by=user)
        return f"{len(written)} company default(s) written to Assumptions."
    if action == "complete":
        intake.complete(bid, by=user)
        return "Intake complete."
    if action == "settings":
        intake.change_intake(
            bid,
            by=user,
            units=p.get("units") or None,
            length_display=p.get("length_display") or None,
            scope_included=p.get("scope_included", ""),
            scope_excluded=p.get("scope_excluded", ""),
            tolerance=percent(p.get("tolerance", ""), label="Tolerance", allow_blank=True),
        )
        return "Intake settings saved."
    if action == "package":
        intake.add_package(
            bid,
            prefix=p.get("prefix", ""),
            scope_description=p.get("scope_description", ""),
            cost_code=p.get("cost_code", ""),
            inclusions=p.get("inclusions", ""),
            exclusions=p.get("exclusions", ""),
            by=user,
        )
        return "Quote package added."
    if action == "waste":
        waste.set_factor(
            bid,
            package=p.get("package", ""),
            unit=p.get("unit", ""),
            waste=percent(p.get("waste", ""), label="Waste"),
            by=user,
        )
        return "Waste factor saved."
    if action == "fill":
        return f"Fill blank waste filled {len(waste.fill_blank_waste(bid, by=user))} line(s)."
    raise Refused("unknown action")


@require_http_methods(["GET", "POST"])
def intake_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    if request.method == "GET":
        context = _intake_context(bid) | {"note": request.GET.get("saved", "")}
        return render(request, "takeoff/intake.html", context)
    action = request.POST.get("action", "")
    try:
        note = _do(action, bid, user, request.POST)
    except (Refused, intake.IntakeRefused, waste.WasteRefused) as e:
        context = _intake_context(bid) | {"error": str(e), "error_for": action}
        return render(request, "takeoff/intake.html", context, status=400)
    return redirect(f"{request.path}?{urlencode({'saved': note})}")
