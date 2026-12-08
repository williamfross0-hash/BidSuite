"""Service catalog and cleaning trials (design 7.11 steps 3 and 5, 1A; B33a).

- seed_catalog(example_pack=): the 7.11 step 3 services as catalog steps, loaded only with
  the 1A example pack and marked example (EXAMPLE). No rates or durations (7.11). Seeding
  again adds nothing.
- catalog(): every step, by name. step_lists(step): its (Process, Test) list values, which a
  T5-S line takes as columns J and K.
- record_trial(bid, trial, by=) -> TR-<NNNN>; update_trial(bid, trial_id, results=,
  process_proven=, by=); trials(bid). A line links a trial in column AD (lines._check).

TODO(design): 7.11 step 3 "skids" has no Process or Test list value (7.4b Lists): its step
carries neither, so a line that uses it leaves J and K blank.
TODO(design): 7.11 step 5 gives no trial ID format, no result fields and no rule for
changing results: TR-<NNNN> per quote; results and the process proven are text, Unknown
("") until recorded, and may be changed by the bid team (change-logged, never deleted).
"""

import re

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.servicequote.contracts import Process, QuoteRefused, TestType, TrialInputs
from app.servicequote.lines import quote_of, require_team
from app.servicequote.models import CatalogStep, CleaningTrial

P, T = Process, TestType
# 7.11 step 3, in the order the design lists them: (name, Process, Test).
EXAMPLE_STEPS: tuple[tuple[str, Process | None, TestType | None], ...] = (
    ("Critical cleaning", P.CRITICAL_CLEAN, None),
    ("Oxygen cleaning", P.OXYGEN_CLEAN, None),
    ("Ultrasonic cleaning", P.ULTRASONIC_CLEAN, None),
    ("Passivation", P.PASSIVATION, None),
    ("Field cleaning", P.FIELD_CLEAN, None),
    ("AM part cleaning", P.AM_PART_CLEAN, None),
    ("Hydrostatic testing", None, T.HYDROSTATIC),
    ("Pneumatic testing", None, T.PNEUMATIC),
    ("Cryogenic/coldshock testing", None, T.CRYOGENIC_COLDSHOCK),
    ("Bubble point testing", None, T.BUBBLE_POINT),
    ("Relief valve recertification", None, T.VALVE_RECERTIFICATION),
    ("Blast and paint", P.BLAST_AND_PAINT, None),
    ("Welding", P.WELDING, None),
    ("Fabrication and assembly", P.FABRICATION, None),
    ("Skids", None, None),
)
_TRIAL = re.compile(r"^TR-(\d{4})$")


def seed_catalog(*, example_pack: bool) -> int:
    """Add the example steps (example pack only); return the number added."""
    if not example_pack:
        return 0
    added = 0
    with transaction.atomic(), audit_context(source="install"):
        for name, process, test in EXAMPLE_STEPS:
            _, created = CatalogStep.objects.get_or_create(
                name=name,
                defaults={
                    "process": process.value if process else "",
                    "test_type": test.value if test else "",
                    "example": True,
                },
            )
            added += created
    return added


def catalog() -> list[CatalogStep]:
    return list(CatalogStep.objects.order_by("name"))


def step_lists(step: CatalogStep) -> tuple[str, str]:
    return step.process, step.test_type


def trials(bid: Bid) -> list[CleaningTrial]:
    return list(CleaningTrial.objects.filter(quote_id=bid.bid_id).order_by("trial_id"))


@transaction.atomic
def record_trial(bid: Bid, trial: TrialInputs, *, by: User) -> str:
    """A new trial on the quote: the parts are required."""
    quote = quote_of(bid)
    require_team(bid, by)
    if not trial.parts.strip():
        raise QuoteRefused("the parts trialled are required (7.11 step 5)")
    used = [int(m.group(1)) for t in trials(bid) if (m := _TRIAL.match(t.trial_id))]
    trial_id = f"TR-{max(used, default=0) + 1:04d}"
    with audit_context(person=str(by.pk), source="user"):
        CleaningTrial.objects.create(
            quote=quote,
            trial_id=trial_id,
            parts=trial.parts.strip(),
            results=trial.results,
            process_proven=trial.process_proven,
            created_by=by,
        )
    return trial_id


@transaction.atomic
def update_trial(
    bid: Bid, trial_id: str, *, results: str, process_proven: str, by: User
) -> CleaningTrial:
    """Record a trial's results and the process it proves."""
    require_team(bid, by)
    row = CleaningTrial.objects.filter(quote_id=bid.bid_id, trial_id=trial_id).first()
    if row is None:
        raise QuoteRefused(f"{trial_id} is not a trial of this quote")
    with audit_context(person=str(by.pk), source="user"):
        row.results = results
        row.process_proven = process_proven
        row.updated_by = by
        row.save()
    return row
