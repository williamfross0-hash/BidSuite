"""Entry pages for the regulation baseline, regulatory checks and release inputs (block B58c;
design 4D.4 D, 4D.4 E, 4D.5 G-6 and G-7, 11.2a).

Each page has one main action and saves only through its B58a service (regulatory.py) or
B58b service (releaseterms.py), which keep the rules (bid team, latest version, baseline,
official hosts, time zone, choices). A refusal is listed on the page (id="errors") with
status 400; an action that cannot be taken yet is disabled with the reason (11.2a). Only the
bid team opens these pages (pages._open_bid, 403 otherwise).

- /bids/<uuid>/regulation-baseline/ (bid_regulation_baseline): the current baseline and the
  version's earlier rows; "Record the regulation baseline" (4D.4 D, AT-C12).
- /bids/<uuid>/regulatory-checks/ (bid_regulatory_checks): every check of the latest version
  with its state in words; "Add a check".
- /bids/<uuid>/regulatory-checks/<check_id>/ (bid_regulatory_check): "Record the check"
  (disabled while the version has no baseline: the check would stay Not verified).
- /bids/<uuid>/release-inputs/ (bid_release_inputs): "Save the release inputs" (4D.4 E),
  with each G-7 part's missing reasons beside its fields.

TODO(design): 4D.4 E gives no input syntax: a number, "Unknown" or "Known zero: <reason>"
with a source each (as B57d's rate page); a blank number keeps the stored value; penal % is
typed as a percent and stored as a fraction; the deadline is a date, a time and a zone name.
TODO(design): 11.2a "Only what applies": reps/certs (Federal and Defense) and CMMC (Federal,
Defense or DFARS bids) are placed in "Not applicable to this bid (n)" with their reason on
other bids; they can still be recorded there (a named CMMC level makes check 9 apply).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import cmmc
from app.core.models import User
from app.estimating import bidguarantee, fascsa, home, regulatory, release, releaseterms
from app.estimating.grids import GridInputError
from app.estimating.models import (
    BASELINE_BASES,
    FASCSA_RESULTS,
    MATERIAL,
    YES_NO_UNKNOWN,
    Bid,
    ComplianceReq,
    RegulationBaseline,
    RegulatoryCheck,
    ReleaseTerms,
)
from app.estimating.pages import _open_bid
from app.estimating.typedsnapshots import say
from app.rules.tracked import Marker, Tracked

KNOWN_ZERO = "known zero:"
ENTERED_UNKNOWN = "entered as Unknown on the release inputs page"
TRACKED_INPUTS = (  # (field, label, percent, whole number)
    ("penal_sum", "Penal sum (amount)", False, False),
    ("penal_pct", "Penal sum (% of the bid)", True, False),
    ("bid_validity_days", "Bid validity (days)", False, True),
    ("guarantee_pct", "Bid guarantee the rule asks for (% of the bid)", True, False),  # B123
    ("guarantee_cap", "Bid guarantee cap", False, False),
    ("guarantee_sum", "Bid guarantee fixed sum", False, False),
)
TEXT_INPUTS = (
    "security_required",
    "bid_security_type",
    "surety",
    "delivery_method",
    "delivery_address",
    "reps_certs_current",
    "cmmc_required",
    "flowdowns_confirmed",
    "guarantee_rule",  # B123 (BS-039)
    "guarantee_req_id",
)
DATE_INPUTS = ("reps_certs_checked_date", "sprs_assessment_date")


def _listed(errors: dict[str, str]) -> list[str]:
    """GridInputError keys → plain lines for the id="errors" list."""
    return [f"{key.replace('_', ' ')}: {why}" if key else why for key, why in errors.items()]


def _date(text: str, what: str) -> date | None:
    text = text.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{what}: enter a date as YYYY-MM-DD") from None


def _tracked(text: str, source: str, what: str, percent: bool, whole: bool) -> Tracked | None:
    """Blank = keep; "Unknown"; "Known zero: <reason>"; or a number above 0 (5.1)."""
    text, source_ref = text.strip().removesuffix("%").strip(), source.strip() or None
    if not text:
        return None
    if text.lower() == "unknown":
        return Tracked.unknown(ENTERED_UNKNOWN)
    if text.lower().startswith(KNOWN_ZERO):
        reason = text[len(KNOWN_ZERO) :].strip()
        if not reason:
            raise ValueError(f"{what}: a reason is required after the colon (5.1)")
        return Tracked(Decimal(0), Marker.KNOWN_ZERO, source_ref=source_ref, reason=reason)
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation:
        raise ValueError(f'{what}: enter a number, "Unknown" or "Known zero: <reason>"') from None
    if not value.is_finite() or value <= 0:
        raise ValueError(f'{what}: enter a number above 0, or "Known zero: <reason>"')
    if whole and value != value.to_integral_value():
        raise ValueError(f"{what}: enter a whole number of days")
    if percent:
        if value > 100:
            raise ValueError(f"{what}: enter a percent from 0 to 100, for example 10")
        value = value / 100
    return Tracked(value, Marker.NONE, source_ref=source_ref)


def _deadline(data: dict[str, str]) -> tuple[datetime | None, str]:
    """Date + time + zone name → an aware deadline (4D.4 E: time zone mandatory)."""
    names = ("deadline_date", "deadline_time", "deadline_tz")
    day, at, tz = (data.get(k, "").strip() for k in names)
    when = _date(day, "Deadline date")
    if when is None:
        return None, tz
    try:
        clock = time.fromisoformat(at)
    except ValueError:
        raise ValueError("Deadline time: enter a time as HH:MM, for example 14:00") from None
    try:
        zone = ZoneInfo(tz)
    except ZoneInfoNotFoundError, ValueError:
        raise ValueError(
            "Deadline time zone: enter a zone name, for example America/New_York (4D.4 E: "
            "time zone mandatory)"
        ) from None
    return datetime.combine(when, clock, tzinfo=zone), tz


# --- regulation baseline ------------------------------------------------------------------


NO_FORMS = (  # BS-018: nothing recorded is not "Complete"
    "No form is listed on the package index yet: list the forms the solicitation requires, or "
    "record N/A on release check 10 when it requires none"
)


@require_http_methods(["GET", "POST"])
def baseline_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """Record the latest version's regulation baseline (4D.4 D)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    if request.method == "POST":
        data = request.POST
        try:
            regulatory.record_baseline(
                bid,
                basis=data.get("basis", ""),
                source_ref=data.get("source_ref", ""),
                deviation=data.get("deviation", ""),
                deviation_date=_date(data.get("deviation_date", ""), "Deviation date"),
                clause_dates=data.get("clause_dates", ""),
                by=user,
            )
        except ValueError as refused:
            errors.append(str(refused))
        except GridInputError as refused:
            errors.extend(_listed(refused.errors))
        else:
            return redirect("bid_regulation_baseline", bid_id=bid_id)
    version = regulatory.latest_version(bid)
    rows = RegulationBaseline.objects.filter(bid=bid, version=version).order_by("-created_at")
    context = {
        "bid": bid,
        "current": regulatory.current_baseline(bid),
        "rows": rows.select_related("created_by"),
        "bases": BASELINE_BASES,
        "errors": errors,
        "entered": request.POST,
    }
    return render(request, "estimating/reg_baseline.html", context, status=400 if errors else 200)


# --- regulatory checks ----------------------------------------------------------------------


def _state_words(check: RegulatoryCheck, current: regulatory.Current) -> tuple[str, str]:
    marker, why = regulatory.state(check, current)
    return ("Verified", "") if marker is Marker.NONE else ("Not verified", why)


def _fascsa(bid: Bid, user: User, data: dict[str, str]) -> None:
    """BS-051: the two parts of release check 21 that no page called before (9.4): the three
    FASCSA checks, and the bid's own SAM.gov search. The rules stay in fascsa."""
    if data["action"] == "fascsa-checks":
        fascsa.seed_checks(bid, by=user)
        return
    searched = _date(data.get("searched_on", ""), "Date searched")
    if searched is None:
        raise GridInputError({"searched_on": "enter the date of the SAM.gov search"})
    fascsa.record_search(
        bid,
        by=user,
        searched_on=searched,
        result=data.get("result", ""),
        order_ref=data.get("order_ref", ""),
        evidence_file_id=data.get("evidence", "") or None,
        note=data.get("note", ""),
    )


def _fascsa_shown(bid: Bid) -> dict[str, object]:
    if bid.bid_type not in release.FEDERAL_TYPES:
        return {}
    result = fascsa.check21(bid)
    have = RegulatoryCheck.objects.filter(
        bid=bid, version=regulatory.latest_version(bid), citation__in=fascsa.CLAUSES
    )
    return {
        "missing": len(set(have.values_list("citation", flat=True))) < len(fascsa.CLAUSES),
        "reasons": result.reasons,
        "search": fascsa.latest_search(bid),
        "results": FASCSA_RESULTS,
        "files": home.current_files(bid),
    }


@require_http_methods(["GET", "POST"])
def checks_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The latest version's regulatory checks; main action "Add a check" (4D.4 D)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    if request.method == "POST":
        data = request.POST
        try:
            if data.get("action", "").startswith("fascsa-"):
                _fascsa(bid, user, data.dict())
                return redirect("bid_regulatory_checks", bid_id=bid_id)
            check = regulatory.add_check(
                bid,
                data.get("subject_type", ""),
                data.get("citation", ""),
                req_id=data.get("req_id", "").strip(),
                package_item_id=data.get("package_item_id", "").strip(),
                material=data.get("material", "Unknown"),
                by=user,
            )
        except GridInputError as refused:
            errors.extend(_listed(refused.errors))
        else:
            return redirect("bid_regulatory_check", bid_id=bid_id, check_id=check.pk)
    current = regulatory.current_ids(bid)
    checks = RegulatoryCheck.objects.filter(bid=bid, version=regulatory.latest_version(bid))
    lines = [
        (c, *_state_words(c, current))
        for c in checks.select_related("baseline").order_by("subject_type", "citation")
    ]
    context = {
        "bid": bid,
        "lines": lines,
        "baseline": regulatory.current_baseline(bid),
        "reasons": regulatory.problems(bid),
        "subject_types": regulatory.SUBJECT_TYPES,
        "materials": [m for m in MATERIAL if m],
        "errors": errors,
        "entered": request.POST,
        "fascsa": _fascsa_shown(bid),
    }
    return render(request, "estimating/reg_checks.html", context, status=400 if errors else 200)


@require_http_methods(["GET", "POST"])
def verify_page(request: HttpRequest, bid_id: uuid.UUID, check_id: uuid.UUID) -> HttpResponse:
    """Record one check against the version's current baseline (4D.4 D, AT-C6)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    check = RegulatoryCheck.objects.filter(bid=bid, pk=check_id).select_related("baseline").first()
    if check is None:
        raise Http404
    errors: list[str] = []
    if request.method == "POST":
        data = request.POST
        try:
            regulatory.verify(
                check,
                official_source=data.get("official_source", ""),
                section=data.get("section", ""),
                url=data.get("url", ""),
                applies=data.get("applies", ""),
                rationale=data.get("rationale", ""),
                verified_value=data.get("verified_value", ""),
                alternate_reason=data.get("alternate_reason", ""),
                checked_date=_date(data.get("checked_date", ""), "Checked date"),
                by=user,
            )
        except ValueError as refused:
            errors.append(str(refused))
        except GridInputError as refused:
            errors.extend(_listed(refused.errors))
        else:
            return redirect("bid_regulatory_check", bid_id=bid_id, check_id=check_id)
    baseline = regulatory.current_baseline(bid, check.version)
    words, why = _state_words(check, regulatory.current_ids(bid))
    context = {
        "bid": bid,
        "check": check,
        "words": words,
        "why": why,
        "baseline": baseline,
        "why_not": "" if baseline else regulatory.NO_BASELINE,
        "errors": errors,
        "entered": request.POST if request.method == "POST" else _check_values(check),
    }
    return render(request, "estimating/reg_verify.html", context, status=400 if errors else 200)


def _check_values(check: RegulatoryCheck) -> dict[str, str]:
    names = ("official_source", "section", "url", "applies", "rationale", "verified_value")
    values = {n: str(getattr(check, n)) for n in names}
    values["alternate_reason"] = check.alternate_reason
    return values


# --- release inputs -------------------------------------------------------------------------


def _release_values(data: dict[str, str]) -> dict[str, object]:
    """The posted form → record_terms keyword arguments (ValueError for a typing error)."""
    values: dict[str, object] = {name: data.get(name, "").strip() for name in TEXT_INPUTS}
    for name in ("security_required", "reps_certs_current"):  # blank = Unknown (4D.4 E)
        values[name] = values[name] or "Unknown"
    for name, label, percent, whole in TRACKED_INPUTS:
        typed = _tracked(data.get(name, ""), data.get(f"{name}_source", ""), label, percent, whole)
        if typed is not None:
            values[name] = typed
    for name in DATE_INPUTS:
        values[name] = _date(data.get(name, ""), name.replace("_", " ").capitalize())
    values["deadline"], values["deadline_tz"] = _deadline(data)
    return values


def _shown(bid: Bid) -> dict[str, str]:
    """The stored inputs as form values (Tracked inputs are shown beside, not refilled)."""
    row = releaseterms.terms(bid)
    if row is None:
        return {"security_required": "Unknown", "reps_certs_current": "Unknown"}
    shown = {name: str(getattr(row, name)) for name in TEXT_INPUTS}
    shown |= {n: d.isoformat() for n in DATE_INPUTS if (d := getattr(row, n)) is not None}
    if row.deadline is not None and row.deadline_tz:
        local = row.deadline.astimezone(ZoneInfo(row.deadline_tz))
        shown |= {"deadline_date": local.date().isoformat(), "deadline_time": f"{local:%H:%M}"}
    shown["deadline_tz"] = row.deadline_tz
    return shown


def _stored(bid: Bid) -> dict[str, str]:
    row = releaseterms.terms(bid)
    out: dict[str, str] = {}
    for name, _label, percent, _whole in TRACKED_INPUTS:
        value: Tracked | None = None if row is None else getattr(row, name)
        text = "Unknown" if value is None else say(value, percent=percent)
        out[name] = text + (f" – source: {value.source_ref}" if value and value.source_ref else "")
    return out


def _guarantee_missing(bid: Bid, row: ReleaseTerms | None) -> list[str]:
    """Check 6's reasons about the solicitation's rule (B123); the security inputs' own
    reasons are listed in the fieldset above it."""
    if releaseterms.security_missing(row):
        return ["Complete the bid security inputs above first"]
    return bidguarantee.problems(bid, row)


@require_http_methods(["GET", "POST"])
def release_inputs_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """Record the latest version's release inputs (4D.4 E); G-7's parts shown beside them."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    if request.method == "POST":
        try:
            values = _release_values({k: str(v) for k, v in request.POST.items()})
            releaseterms.record_terms(bid, by=user, **values)
        except ValueError as refused:
            errors.append(str(refused))
        except GridInputError as refused:
            errors.extend(_listed(refused.errors))
        else:
            return redirect("bid_release_inputs", bid_id=bid_id)
    row = releaseterms.terms(bid)
    federal = bid.bid_type in releaseterms.FEDERAL_TYPES
    cmmc_applies = federal or releaseterms.dfars_bid(bid)
    not_applicable = [
        why
        for applies, why in (
            (federal, "Reps and certs (T12 check 8): Federal and Defense bids only"),
            (cmmc_applies, "CMMC and flowdowns (T12 check 9): Federal, Defense or DFARS bids"),
        )
        if not applies
    ]
    context = {
        "bid": bid,
        "missing": {
            "security": releaseterms.security_missing(row),
            "guarantee": _guarantee_missing(bid, row),
            "validity": releaseterms.validity_missing(row),
            "delivery": releaseterms.delivery_missing(row),
            "editions": release.edition_problems(bid)
            or ([] if release.editions_recorded(bid) else [NO_FORMS]),
            "reps": releaseterms.reps_certs_missing(bid, row),
            "cmmc": releaseterms.cmmc_missing(bid, row),
        },
        "stored": _stored(bid),
        "guarantee_rules": releaseterms.GUARANTEE_RULES,
        "req_ids": list(
            ComplianceReq.objects.filter(bid=bid)
            .order_by("req_id")
            .values_list("req_id", flat=True)
        ),
        "federal": federal,
        "cmmc_applies": cmmc_applies,
        "not_applicable": not_applicable,
        "yes_no": YES_NO_UNKNOWN,
        "cmmc_choices": cmmc.REQUIRED_CHOICES,
        "errors": errors,
        "entered": request.POST if request.method == "POST" else _shown(bid),
    }
    return render(request, "estimating/release_inputs.html", context, status=400 if errors else 200)
