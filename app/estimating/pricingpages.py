"""Entry pages for pricing inputs and a new bid version (block B59d1; design 4D.4 B, 7.5a,
4D.5 G-4 and G-11, 7.4 bid_version, 11.2a).

Each page has one main action and saves only through its service: pricingterms.record_term
(B59a) or versions.new_version (B59c1), which keep the rules (bid team, latest version, the
keys the payment type requires, entries, the bearer list, reasons). A refusal is listed on
the page (id="errors") with status 400; an action the person may not take is disabled with
the reason (11.2a). Only people who may open the bid open these pages (pages._open_bid).

- /bids/<uuid>/pricing-inputs/ (bid_pricing_inputs): every input pricingterms.required()
  names for the bid's payment type (Q4), the recorded value, text and source, each input's
  missing reasons beside it and the strategy's other G-4 reasons at the top; "Save the
  pricing inputs" records every filled field in one transaction (all or nothing).
- /bids/<uuid>/new-version/ (bid_new_version): the latest version; "Create a new bid
  version" (reason, detail); afterwards the rows copied per table and the steps reopened.

- B51c (7.4h, 9.3): a "Tax treatment" form on the pricing inputs page (action "tax") →
  taxtreatment.record on the latest version; Exempt with certificate needs the bid's
  certificate file. It is offered whatever the payment type (only the bid team saves it).

TODO(design): 4D.4 B gives no input syntax: a number, "Unknown", "Known zero: <reason>" or
"Not applicable: <reason>" with a source (as B58c, plus Not applicable for an input the
contract does not have, e.g. a T&M ceiling); a blank field keeps the stored value; a "%"
input is typed as a percent and stored as a fraction (pricingterms stores 0.1 for 10 %).
TODO(design): 4D.4 B per-entry inputs (rate schedule per classification, coefficients,
reimbursable categories) have no entry form: three new rows are offered per input.
TODO(design): 7.4 bid_version reason values have no plain labels: the words below.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating import pricing, pricingterms, regulatory, taxtreatment, versions
from app.estimating.capture import latest_version
from app.estimating.changepages import _files
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    TAX_TREATMENTS,
    Bid,
    BidPrime,
    BidVersion,
    PricingTerm,
    RegulatoryCheck,
    TaxTreatment,
    VersionReason,
)
from app.estimating.pages import _open_bid
from app.estimating.regpages import _listed, _tracked
from app.estimating.typedsnapshots import say
from app.rules.tracked import Tracked

NEW_ROWS = 3
NOT_APPLICABLE = "not applicable:"
REASON_WORDS = {
    VersionReason.PHASE1: "Phase 1 submission",
    VersionReason.PHASE2: "Phase 2 submission",
    VersionReason.NEGOTIATED_REVISION: "Revision after negotiation",
    VersionReason.BAFO: "Best and final offer",
    VersionReason.POST_CLOSING_CORRECTION: "Correction after closing",
    VersionReason.WITHDRAWAL: "Withdrawal",
}
TEAM_ONLY = "Only the bid team records pricing inputs and creates bid versions."


@dataclass
class Entry:
    """One recorded or new row of an input (entry "" for an input without entries)."""

    name: str  # form field suffix
    entry: str = ""
    recorded: str = ""
    text: str = ""
    source: str = ""
    new: bool = False
    text_label: str = ""  # the words for a picked value (BS-061)
    typed: dict[str, str] = field(default_factory=dict)  # what was posted, shown on a refusal


@dataclass
class Input:
    key: str
    label: str
    kind: str
    per_entry: bool
    percent: bool
    missing: list[str] = field(default_factory=list)
    rows: list[Entry] = field(default_factory=list)
    choices: list[tuple[str, str]] = field(default_factory=list)  # a list to pick from (BS-061)


def _value(text: str, source: str, what: str, percent: bool) -> Tracked | None:
    """Blank = keep; "Not applicable: <reason>"; otherwise B58c's syntax (5.1)."""
    if text.strip().lower().startswith(NOT_APPLICABLE):
        reason = text.strip()[len(NOT_APPLICABLE) :].strip()
        if not reason:
            raise ValueError(f"{what}: a reason is required after the colon (5.1)")
        return Tracked.not_applicable(reason)
    return _tracked(text, source, what, percent, False)


def _checks(bid: Bid) -> list[tuple[str, str]]:
    """The latest version's regulatory checks, in words (BS-061)."""
    found = []
    for c in RegulatoryCheck.objects.filter(bid=bid, version=latest_version(bid)).order_by(
        "subject_type", "citation"
    ):
        state = "Verified" if regulatory.state(c) == regulatory.VERIFIED else "Not verified"
        value = c.verified_value or "no value recorded"
        found.append((str(c.check_id), f"{c.subject_type} {c.citation}: {value} ({state})"))
    return found


def _inputs(bid: Bid, payment_type: str) -> list[Input]:
    """The page's rows: one Input per required key, with its recorded entries."""
    stored = pricingterms.terms(bid, payment_type)
    gaps: dict[str, list[str]] = {}
    for key, why in pricingterms.missing_inputs(bid):
        gaps.setdefault(key, []).append(why)
    out = []
    for key in pricingterms.required(payment_type):
        spec = pricingterms.SPECS.get(key)
        if spec is None:
            continue
        item = Input(key, spec.label, spec.kind, spec.per_entry, "%" in spec.label,
                     gaps.get(key, []))  # fmt: skip
        for i, row in enumerate(r for r in stored if r.field_key.split(pricingterms.SEP)[0] == key):
            entry = row.field_key.partition(pricingterms.SEP)[2]
            amount: Tracked = getattr(row, "value")  # noqa: B009 (TrackedField property)
            shown = say(amount, item.percent) if spec.kind != pricingterms.TEXT else ""
            reason = f" – {amount.reason}" if amount.reason and amount.value is None else ""
            item.rows.append(Entry(f"{key}__{i}", entry, shown + reason, row.text_value,
                                   row.source_ref))  # fmt: skip
        if spec.per_entry:
            item.rows += [Entry(f"{key}__new{n}", new=True) for n in range(NEW_ROWS)]
        elif not item.rows:
            item.rows.append(Entry(f"{key}__0"))
        if key == "joc.book_edition_check":
            item.choices = _checks(bid)
            names = dict(item.choices)
            for r in item.rows:
                r.text_label = names.get(r.text, "")
        out.append(item)
    return out


def _save(bid: Bid, user: User, payment_type: str, items: list[Input], data: dict[str, str]
          ) -> list[str]:  # fmt: skip
    """Parse every filled field first, then record them in one transaction: all or nothing."""
    stored = {r.field_key: r for r in pricingterms.terms(bid, payment_type)}
    errors: list[str] = []
    calls: list[tuple[str, str, dict[str, object]]] = []
    for item in items:
        if item.kind == pricingterms.T10:
            continue
        for row in item.rows:
            typed, text, source = (data.get(f"{p}__{row.name}", "").strip()
                                   for p in ("value", "text", "source"))  # fmt: skip
            entry = data.get(f"entry__{row.name}", "").strip() if row.new else row.entry
            if not (typed or text or source):
                continue
            what = f"{item.label}{f' – {entry}' if entry else ''}"
            old: PricingTerm | None = stored.get(
                f"{item.key}{pricingterms.SEP}{entry}" if entry else item.key
            )
            try:
                value = _value(typed, source or (old.source_ref if old else ""), what, item.percent)
            except ValueError as refused:
                errors.append(str(refused))
                continue
            if value is None and old is not None and item.kind != pricingterms.TEXT:
                value = getattr(old, "value")  # noqa: B009 (TrackedField property)
            kw: dict[str, object] = {
                "value": value,
                "text": text or (old.text_value if old else "") or None,
                "entry": entry,
                "source_ref": source or (old.source_ref if old else ""),
            }
            if item.kind == pricingterms.TEXT:
                kw["value"] = None
            calls.append((item.key, what, kw))
    if errors:
        return errors
    with transaction.atomic():
        for key, what, kw in calls:
            try:
                pricingterms.record_term(bid, payment_type, key, by=user, **kw)  # type: ignore[arg-type]
            except GridInputError as refused:
                errors += [f"{what}: {line}" for line in _listed(refused.errors)]
        if errors:
            transaction.set_rollback(True)
    return errors


def _save_tax(bid: Bid, user: User, on_team: bool, data: dict[str, str]) -> list[str]:
    """7.4h tax_treatment through taxtreatment.record (an exemption is never assumed)."""
    if not on_team:
        return [TEAM_ONLY]
    try:
        taxtreatment.record(bid, data.get("treatment", ""), by=user,
                            certificate_id=data.get("certificate_id") or None,
                            source_ref=data.get("tax_source", ""))  # fmt: skip
    except GridInputError as refused:
        return [f"Tax treatment: {line}" for line in _listed(refused.errors)]
    return []


@require_http_methods(["GET", "POST"])
def pricing_inputs_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """Record the latest version's pricing inputs for the bid's payment type (4D.4 B)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    payment_type = pricingterms.context(bid).payment_type
    blocked = ""
    if payment_type == pricingterms.COST_PROPOSAL:
        blocked = "Cost proposal bids record cost elements instead (gate G-16, 7.5b)."
    elif pricing.strategy_for(payment_type) is None:
        blocked = pricingterms.PAYMENT_UNKNOWN
    elif user.pk not in {u.pk for u in team_people(bid)}:
        blocked = TEAM_ONLY
    items = _inputs(bid, payment_type) if not blocked or blocked == TEAM_ONLY else []
    errors: list[str] = []
    on_team = user.pk in {u.pk for u in team_people(bid)}
    if request.method == "POST" and request.POST.get("action") == "tax":
        errors = _save_tax(bid, user, on_team, {k: str(v) for k, v in request.POST.items()})
        if not errors:
            return redirect("bid_pricing_inputs", bid_id=bid_id)
    elif request.method == "POST":
        if blocked:
            errors.append(blocked)
        else:
            errors = _save(bid, user, payment_type, items,
                           {k: str(v) for k, v in request.POST.items()})  # fmt: skip
            if not errors:
                return redirect("bid_pricing_inputs", bid_id=bid_id)
            for row in (r for item in items for r in item.rows):
                row.typed = {p: str(request.POST.get(f"{p}__{row.name}", ""))
                             for p in ("entry", "value", "text", "source")}  # fmt: skip
    keyed = {item.key for item in items}
    other = [r for r in pricingterms.problems(bid) if not any(f"({k})" in r for k in keyed)]
    context = {
        "bid": bid,
        "cost_proposal": payment_type == pricingterms.COST_PROPOSAL,
        "version": latest_version(bid),
        "payment_type": payment_type or "Unknown",
        "items": items,
        "other_reasons": other,
        "bearers": pricingterms.BEARERS,
        "tax": TaxTreatment.objects.filter(version=latest_version(bid))
        .select_related("certificate")
        .first(),
        "treatments": TAX_TREATMENTS,
        "files": _files(bid),
        "tax_blocked": "" if on_team else TEAM_ONLY,
        "blocked": blocked,
        "errors": errors,
    }
    return render(request, "estimating/pricing_inputs.html", context, status=400 if errors else 200)


@require_http_methods(["GET", "POST"])
def new_version_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """G-11: create the next bid version through versions.new_version (7.4 bid_version).
    On a subcontract bid it also starts a prime's own chain (versions.start_prime_chain)
    and continues one (new_version(prime=)), 7.4 "one version chain per prime" (B102)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    blocked = "" if user.pk in {u.pk for u in team_people(bid)} else TEAM_ONLY
    errors: list[str] = []
    made: versions.NewVersion | None = None
    chain: BidVersion | None = None
    primes = list(BidPrime.objects.filter(bid=bid).order_by("prime_name"))
    if request.method == "POST":
        chosen = request.POST.get("prime", "")
        prime = next((p for p in primes if str(p.bid_prime_id) == chosen), None)
        try:
            if blocked:
                raise versions.VersionRefused(blocked)
            if chosen and prime is None:
                raise versions.VersionRefused("choose one of this bid's primes")
            if request.POST.get("action") == "start_chain":
                if prime is None:
                    raise versions.VersionRefused("choose the prime whose chain to start")
                chain = versions.start_prime_chain(bid, prime, by=user)
            else:
                made = versions.new_version(
                    bid,
                    request.POST.get("reason", ""),
                    by=user,
                    detail=request.POST.get("detail", ""),
                    prime=prime,
                )
        except versions.VersionRefused as refused:
            errors.append(str(refused))
    # B102 (7.4 "one version chain per prime"): each prime's latest version, or None.
    chains = [(p, bid.versions.filter(bid_prime=p).order_by("-seq").first()) for p in primes]
    context = {
        "chains": chains,
        "chain": chain,
        "bid": bid,
        "version": latest_version(bid),
        "reasons": [(r.value, words) for r, words in REASON_WORDS.items()],
        "made": made,
        "copied": sorted(made.copied.items()) if made else [],
        "reopened": made.change.steps_reopened if made else [],
        "blocked": blocked,
        "errors": errors,
        "entered": request.POST if request.method == "POST" and errors else {},
    }
    return render(request, "estimating/new_version.html", context, status=400 if errors else 200)
