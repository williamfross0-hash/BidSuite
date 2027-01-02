"""Service-quote pages (design 7.11, 11.2a; block B33c1). Every page needs a full sign-in;
Administrators get 403 (4A); a quote page opens only for the bid's creator and team.

- /service-quotes/new/ (service_quote_new): start a quote when the service-quote work type
  is on (1A), whatever the construction work type is: bid, routing, team, snapshots, header.
- /service-quotes/<uuid>/ (service_quote): header (7.11 step 1) and pricing terms and price.
- /service-quotes/<uuid>/release/ (service_quote_release): T12-S, the records and approvals,
  and the quote letter (main action). Refusals answer 400.

TODO(design): 7.11 step 1 lists the intake, not a start screen: the page asks the 4B bid
basics a quote needs; role Prime, phase RFQ, project = quote number, owner = customer and
location blank (a subcontract quote with primes, AT-E30, starts from the bid wizard path).
"""

import uuid
from datetime import UTC
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.companysettings import business_unit_choices, work_type_enabled
from app.core.contracts import Designation, Role
from app.core.models import BidFile, User, WorkType
from app.estimating.bids import start_service_quote
from app.estimating.contracts import (
    BID_TEAM_DESIGNATIONS,
    BidRole,
    BidStart,
    BidStartRefused,
    FundingSource,
    ProcurementPhase,
    RoutingAnswers,
    TeamAssignment,
)
from app.estimating.models import Bid
from app.estimating.pages import _open_bid, _signed_in_user
from app.estimating.snapshots import take_snapshots
from app.estimating.wizard import WORDS, _holders, _name
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.servicequote import lines, release
from app.servicequote.contracts import PricingTerms, QuoteIntake, QuoteRefused, QuoteStrategy
from app.servicequote.models import RecordKind

STRATEGIES = [("", "Not chosen yet")] + [(s.value, s.value) for s in QuoteStrategy]


# BS-074: the people a quote needs (bid type and flowdowns: Contracts Lead; submission:
# Authorized Official). TODO(design): 7.11 names no team for a quote.
TEAM_FIELDS = (
    ("second_reviewer", Designation.SECOND_REVIEWER),
    ("pricing_approver", Designation.PRICING_APPROVER),
    ("contracts_lead", Designation.CONTRACTS_LEAD),
    ("authorized_official", Designation.AUTHORIZED_OFFICIAL),
    ("compliance_officer", Designation.COMPLIANCE_OFFICER),  # accepts step 0 (G-2)
    ("bid_manager", Designation.BID_MANAGER),  # G-2 asks for one while step 1 is open
)


class StartForm(forms.Form):
    bid_no = forms.CharField(label="Quote number")
    name = forms.CharField(label="Quote name")
    customer = forms.CharField(label="Customer")
    rfq_po_ref = forms.CharField(label="Customer RFQ or PO reference", required=False)
    business_unit = forms.ChoiceField(label="Business unit")
    funding_source = forms.ChoiceField(
        label="Who pays (funding source)",
        choices=[(f.value, WORDS.get(f.value, f.value)) for f in FundingSource],
    )
    defense_buyer = forms.BooleanField(label="The buyer is a defense agency", required=False)
    dfars_clauses = forms.BooleanField(label="The RFQ carries DFARS clauses", required=False)
    due = forms.DateTimeField(
        label="Quote due (date and time)",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
    )
    due_tz = forms.CharField(label="Time zone", initial="America/New_York")
    # BS-081: any User may price the quote. TODO(design): 7.11 names no team for a quote.
    estimator = forms.ChoiceField(
        label="Estimator", required=False, help_text="Only when someone else will price it"
    )
    second_reviewer = forms.ChoiceField(label="Second Reviewer", required=False)
    pricing_approver = forms.ChoiceField(label="Pricing Approver", required=False)
    contracts_lead = forms.ChoiceField(label="Contracts Lead", required=False)
    authorized_official = forms.ChoiceField(label="Authorized Official", required=False)
    compliance_officer = forms.ChoiceField(label="Compliance Officer", required=False)
    bid_manager = forms.ChoiceField(label="Bid Manager", required=False)
    strategy = forms.ChoiceField(label="Pricing strategy", choices=STRATEGIES, required=False)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.label_suffix = ""
        self.fields["business_unit"].choices = business_unit_choices()  # type: ignore[attr-defined]
        people = User.objects.filter(is_active=True, role=Role.USER.value).order_by("pk")
        self.fields["estimator"].choices = [  # type: ignore[attr-defined]
            ("", "The person starting the quote"),
            *((str(u.pk), _name(u)) for u in people),
        ]
        for name, designation in (*TEAM_FIELDS,):
            self.fields[name].choices = _holders(designation)  # type: ignore[attr-defined]

    def clean_due_tz(self) -> str:
        zone = str(self.cleaned_data["due_tz"])
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise forms.ValidationError("Unknown time zone.") from exc
        return zone


def _start(data: dict[str, Any]) -> BidStart:
    due = data["due"].replace(tzinfo=ZoneInfo(data["due_tz"])).astimezone(UTC)
    # 4B: only the bid-team designations are recorded; the others join the team without one.
    picked = (
        TeamAssignment(data[key], d if d in BID_TEAM_DESIGNATIONS else None)
        for key, d in TEAM_FIELDS
        if data[key]
    )
    estimator = (TeamAssignment(data["estimator"]),) if data["estimator"] else ()
    team = tuple(dict.fromkeys((*picked, *estimator)))  # one person, one plain membership
    routing = RoutingAnswers(
        FundingSource(data["funding_source"]),
        data["defense_buyer"],
        data["dfars_clauses"],
        q1_buyer=data["customer"],
    )
    return BidStart(
        bid_no=data["bid_no"],
        project_id=data["bid_no"],
        name=data["name"],
        location="",
        owner_agency=data["customer"],
        business_unit=data["business_unit"],
        role=BidRole.PRIME,
        procurement_phase=ProcurementPhase.RFQ,
        due_utc=due,
        due_tz=data["due_tz"],
        routing=routing,
        team=team,
    )


@require_http_methods(["GET", "POST"])
def new_quote(request: HttpRequest) -> HttpResponse:
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    if not work_type_enabled(WorkType.SERVICE):
        return render(request, "servicequote/new.html", {"off": True}, status=400)
    form = StartForm(request.POST or None)
    errors: list[str] = []
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        intake = QuoteIntake(
            data["customer"],
            data["rfq_po_ref"],
            "",
            QuoteStrategy(data["strategy"]) if data["strategy"] else None,
        )
        try:
            with transaction.atomic():
                bid_id = start_service_quote(_start(data), by=str(user.pk))
                take_snapshots(Bid.objects.get(pk=bid_id), by=user)
                lines.open_quote(bid_id, intake, by=user)
            return redirect("service_quote", bid_id=bid_id)
        except (BidStartRefused, QuoteRefused) as exc:
            errors.append(str(exc))
    status = 400 if request.method == "POST" else 200
    return render(request, "servicequote/new.html", {"form": form, "errors": errors}, status=status)


def _tracked(text: str, what: str) -> Tracked:
    if not text.strip():
        return Tracked.unknown("not entered")
    try:
        return Tracked(Decimal(text.strip()), Marker.NONE, source_ref="quote page")
    except InvalidOperation as exc:
        raise QuoteRefused(f"{what} must be a number") from exc


def _post_quote(request: HttpRequest, bid: Bid, user: Any) -> None:
    post = request.POST
    if post.get("action") == "header":
        strategy = str(post.get("strategy", ""))
        intake = QuoteIntake(
            str(post.get("customer", "")),
            str(post.get("rfq_po_ref", "")),
            str(post.get("po_terms", "")),
            QuoteStrategy(strategy) if strategy else None,
        )
        lines.open_quote(bid.bid_id, intake, by=user)
        return
    rounding = _tracked(str(post.get("rounding", "")), "the rounding step")
    terms = PricingTerms(
        rounding.value,
        _tracked(str(post.get("material_handling", "")), "material handling"),
        _tracked(str(post.get("ceiling", "")), "the ceiling"),
        str(post.get("escalation_bearer", "")),
    )
    release.save_terms(bid, terms, by=user)


@require_http_methods(["GET", "POST"])
def quote_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    try:
        quote = lines.quote_of(bid)
        if request.method == "POST":
            _post_quote(request, bid, user)
            return redirect("service_quote", bid_id=bid_id)
    except (QuoteRefused, ValueError) as exc:
        errors.append(str(exc))
        quote = lines.quote_of(bid)
    context = {
        "bid": bid,
        "quote": quote,
        "strategies": STRATEGIES,
        "terms": release.stored_terms(bid),
        "price": release.quote_price(bid),
        "lines": lines.lines(bid),
        "errors": errors,
    }
    return render(request, "servicequote/quote.html", context, status=400 if errors else 200)


def _post_release(request: HttpRequest, bid: Bid, user: Any) -> str:
    post = request.POST
    action = str(post.get("action", ""))
    if action == "letter":
        return f"Quote letter generated (file {release.generate_quote_letter(bid, by=user)})."
    kinds = {k.name.lower(): k for k in RecordKind}
    if action not in kinds:
        raise QuoteRefused("unknown action")
    row = release.record(
        bid,
        kinds[action],
        by=user,
        official_name=str(post.get("official_name", "")),
        evidence_file=str(post.get("evidence_file", "")),
        answer=str(post.get("answer", "")),
        reason=str(post.get("reason", "")),
        req_id=str(post.get("req_id", "")),
    )
    return f"{row.kind} recorded."


@require_http_methods(["GET", "POST"])
def release_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: list[str] = []
    done = ""
    try:
        lines.quote_of(bid)
        if request.method == "POST":
            done = _post_release(request, bid, user)
    except QuoteRefused as exc:
        errors.append(str(exc))
        lines.quote_of(bid)
    checks = release.release_checklist(bid)
    files = BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False).order_by("name")
    context = {
        "bid": bid,
        "checks": [c for c in checks if c.applies],
        "not_applicable": [c for c in checks if not c.applies],
        "records": release.records(bid),
        "blockers": release.blockers(bid),
        "price": release.quote_price(bid).price,
        "second_review": release.second_review_needed(bid),
        "files": files,
        "kinds": {k.name.lower(): k.label for k in RecordKind},
        "errors": errors,
        "done": done,
    }
    return render(request, "servicequote/release.html", context, status=400 if errors else 200)
