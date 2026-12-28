"""Bid-start wizard: screens, answers kept until Start, role-default pre-fill (B17b).

Design 4B bid-start rows, 4D.4 A, Appendix D1 (routing questions), 11.2a ("wizards ask a
few questions per screen, show where the person is"). The answers stay in the person's
session until Start bid; start_bid() (B17a) then creates the bid in one transaction.

TODO(design): 11.2a "offer Save and finish later": a saved draft needs user_draft (6.3),
not built; the answers live in the session until Start bid or sign-out.
TODO(design): 11.2a "explains each routing question in plain words with an example":
Appendix D1 gives what must be established for Q1–Q4 but no example; that text is shown.
TODO(design): 4D.3 role defaults have no Pricing Approver role: the person picks one.
Pre-fill (B17b plan): Second Reviewer = first person of the "Second Reviewer pool" who
is not the preparer; Authorized Official = first of "Authorized Officials"; the Contracts
Lead role default joins the team (no designation) so they can confirm the bid type.
B17c1: a "parties" screen after Bid basics, only for Subcontractor bids (each prime and
the scope offered to it) and JV bids (JV detail and each partner); 4B bid basics row.
B84c: "Copy from a past bid" (7.3c) keeps only the past bid version and the ticked groups
in the session (COPY); each screen not yet answered starts from copy_initial(), and an
answer counts only once the person presses Next on its screen (each must be confirmed).
"""

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.utils import timezone
from django.utils.datastructures import MultiValueDict

from app.core.companysettings import business_unit_choices
from app.core.contracts import Designation, Role
from app.core.models import CompanyRole, DesignationGrant, User
from app.core.roledefaults import role_default
from app.estimating.bids import BID_NO_USED, derive_bid_type
from app.estimating.contracts import (
    BidRole,
    BidStart,
    BidType,
    FundingSource,
    ProcurementPhase,
    RoutingAnswers,
    SetAside,
    SubcontractingPlan,
    TeamAssignment,
)
from app.estimating.models import Bid
from app.estimating.parties import JvEntry, PartnerEntry, PrimeEntry
from app.rules.categories import InformationCategory

if TYPE_CHECKING:
    from app.estimating.copyfrom import CopyAnswers

SESSION_KEY = "b17b_bid_drafts"  # {draft id: answers}, one per tab (BS-056)


# What the choices say (11.2a "Plain labels", BS-019); the stored value stays the 4D.4 A code.
WORDS: dict[str, str] = {
    "JV": "Joint venture (JV)",
    "QualificationsOnly": "Qualifications only, no price",
    "RFQ": "Request for quotation (RFQ)",
    "RFP": "Request for proposal (RFP)",
    "SealedBid": "Sealed bid (IFB)",
    "BAFO": "Best and final offer (BAFO)",
    "Phase1": "Phase 1 of a two-phase purchase",
    "Phase2": "Phase 2 of a two-phase purchase",
    "NegotiatedRevision": "Revised proposal after negotiation",
    "DirectFederal": "The federal government, with us directly",
    "FederalSubcontract": "The federal government, through a prime contractor",
    "FederallyAssisted": "A state, local, tribal or private owner, with federal help",
    "StateLocal": "A state or local government",
    "Private": "A private owner",
}
NO_ANSWER = "Not known yet"


def _choices(enum: Any) -> list[tuple[str, str]]:
    return [(e.value, WORDS.get(e.value, e.value)) for e in enum]


def _payment_choices() -> list[tuple[str, str]]:
    """Q4 names one of the payment types a price can be worked out for (7.5, BS-008)."""
    from app.estimating.pricing import payment_types  # pricing reads the bid's records

    return [("", NO_ANSWER), *((t, t) for t in payment_types())]


class BasicsForm(forms.Form):
    """4B "Bid basics", procurement phase, due date, time and time zone (4D.4 A)."""

    bid_no = forms.CharField(label="Bid number")
    project_id = forms.CharField(label="Project reference")
    name = forms.CharField(label="Bid name")
    location = forms.CharField(label="Where is the work?")
    owner_agency = forms.CharField(label="Who is the owner or agency?")
    business_unit = forms.ChoiceField(label="Which business unit bids it?")
    role = forms.ChoiceField(
        label="Do we bid as prime, subcontractor or JV?", choices=_choices(BidRole)
    )
    procurement_phase = forms.ChoiceField(
        label="What does this phase ask for?", choices=_choices(ProcurementPhase)
    )
    price_required = forms.ChoiceField(
        label="Is a price required in this phase?",
        choices=[
            ("default", "Use the usual rule: no for qualifications only and for phase 1"),
            ("yes", "Yes"),
            ("no", "No"),
        ],
    )
    due_date = forms.DateField(label="Due date", widget=forms.DateInput(attrs={"type": "date"}))
    due_time = forms.TimeField(label="Due time", widget=forms.TimeInput(attrs={"type": "time"}))
    due_tz = forms.CharField(
        label="Time zone of the due time",
        help_text="Pick one, or type another such as Europe/London",
        widget=forms.TextInput(attrs={"list": "time-zones"}),
    )

    past_due_ok = forms.BooleanField(  # BS-063: shown only when the due date has passed
        label="The due date has passed. Start this bid anyway",
        required=False,
        widget=forms.HiddenInput(),
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        cast(forms.ChoiceField, self.fields["business_unit"]).choices = business_unit_choices()

    def clean_bid_no(self) -> str:
        number: str = self.cleaned_data["bid_no"].strip()
        if Bid.objects.filter(bid_no=number).exists():  # BS-060
            raise forms.ValidationError(BID_NO_USED)
        return number

    def clean(self) -> dict[str, Any]:
        data: dict[str, Any] = super().clean() or self.cleaned_data
        if all(data.get(n) is not None for n in ("due_date", "due_time", "due_tz")):
            due = datetime.combine(
                data["due_date"], data["due_time"], tzinfo=ZoneInfo(data["due_tz"])
            )
            if due < timezone.now():
                self.fields["past_due_ok"].widget = forms.CheckboxInput()
                if not data.get("past_due_ok"):
                    self.add_error(
                        "due_date",
                        "This due date has already passed. Correct it, or tick the box at the "
                        "end of this screen to start the bid anyway.",
                    )
        return data

    def clean_due_tz(self) -> str:
        zone: str = self.cleaned_data["due_tz"].strip()
        try:
            ZoneInfo(zone)
        except ZoneInfoNotFoundError, ValueError:
            raise forms.ValidationError(
                "Enter a time zone name such as America/New_York or Europe/London."
            ) from None
        return zone


class RoutingForm(forms.Form):
    """Routing Q1–Q4 (Appendix D1) and the 4D.4 A facts the bid type is derived from."""

    funding_source = forms.ChoiceField(
        label="Whose money pays for the work?", choices=_choices(FundingSource)
    )
    defense_buyer = forms.BooleanField(
        label=(
            "Is the buyer, or the prime's customer, the Department of Defense or a defense agency?"
        ),
        required=False,
    )
    dfars_clauses = forms.BooleanField(
        label="Does the solicitation or prime contract include DFARS clauses?", required=False
    )
    q1_buyer = forms.CharField(
        label="Q1. Who is buying, whose money and rules apply?",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    q2_selection = forms.CharField(
        label="Q2. How will the buyer select?",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    q3_delivery = forms.CharField(
        label="Q3. How is the job delivered?",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    q3_ordering = forms.CharField(
        label="Q3, second part. How is the job ordered?",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    q4_payment = forms.ChoiceField(label="Q4. How is the company paid?", required=False)
    evaluated_price_rule = forms.CharField(
        label="How is the evaluated price calculated? (cite the solicitation page)", required=False
    )
    cpppc_flag = forms.BooleanField(
        label="Is the payment cost-plus-percentage-of-cost?", required=False
    )
    naics_code = forms.CharField(label="NAICS code", required=False)
    set_aside_type = forms.ChoiceField(
        label="Set-aside", choices=_choices(SetAside), initial=SetAside.UNKNOWN.value
    )
    subcontracting_plan_required = forms.ChoiceField(
        label="Is a subcontracting plan required?",
        choices=_choices(SubcontractingPlan),
        initial=SubcontractingPlan.NOT_VERIFIED.value,
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        choices = _payment_choices()
        cast(forms.ChoiceField, self.fields["q4_payment"]).choices = choices
        copied = self.initial.get("q4_payment")
        if copied and copied not in dict(choices):  # free text of an earlier bid (BS-008)
            self.initial = {**self.initial, "q4_payment": ""}


# Appendix D1 "What must be established", shown beside each question (11.2a).
ROUTING_HELP = {
    "q1_buyer": "Agency or prime; funding source; FAR/DFARS clauses and prime flowdowns; "
    "CUI/FCI involved; set-aside type and NAICS size standard; whether a subcontracting "
    "plan or limits on subcontracting apply.",
    "q2_selection": "Which phase asks for price; what makes the offer responsive; exactly "
    "how the evaluated price is calculated.",
    "q3_delivery": "Who awards and carries cost risk; master vs order terms; ceilings; "
    "pricing book or coefficients (JOC).",
    "q4_payment": "Whether the payment type is permitted (cost-plus-percentage-of-cost is "
    "flagged); unusual terms to the Contracts Lead.",
}


class CategoriesForm(forms.Form):
    """4B "Information categories on the files" (5.5). Required: tick some, or none."""

    categories = forms.MultipleChoiceField(
        label="Which kinds of information are in this bid's files?",
        choices=_choices(InformationCategory),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    none_apply = forms.BooleanField(label="None of these", required=False)

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if bool(data.get("categories")) == bool(data.get("none_apply")):
            raise forms.ValidationError(
                "Tick each kind of information in the files, or tick None of these (not both)."
            )
        return data


def _holders(designation: Designation) -> list[tuple[str, str]]:
    users = User.objects.filter(
        is_active=True,
        role=Role.USER.value,
        pk__in=DesignationGrant.objects.filter(
            designation=designation.value, revoked_at__isnull=True
        ).values("user_id"),
    ).order_by("pk")
    return [("", "Unknown – choose")] + [(str(u.pk), _name(u)) for u in users]


def _name(user: User) -> str:
    return user.get_full_name() or user.get_username()


class TeamForm(forms.Form):
    """4B "Bid team and designations for this bid"; Second Reviewer ≠ preparer."""

    second_reviewer = forms.ChoiceField(label="Who is the Second Reviewer?", required=False)
    pricing_approver = forms.ChoiceField(label="Who is the Pricing Approver?", required=False)
    authorized_official = forms.ChoiceField(label="Who is the Authorized Official?", required=False)
    members = forms.MultipleChoiceField(
        label="Who else is on the bid team?", required=False, widget=forms.CheckboxSelectMultiple
    )

    def __init__(self, *args: Any, preparer: str, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.preparer = preparer
        for name, designation in _TEAM_FIELDS.items():
            cast(forms.ChoiceField, self.fields[name]).choices = _holders(designation)
        users = User.objects.filter(is_active=True, role=Role.USER.value).order_by("pk")
        cast(forms.ChoiceField, self.fields["members"]).choices = [
            (str(u.pk), _name(u)) for u in users
        ]

    def clean_second_reviewer(self) -> str:
        chosen: str = self.cleaned_data["second_reviewer"]
        if chosen and chosen == self.preparer:
            raise forms.ValidationError(
                "The Second Reviewer must be someone other than you (the preparer)."
            )
        return chosen


_TEAM_FIELDS = {
    "second_reviewer": Designation.SECOND_REVIEWER,
    "pricing_approver": Designation.PRICING_APPROVER,
    "authorized_official": Designation.AUTHORIZED_OFFICIAL,
}
SCREENS: dict[str, tuple[str, type[forms.Form]]] = {
    "basics": ("Bid basics", BasicsForm),
    "routing": ("Routing questions", RoutingForm),
    "categories": ("Information in the files", CategoriesForm),
    "team": ("Bid team", TeamForm),
}


PARTIES = "parties"
ADD_ROW = "add_row"


class PrimeRowForm(forms.Form):
    """One 7.4 bid_prime row: the prime and the scope offered to it."""

    prime_name = forms.CharField(label="Prime contractor", required=False)
    scope_offered = forms.CharField(
        label="Scope offered to this prime",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if bool(data.get("prime_name", "").strip()) != bool(data.get("scope_offered", "").strip()):
            raise forms.ValidationError("Enter both the prime and the scope offered to it.")
        return data


class PartnerRowForm(forms.Form):
    """One 7.4 jv_partner row. Blank share or text = Unknown."""

    partner = forms.CharField(label="Partner", required=False)
    share = forms.DecimalField(
        label="Share (%)",
        required=False,
        max_digits=7,
        decimal_places=4,
        help_text="Blank = Unknown",
    )
    work_split = forms.CharField(label="Work split", required=False)
    risk_split = forms.CharField(label="Risk split", required=False)
    registration_verified = forms.CharField(
        label="How was this partner's registration verified?", required=False
    )

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        rest = [data.get(k) for k in ("share", "work_split", "risk_split", "registration_verified")]
        if not data.get("partner", "").strip() and any(v not in (None, "") for v in rest):
            raise forms.ValidationError("Enter the partner's name for this row.")
        share = data.get("share")
        if share is not None and not Decimal(0) < share <= Decimal(100):
            raise forms.ValidationError("A share is more than 0 % and at most 100 %.")
        return data


class JvForm(forms.Form):
    """7.4 jv_detail: JV legal name, registration, managing and signing partner."""

    jv_legal_name = forms.CharField(label="JV legal name")
    jv_registration = forms.CharField(
        label="JV registration", required=False, help_text="Blank = Unknown"
    )
    managing_partner = forms.CharField(label="Managing partner")
    signing_partner = forms.CharField(label="Signing partner")


PrimeRows = forms.formset_factory(PrimeRowForm, extra=1)
PartnerRows = forms.formset_factory(PartnerRowForm, extra=2)


class PartiesScreen:
    """The parties screen: prime rows (Subcontractor) or JV detail and partner rows (JV)."""

    def __init__(
        self,
        role: str,
        data: MultiValueDict[str, str] | None = None,
        initial: tuple[dict[str, Any] | None, list[dict[str, Any]]] = (None, []),
    ) -> None:
        self.jv = role == BidRole.JV.value
        self.main = JvForm(data, initial=initial[0]) if self.jv else None
        rows = PartnerRows if self.jv else PrimeRows
        self.rows = rows(data, prefix="row", initial=initial[1] or None)
        self.key = "partner" if self.jv else "prime_name"
        self.errors: list[str] = []

    def filled(self) -> list[dict[str, Any]]:
        return [f.cleaned_data for f in self.rows if f.cleaned_data.get(self.key, "").strip()]

    def is_valid(self) -> bool:
        self.errors = []
        if not (self.rows.is_valid() and (self.main is None or self.main.is_valid())):
            return False
        names = [r[self.key].strip().casefold() for r in self.filled()]
        what = "partner" if self.jv else "prime and the scope offered to it"
        if not names:
            self.errors.append(f"Enter at least one {what}.")
        elif len(set(names)) != len(names):
            self.errors.append(f"Enter each {'partner' if self.jv else 'prime'} once.")
        return not self.errors

    def non_field_errors(self) -> list[str]:
        return self.errors

    def entries(self) -> tuple[list[PrimeEntry], JvEntry | None]:
        """The rows for record_primes() / record_jv(); is_valid() must be True."""
        rows = self.filled()
        if self.main is None:
            return [PrimeEntry(r["prime_name"], r["scope_offered"]) for r in rows], None
        m = self.main.cleaned_data
        partners = tuple(
            PartnerEntry(
                r["partner"],
                r["share"],
                r["work_split"],
                r["risk_split"],
                r["registration_verified"],
            )
            for r in rows
        )
        return [], JvEntry(
            m["jv_legal_name"],
            m["managing_partner"],
            m["signing_partner"],
            partners,
            m["jv_registration"],
        )


def role_of(state: dict[str, Any]) -> str:
    return str((state.get("basics", {}).get("role") or [""])[0])


def has_parties(state: dict[str, Any]) -> bool:
    return role_of(state) in (BidRole.SUBCONTRACTOR.value, BidRole.JV.value)


def screens_for(state: dict[str, Any]) -> list[tuple[str, str]]:
    """The screens in order; the parties screen only for Subcontractor and JV bids."""
    order = [(k, title) for k, (title, _) in SCREENS.items()]
    if has_parties(state):
        title = "JV partners" if role_of(state) == BidRole.JV.value else "Primes"
        order.insert(1, (PARTIES, title))
    return order


def add_row(state: dict[str, Any]) -> None:
    """The "Add a row" button: one more empty row on the parties screen."""
    answers = state.setdefault(PARTIES, {})
    answers.pop(ADD_ROW, None)
    total = int((answers.get("row-TOTAL_FORMS") or ["0"])[0] or 0)
    answers["row-TOTAL_FORMS"] = [str(total + 1)]


@dataclass(frozen=True)
class Prefill:
    """Team pre-fill from the role defaults in effect for the unit (B15c3a)."""

    initial: dict[str, Any]
    contracts_lead: str | None  # person ID, or None = Unknown


def prefill(unit: str, preparer: str) -> Prefill:
    pool = role_default(CompanyRole.SECOND_REVIEWER, unit).members
    officials = role_default(CompanyRole.AUTHORIZED_OFFICIAL, unit).members
    lead = role_default(CompanyRole.CONTRACTS_LEAD, unit).members
    initial = {
        "second_reviewer": next((p for p in pool if p != preparer), ""),
        "authorized_official": officials[0] if officials else "",
        "members": [lead[0]] if lead else [],
    }
    return Prefill(initial, lead[0] if lead else None)


def saved(state: dict[str, Any], screen: str) -> MultiValueDict[str, str] | None:
    answers = state.get(screen)
    return None if answers is None else MultiValueDict(answers)


def new_draft(session: Any, state: dict[str, Any] | None = None) -> str:
    """Add an empty (or given) draft to the session and give its id."""
    draft = secrets.token_hex(8)
    session[SESSION_KEY] = session.get(SESSION_KEY, {}) | {draft: state or {}}
    return draft


def open_draft(session: Any, draft: str) -> tuple[str, dict[str, Any]]:
    """(id, answers) of the draft a tab names; the newest one when it names none."""
    drafts: dict[str, Any] = session.setdefault(SESSION_KEY, {})
    draft = draft or next(reversed(drafts), "") or secrets.token_hex(8)
    session.modified = True
    return draft, drafts.setdefault(draft, {})


def drop_draft(session: Any, draft: str) -> None:
    session.get(SESSION_KEY, {}).pop(draft, None)
    session.modified = True


def keep(state: dict[str, Any], screen: str, post: Any) -> None:
    skip = ("csrfmiddlewaretoken", "draft")
    state[screen] = {k: post.getlist(k) for k in post if k not in skip}


def bound(state: dict[str, Any], screen: str, preparer: str) -> Any:
    data = saved(state, screen)
    if data is None:
        return None
    if screen == PARTIES:
        return PartiesScreen(role_of(state), data)
    form_class = SCREENS[screen][1]
    if form_class is TeamForm:
        return TeamForm(data, preparer=preparer)
    return form_class(data)


def routing_answers(data: dict[str, Any]) -> RoutingAnswers:
    return RoutingAnswers(
        funding_source=FundingSource(data["funding_source"]),
        defense_buyer=data["defense_buyer"],
        dfars_clauses=data["dfars_clauses"],
        q1_buyer=data["q1_buyer"],
        q2_selection=data["q2_selection"],
        q3_delivery=data["q3_delivery"],
        q3_ordering=data["q3_ordering"],
        q4_payment=data["q4_payment"],
        evaluated_price_rule=data["evaluated_price_rule"],
        cpppc_flag=data["cpppc_flag"],
        naics_code=data["naics_code"].strip(),
        set_aside_type=SetAside(data["set_aside_type"]),
        subcontracting_plan_required=SubcontractingPlan(data["subcontracting_plan_required"]),
    )


def derived_type(state: dict[str, Any]) -> BidType | None:
    form = bound(state, "routing", "")
    if form is None or not form.is_valid():
        return None
    return derive_bid_type(routing_answers(form.cleaned_data))


def first_missing(state: dict[str, Any], preparer: str) -> str | None:
    """The first screen not yet answered validly (the wizard returns there)."""
    for screen, _ in screens_for(state):
        form = bound(state, screen, preparer)
        if form is None or not form.is_valid():
            return screen
    return None


def build_start(state: dict[str, Any], preparer: str) -> BidStart:
    """The BidStart for start_bid(); every screen must be valid (first_missing() None)."""
    clean = {
        s: f.cleaned_data
        for s in SCREENS
        if (f := bound(state, s, preparer)) is not None and f.is_valid()
    }
    b, t = clean["basics"], clean["team"]
    zone = ZoneInfo(b["due_tz"])
    due = datetime.combine(b["due_date"], b["due_time"], tzinfo=zone).astimezone(UTC)
    team = [TeamAssignment(t[n], d) for n, d in _TEAM_FIELDS.items() if t[n]]
    team += [TeamAssignment(p) for p in t["members"] if p != preparer]
    return BidStart(
        bid_no=b["bid_no"],
        project_id=b["project_id"],
        name=b["name"],
        location=b["location"],
        owner_agency=b["owner_agency"],
        business_unit=b["business_unit"],
        role=BidRole(b["role"]),
        procurement_phase=ProcurementPhase(b["procurement_phase"]),
        due_utc=due,
        due_tz=b["due_tz"],
        routing=routing_answers(clean["routing"]),
        categories=frozenset(InformationCategory(c) for c in clean["categories"]["categories"]),
        team=tuple(team),
        price_required_this_phase={"yes": True, "no": False}.get(b["price_required"]),
    )


def build_parties(state: dict[str, Any]) -> tuple[list[PrimeEntry], JvEntry | None]:
    """The parties screen's rows (none for a Prime bid)."""
    screen = bound(state, PARTIES, "") if has_parties(state) else None
    if screen is None or not screen.is_valid():
        return [], None
    entries: tuple[list[PrimeEntry], JvEntry | None] = screen.entries()
    return entries


COPY = "copy"  # B84c: {"version": <version_id>, "groups": [...]} (7.3c)


def _plain(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def _team_initial(answers: CopyAnswers) -> dict[str, Any]:
    initial: dict[str, Any] = dict.fromkeys(_TEAM_FIELDS, "")
    members: list[str] = []
    for a in answers.team:
        slot = next((n for n, d in _TEAM_FIELDS.items() if d == a.designation), None)
        if slot is not None and not initial[slot]:
            initial[slot] = a.person
        elif a.person not in members:
            # TODO(design): 7.3c "bid designations": the wizard asks only for the three
            # slots above; a person with another designation joins as a team member.
            members.append(a.person)
    initial["members"] = members
    return initial


def copy_initial(answers: CopyAnswers, screen: str) -> dict[str, Any] | None:
    """A screen's starting values from the past bid (7.3c), or None when the group that
    holds them was not ticked. Phase, due date, bid number, project and name are asked
    anew (B84a). The person confirms the screen with Next or Start bid."""
    if "basics" in answers.groups and screen == "basics":
        role = answers.role.value if answers.role else ""
        return {
            "owner_agency": answers.owner_agency,
            "business_unit": answers.business_unit,
            "location": answers.location,
            "role": role,
        }
    if screen == "routing" and answers.routing is not None:
        return {f: _plain(getattr(answers.routing, f)) for f in RoutingForm.base_fields}
    if "basics" in answers.groups and screen == "categories":
        chosen = sorted(c.value for c in answers.categories)
        return {"categories": chosen, "none_apply": not chosen}
    if "team" in answers.groups and screen == "team":
        return _team_initial(answers)
    return None


def copy_parties(
    answers: CopyAnswers,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """The parties screen's starting rows: the past bid's primes, or its JV detail and
    partners (7.3c "the primes or partners")."""
    if answers.jv is None:
        return None, [
            {"prime_name": p.prime_name, "scope_offered": p.scope_offered} for p in answers.primes
        ]
    j = answers.jv
    main = {
        "jv_legal_name": j.jv_legal_name,
        "jv_registration": j.jv_registration,
        "managing_partner": j.managing_partner,
        "signing_partner": j.signing_partner,
    }
    rows = [
        {
            "partner": p.partner,
            "share": p.share_pct,
            "work_split": p.work_split,
            "risk_split": p.risk_split,
            "registration_verified": p.registration_verified,
        }
        for p in j.partners
    ]
    return main, rows
