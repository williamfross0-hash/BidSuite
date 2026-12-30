"""Takeoff intake (design 8.1 step 1, 8.3b; B67a).

One intake per bid: the nine intake questions (Takeoff §1, as 8.1 step 1 names them), the
units (Imperial or Metric), scope included and excluded, the scale-check tolerance, the
cost-code system and the quote packages with their Item ID prefixes. The waste-factor table
is app.takeoff.waste. The pages are B67b's.

- use_defaults_for_the_rest() answers each unanswered question that has a company default
  (app.core.intakedefaults) and writes the default to the takeoff Assumptions with source
  "company default" (8.3b, 4D.2). A question with no default stays blank.
- complete() is refused while a question has neither an answer nor a written default
  (8.1 "blocks completion", AT-T11), and while the company cost-code system is still the
  assumed default (4D.3 "Required before takeoff intake"; B15e require_cost_code_system).
- The bid's tolerance starts as the company tolerance (Unknown until the company sets one,
  8.3b) and is entered per bid. scale_check_input() builds the B34 check from the bid's units
  and tolerance, so a metric bid checks a written value in m or mm (AT-T13).

TODO(design): the nine question labels are 8.1 step 1's topics; Takeoff §1's own wording and
which bid-record fields carry over into which question ("Answers already in the bid record
are carried over") are not settled here (B67b, with the page).
TODO(design): changing the units once a sheet of the bid has a scale check is refused
(measurements already taken would mix units); 8.1 does not say.
TODO(design): 6.2 "The package prefix comes from the cost-code system": built as a prefix of
1-8 of A-Z 0-9 (B15b rule) entered with an optional cost code from the company list.
"""

from collections.abc import Sequence
from dataclasses import replace

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from app.core import intakedefaults
from app.core.companysettings import SettingRefused
from app.core.costcodes import normalise, require_cost_code, require_cost_code_system
from app.core.models import User
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import customcolumns, toolsets
from app.takeoff.contracts import Point, ScaleCheckInput
from app.takeoff.models import (
    FEET_INCHES,
    LENGTH_DISPLAYS,
    UNIT_SYSTEMS,
    IntakeAnswer,
    QuotePackage,
    ScaleCheck,
    TakeoffAssumption,
    TakeoffIntake,
)

QUESTIONS: tuple[tuple[str, str], ...] = (
    ("scope", "Scope"),
    ("role", "Bidding role"),
    ("basics", "Project basics"),
    ("units_standard", "Units and standard"),
    ("waste_rounding", "Waste and rounding"),
    ("specifications", "Specifications"),
    ("alternates", "Alternates, allowances and owner-furnished items"),
    ("detail_level", "Detail level"),
    ("output", "Output preferences"),
)  # 8.1 step 1, in its order
KEYS = frozenset(k for k, _ in QUESTIONS)
LABELS = dict(QUESTIONS)
COMPANY_DEFAULT = "company default"  # 8.3b source


class IntakeRefused(ValueError):
    """An intake action cannot be done; the message says why."""


def intake_of(bid: Bid) -> TakeoffIntake:
    found = TakeoffIntake.objects.filter(bid=bid).first()
    if found is None:
        raise IntakeRefused("the takeoff intake has not been opened for this bid (8.1 step 1)")
    return found


@transaction.atomic
def open_intake(bid: Bid, *, units: str, by: User) -> TakeoffIntake:
    """Open the bid's intake with its units; the tolerance starts as the company's (8.3b)."""
    if units not in UNIT_SYSTEMS:
        raise IntakeRefused(f"units must be one of: {', '.join(UNIT_SYSTEMS)}")
    if TakeoffIntake.objects.filter(bid=bid).exists():
        raise IntakeRefused("the takeoff intake is already open for this bid")
    row = TakeoffIntake(bid=bid, units=units, created_by=by)
    company = intakedefaults.scale_tolerance()
    if company.value is not None:
        company = replace(company, source_ref=COMPANY_DEFAULT)
    setattr(row, "tolerance", company)  # noqa: B010
    row.save()
    return row


@transaction.atomic
def change_intake(
    bid: Bid,
    *,
    by: User,
    units: str | None = None,
    scope_included: str | None = None,
    scope_excluded: str | None = None,
    tolerance: Tracked | None = None,
    length_display: str | None = None,
) -> TakeoffIntake:
    """Change the page fields (change-logged). tolerance is a fraction above 0 and below 1."""
    row = intake_of(bid)
    if units is not None and units != row.units:
        if units not in UNIT_SYSTEMS:
            raise IntakeRefused(f"units must be one of: {', '.join(UNIT_SYSTEMS)}")
        if ScaleCheck.objects.filter(sheet__bid=bid).exists():
            raise IntakeRefused("the units cannot change once a sheet has a scale check")
        row.units = units
    if length_display is not None:
        if length_display not in LENGTH_DISPLAYS:
            raise IntakeRefused(f"show lengths as one of: {', '.join(LENGTH_DISPLAYS)}")
        row.length_display = length_display
    if scope_included is not None:
        row.scope_included = scope_included.strip()
    if scope_excluded is not None:
        row.scope_excluded = scope_excluded.strip()
    if tolerance is not None:
        if tolerance.value is not None and not 0 < tolerance.value < 1:
            raise IntakeRefused("the scale-check tolerance must be above 0% and below 100%")
        setattr(row, "tolerance", tolerance)  # noqa: B010
    row.updated_by = by
    row.save()
    return row


def in_feet_and_inches(bid: Bid) -> bool:
    """8.9.1: show lengths on the drawing in feet and inches (Imperial bids only)."""
    row = TakeoffIntake.objects.filter(bid=bid).first()
    return row is not None and row.units == "Imperial" and row.length_display == FEET_INCHES


def is_metric(bid: Bid) -> bool:
    return intake_of(bid).units == "Metric"


def answers(bid: Bid) -> dict[str, IntakeAnswer]:
    return {a.question: a for a in IntakeAnswer.objects.filter(bid=bid)}


@transaction.atomic
def answer(bid: Bid, question: str, text: str, *, by: User) -> IntakeAnswer:
    """Answer (or change the answer to) one intake question for this bid."""
    if question not in KEYS:
        raise IntakeRefused(f"not an intake question: {question}")
    if not text.strip():
        raise IntakeRefused(f"{LABELS[question]}: an answer is required")
    intake_of(bid)
    row = IntakeAnswer.objects.filter(bid=bid, question=question).first()
    if row is None:
        row = IntakeAnswer(bid=bid, question=question, created_by=by)
    row.answer, row.source, row.updated_by = text.strip(), "Bid", by
    row.save()
    return row


def add_assumption(bid: Bid, *, topic: str, text: str, source: str, by: User) -> TakeoffAssumption:
    last = TakeoffAssumption.objects.filter(bid=bid).aggregate(n=Max("number"))["n"] or 0
    return TakeoffAssumption.objects.create(
        bid=bid, number=last + 1, topic=topic, text=text, source=source, created_by=by
    )


@transaction.atomic
def use_defaults_for_the_rest(bid: Bid, *, by: User) -> list[IntakeAnswer]:
    """8.1 "Use defaults for the rest": each unanswered question with a company default is
    answered with it, and the default is written to Assumptions (source "company default")."""
    intake_of(bid)
    done, defaults, written = answers(bid), intakedefaults.answers(), []
    for key, label in QUESTIONS:
        if key in done or key not in defaults:
            continue
        written.append(
            IntakeAnswer.objects.create(
                bid=bid, question=key, answer=defaults[key], source=COMPANY_DEFAULT, created_by=by
            )
        )
        add_assumption(bid, topic=label, text=defaults[key], source=COMPANY_DEFAULT, by=by)
    return written


def unanswered(bid: Bid) -> list[str]:
    """The labels of the questions with neither an answer nor a written default."""
    done = answers(bid)
    return [label for key, label in QUESTIONS if key not in done]


@transaction.atomic
def complete(bid: Bid, *, by: User) -> TakeoffIntake:
    """Complete the intake (8.1 step 1). Refused while a question is blank (AT-T11) or while
    no company cost-code system is saved (4D.3)."""
    row = intake_of(bid)
    if row.completed_at is not None:
        raise IntakeRefused("the takeoff intake is already complete")
    if blank := unanswered(bid):
        raise IntakeRefused(f"intake cannot be completed; unanswered: {', '.join(blank)}")
    try:
        state = require_cost_code_system()
    except SettingRefused as e:
        raise IntakeRefused(str(e)) from None
    row.cost_code_version = state.version
    row.completed_at, row.completed_by, row.updated_by = timezone.now(), by, by
    row.save()
    toolsets.copy_to_bid(bid, by=by)  # 8.9.3: the bid's own copy of the company's tool sets
    customcolumns.copy_to_bid(bid, by=by)  # 8.9.4: and of its takeoff columns
    return row


@transaction.atomic
def add_package(
    bid: Bid,
    *,
    prefix: str,
    scope_description: str,
    by: User,
    cost_code: str = "",
    inclusions: str = "",
    exclusions: str = "",
) -> QuotePackage:
    """Add a quote package with its Item ID prefix (8.1 step 1, 6.2). A cost code, when
    given, must be in the company list in effect (B15e)."""
    intake_of(bid)
    prefix = prefix.strip().rstrip("-").upper()
    if not scope_description.strip():
        raise IntakeRefused("a scope description is required")
    if cost_code.strip():
        try:
            cost_code = require_cost_code(cost_code).code
        except SettingRefused as e:
            raise IntakeRefused(str(e)) from None
    row = QuotePackage(
        bid=bid,
        prefix=prefix,
        cost_code=normalise(cost_code) if cost_code else "",
        scope_description=scope_description.strip(),
        inclusions=inclusions.strip(),
        exclusions=exclusions.strip(),
        created_by=by,
    )
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:
        raise IntakeRefused(
            f"prefix {prefix!r}: 1 to 8 of A-Z and 0-9, unique on the bid"
        ) from None
    return row


def packages(bid: Bid) -> list[QuotePackage]:
    return list(QuotePackage.objects.filter(bid=bid).order_by("prefix"))


def scale_check_input(
    bid: Bid, ends: Sequence[Point], *, stated_scale: str, written_value: str
) -> ScaleCheckInput:
    """The B34 scale check input with the bid's units and tolerance (8.1 steps 1 and 4)."""
    row = intake_of(bid)
    if len(ends) != 2:
        raise IntakeRefused("pick the two ends of a written dimension")
    tolerance: Tracked = getattr(row, "tolerance")  # noqa: B009
    if tolerance.value is None or tolerance.marker is Marker.NOT_APPLICABLE:
        raise IntakeRefused("enter the bid's scale-check tolerance on the intake page (8.3b)")
    return ScaleCheckInput(
        first=ends[0],
        second=ends[1],
        stated_scale=stated_scale,
        written_value=written_value,
        metric=row.units == "Metric",
        tolerance=tolerance,
    )
