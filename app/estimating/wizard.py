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
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.utils.datastructures import MultiValueDict

from app.core.companysettings import business_unit_choices
from app.core.contracts import Designation, Role
from app.core.models import CompanyRole, DesignationGrant, User
from app.core.roledefaults import role_default
from app.estimating.bids import derive_bid_type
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
from app.rules.categories import InformationCategory

SESSION_KEY = "b17b_bid_start"


def _choices(enum: Any) -> list[tuple[str, str]]:
    return [(e.value, e.value) for e in enum]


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
            ("default", "Use the rule (no for QualificationsOnly and Phase1)"),
            ("yes", "Yes"),
            ("no", "No"),
        ],
    )
    due_date = forms.DateField(label="Due date", widget=forms.DateInput(attrs={"type": "date"}))
    due_time = forms.TimeField(label="Due time", widget=forms.TimeInput(attrs={"type": "time"}))
    due_tz = forms.CharField(
        label="Time zone of the due time", help_text="For example America/New_York"
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        cast(forms.ChoiceField, self.fields["business_unit"]).choices = business_unit_choices()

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
        label="Q3. How is the job ordered?",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    q4_payment = forms.CharField(
        label="Q4. How is the company paid?",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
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


def keep(state: dict[str, Any], screen: str, post: Any) -> None:
    state[screen] = {k: post.getlist(k) for k in post if k != "csrfmiddlewaretoken"}


def bound(state: dict[str, Any], screen: str, preparer: str) -> forms.Form | None:
    data = saved(state, screen)
    if data is None:
        return None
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
    for screen in SCREENS:
        form = bound(state, screen, preparer)
        if form is None or not form.is_valid():
            return screen
    return None


def build_start(state: dict[str, Any], preparer: str) -> BidStart:
    """The BidStart for start_bid(); every screen must be valid (first_missing() None)."""
    clean = {
        s: f.cleaned_data for s in SCREENS if (f := bound(state, s, preparer)) and f.is_valid()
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
