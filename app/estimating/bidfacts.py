"""Bid facts after bid start (block B129; bsbugs BS-042, BS-043; design 4D.4 A, 4D.2, 4D.5
G-17, 11.2a).

/bids/<uuid>/facts/ (bid_facts) enters the bid inputs that had no page:

- Routing facts, set by the Contracts Lead through bids.set_routing_fact(): payment type (Q4),
  set-aside type, NAICS code, subcontracting-plan requirement and evaluated-price rule. The
  page also shows what gate G-17 still needs, since part of it is kept in the company
  settings (BS-028).
- Where the work is, recorded by the bid team through capture.record(): in the United States,
  or the host country and who verifies its requirements.
- Responsiveness criteria, one line each with its source, recorded the same way.

Every rule stays in bids.py, capture.py and setaside.py; this module only checks what the page
itself asks for. Each fact needs its source; the change log keeps the old and new values.

TODO(design): 4D.4 A asks for the host country "if the location is outside the US" and has no
field that says it is not: "in the United States" is recorded as host_country "United States",
and Missing Inputs then stops asking for the verifier.
TODO(design): 4D.4 A "list of {criterion, source ref}" and "becomes T1 rows": the list is kept
as one line per criterion; the T1 rows are entered on the compliance matrix by a person.
TODO(design): bid_routing has no source column (B29b): the source of the evaluated-price rule is
kept in its text ("Must cite a solicitation location"); the other sources are in the change log.
TODO(design): 7.3 has no row for a changed routing fact. Owner decision 2026-12-26: correcting
the set-aside type or NAICS code reopens step 3 (steps.record_eligibility_change); the other
facts, and entering a value that was Unknown, reopen nothing. A submitted bid's facts are fixed
(as B122 does for the due date).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.access import DbRoleTable, is_administrator, person_id
from app.core.contracts import Designation
from app.core.models import ChangeLog, User
from app.estimating import capture, setaside
from app.estimating.bids import REOPENING_FACTS, RoutingRefused, set_routing_fact
from app.estimating.contracts import SetAside, SubcontractingPlan
from app.estimating.models import Bid, BidRouting
from app.estimating.pages import _open_bid
from app.estimating.steps import _on_team, eligibility_reopens
from app.estimating.strategies import STRATEGIES
from app.rules.status import BidStatus

HOME_COUNTRY = capture.HOME_COUNTRY
HOME_NAMES = frozenset({"us", "u.s.", "usa", "u.s.a.", "united states of america", "united states"})
CRITERIA, COUNTRY, VERIFIER = "responsiveness_criteria", "host_country", "host_country_verifier"
PAYMENT_TYPES = tuple(s.payment_type for s in STRATEGIES)
SOURCE_MARK = " (source: "
CHANGEABLE = (BidStatus.HOLD.value, BidStatus.READY.value)  # not once the bid is submitted
TEAM_ONLY = "Only the bid team can do this"
LEAD_ONLY = "Only the Contracts Lead can do this"
UNKNOWN = "Unknown"


class FactRefused(ValueError):
    """A fact cannot be saved (the message says why)."""


@dataclass(frozen=True)
class Fact:
    """One routing fact on the page."""

    name: str  # the bid_routing column
    label: str
    why: str
    value: str  # "" = Unknown
    choices: tuple[str, ...] = ()
    reopens: bool = False  # saving a different value now reopens step 3

    @property
    def shown(self) -> str:
        return self.value or UNKNOWN

    @property
    def missing(self) -> bool:
        if self.name == "q4_payment" and self.value not in self.choices:
            return True  # free text from before B134 selects no price rule (BS-008)
        return self.value in ("", UNKNOWN, SubcontractingPlan.NOT_VERIFIED.value)


FACTS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    (
        "q4_payment",
        "Payment type",
        "Decides how the price is worked out (G-4). Unknown until it is one of the listed types.",
        PAYMENT_TYPES,
    ),
    (
        "set_aside_type",
        "Set-aside type",
        "Decides which company certification and size status the bid needs before release.",
        tuple(s.value for s in SetAside),
    ),
    (
        "naics_code",
        "NAICS code",
        "The company's size status is read for this code.",
        (),
    ),
    (
        "subcontracting_plan_required",
        "Subcontracting plan required",
        "When it is Yes, the package index must list the plan.",
        tuple(p.value for p in SubcontractingPlan),
    ),
    (
        "evaluated_price_rule",
        "Evaluated-price rule",
        "How the buyer works out the price it compares. Needed before step 6.",
        (),
    ),
)
LABELS = {name: label for name, label, _why, _choices in FACTS}


@dataclass(frozen=True)
class Criterion:
    text: str
    source: str


@dataclass(frozen=True)
class Change:
    """One change of a routing fact, from the change log."""

    on: object
    person: str
    label: str
    old: str
    new: str
    source: str


def _closed(bid: Bid) -> str:
    return "" if bid.status in CHANGEABLE else f"Bid facts are fixed once the bid is {bid.status}"


def why_not_lead(bid: Bid, user: User) -> str:
    """Why the person cannot set routing facts now, in plain words; else blank."""
    if not DbRoleTable().holds(person_id(user), Designation.CONTRACTS_LEAD):
        return LEAD_ONLY
    return _closed(bid)


def why_not_team(bid: Bid, user: User) -> str:
    """Why the person cannot record the location or the criteria now; else blank."""
    return _closed(bid) if _on_team(bid, person_id(user)) else TEAM_ONLY


def facts(bid: Bid) -> list[Fact]:
    routing = BidRouting.objects.get(bid=bid)
    found = [Fact(n, label, why, getattr(routing, n), ch) for n, label, why, ch in FACTS]
    if not eligibility_reopens(bid):
        return found
    return [replace(f, reopens=f.name in REOPENING_FACTS and not f.missing) for f in found]


def criteria(bid: Bid) -> list[Criterion]:
    found = capture.resolve(bid, CRITERIA)
    lines = (found.value or "").splitlines()
    parts = [line.rpartition(SOURCE_MARK) for line in lines if line.strip()]
    return [Criterion(t, s.removesuffix(")")) if t else Criterion(s, "") for t, _m, s in parts]


def changes(bid: Bid) -> list[Change]:
    """Changes of the routing facts since bid start, newest first."""
    rows = ChangeLog.objects.filter(
        record_type=BidRouting._meta.label,
        record_id=str(BidRouting.objects.values_list("pk", flat=True).get(bid=bid)),
        field__in=LABELS,
        old__isnull=False,
    ).order_by("-change_id")
    people = {int(r.person) for r in rows if r.person.isdecimal()}
    names = {str(k): v for k, v in User.objects.filter(pk__in=people).values_list("pk", "username")}
    return [
        Change(r.timestamp, names.get(r.person, UNKNOWN), LABELS[r.field], r.old or UNKNOWN,
               r.new or UNKNOWN, r.reason)
        for r in rows
    ]  # fmt: skip


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _source(data: dict[str, str]) -> str:
    source = _one_line(data.get("source", ""))
    if not source:
        raise FactRefused('give the source, for example "Section L, page 12"')
    return source


def save_fact(bid: Bid, data: dict[str, str], *, by: User) -> None:
    """The Contracts Lead sets one routing fact, with its source."""
    refusal = why_not_lead(bid, by)
    if refusal:
        raise FactRefused(refusal)
    now = {f.name: f for f in facts(bid)}.get(data.get("fact", ""))
    if now is None:
        raise FactRefused("choose a fact on this page")
    value, source = _one_line(data.get("value", "")), _source(data)
    if not value:
        raise FactRefused(f"enter the {now.label}")
    if now.name == "q4_payment" and value not in now.choices:
        raise FactRefused("choose one of the listed payment types")
    if now.name == "evaluated_price_rule":
        value = f"{value}{SOURCE_MARK}{source})"
    if value == now.value:
        raise FactRefused(f"{now.label} is already {value}")
    try:
        set_routing_fact(bid, now.name, value, by=person_id(by), source_ref=source)
    except RoutingRefused as refused:
        raise FactRefused(str(refused).replace(f"{now.name}:", f"{now.label}:")) from None


def _record(bid: Bid, key: str, value: str, source: str, by: User) -> None:
    try:
        capture.record(bid, key, value, by=person_id(by), source_ref=source)
    except capture.CaptureRefused as refused:
        raise FactRefused(str(refused)) from None


def save_location(bid: Bid, data: dict[str, str], *, by: User) -> None:
    """The bid team records where the work is; abroad also needs who verifies the rules."""
    refusal = why_not_team(bid, by)
    if refusal:
        raise FactRefused(refusal)
    where = data.get("where", "")
    if where not in ("home", "abroad"):
        raise FactRefused("choose where the work is")
    source = _source(data)
    if where == "home":
        _record(bid, COUNTRY, HOME_COUNTRY, source, by)
        return
    country, verifier = _one_line(data.get("country", "")), _one_line(data.get("verifier", ""))
    if not country or country.casefold() in HOME_NAMES:
        raise FactRefused("enter the country outside the United States")
    if not verifier:
        raise FactRefused("name who verifies the host country's requirements")
    with transaction.atomic():
        _record(bid, COUNTRY, country, source, by)
        _record(bid, VERIFIER, verifier, source, by)


def _save_criteria(bid: Bid, rows: list[Criterion], by: User) -> None:
    text = "\n".join(f"{c.text}{SOURCE_MARK}{c.source})" for c in rows)
    _record(bid, CRITERIA, text, "; ".join(dict.fromkeys(c.source for c in rows)), by)


def add_criterion(bid: Bid, data: dict[str, str], *, by: User) -> None:
    refusal = why_not_team(bid, by)
    if refusal:
        raise FactRefused(refusal)
    text, source = _one_line(data.get("criterion", "")), _source(data)
    if not text:
        raise FactRefused("enter the criterion")
    with transaction.atomic():
        Bid.objects.select_for_update().get(pk=bid.pk)  # two people adding at once
        rows = criteria(bid)
        if any(c.text.casefold() == text.casefold() for c in rows):
            raise FactRefused("that criterion is already listed")
        _save_criteria(bid, [*rows, Criterion(text, source)], by)


def remove_criterion(bid: Bid, data: dict[str, str], *, by: User) -> None:
    refusal = why_not_team(bid, by)
    if refusal:
        raise FactRefused(refusal)
    with transaction.atomic():
        Bid.objects.select_for_update().get(pk=bid.pk)
        rows = criteria(bid)
        kept = [c for c in rows if c.text != data.get("criterion", "")]
        if len(kept) == len(rows):
            raise FactRefused("that criterion is not listed any more")
        if not kept:
            raise FactRefused("add the right criterion first: the list cannot be left empty")
        _save_criteria(bid, kept, by)


def main_action(bid: Bid, user: User) -> str:
    """11.2a "One main action per page": the first missing fact the person can enter now."""
    if not why_not_lead(bid, user):
        found = next((f.name for f in facts(bid) if f.missing), "")
        if found:
            return found
    if why_not_team(bid, user):
        return ""
    return "criterion" if capture.resolve(bid, COUNTRY).known else "location"


ACTIONS = {
    "fact": save_fact,
    "location": save_location,
    "criterion": add_criterion,
    "remove": remove_criterion,
}


@require_http_methods(["GET", "POST"])
def facts_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The bid's facts: what is known, what is missing, and a form for each."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    if request.method == "POST":
        data = {k: str(v) for k, v in request.POST.items()}
        try:
            act = ACTIONS.get(data.get("action", ""))
            if act is None:
                raise FactRefused("choose an action on this page")
            act(bid, data, by=user)
        except FactRefused as refused:
            errors.append(str(refused))
        else:
            return redirect("bid_facts", bid_id=bid_id)
    failed, unverified = setaside.problems(bid)
    country = capture.resolve(bid, COUNTRY)
    context = {
        "bid": bid,
        "facts": facts(bid),
        "country": country,
        "at_home": country.value == HOME_COUNTRY,
        "verifier": capture.resolve(bid, VERIFIER),
        "criteria": criteria(bid),
        "eligibility": failed + unverified,
        "changes": changes(bid),
        "why_not_lead": why_not_lead(bid, user),
        "why_not_team": why_not_team(bid, user),
        "main_action": main_action(bid, user),
        "is_administrator": is_administrator(user),
        "errors": errors,
        "entered": request.POST,
    }
    return render(request, "estimating/bid_facts.html", context, status=400 if errors else 200)
