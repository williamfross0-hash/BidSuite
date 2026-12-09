"""State certifications, participation goals and release check 18 (block B51b; design
7.4h, AT-ST2).

7.4h "A state_certification record per bid holds the type, form, statute citation, signer
and evidence file. Forms are added through the form mapper (4C)." "Where the solicitation
sets DBE, MBE, WBE or similar goals, the bid records the goal, each listed firm with its
certification evidence and committed amount, and a good-faith-effort record when
commitments fall short of the goal." "Release check 18 (extension): required state and
local certifications are signed, and participation goals are met or good-faith efforts are
documented. Not applicable, with a reason, when the solicitation has none."

check18() is the automatic part of T12 check 18 (B25a release.register_automatic): anything
but Passed refuses a Pass and fails the check. The T12 row's own N/A (with its reason) still
covers a solicitation with none of these records.

Build choices (B51b plan, standing approval 2026-12-09), each TODO(design):
- The records are per bid (they come from the solicitation), like the B51a checklist; a
  new bid version keeps them. Who records them is not stated: the bid team.
- Every state_certification row is a required one (7.4h gives no "required" flag). It is
  signed when signer (the name as signed; 7.4h names no designation) and the signed
  evidence file are both set. The form, when named, is a published form-mapper form.
- A goal is a Tracked amount with the solicitation's wording beside it (7.4h does not say
  percentage or amount). A firm needs its certification evidence file to be listed.
- Commitments are compared with total(); an Unknown goal or commitment leaves check 18
  Not verified (Unknown never becomes zero). A goal recorded Not applicable is refused.
- Subcontractor affidavits "kept by the contractor for the contract's life (carried to
  9.7)" are purchasing's (9.7), not built here.
"""

from __future__ import annotations

import uuid

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import BidFile, User
from app.estimating import release
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    Bid,
    GoodFaithEffort,
    ParticipationFirm,
    ParticipationGoal,
    ReleaseCheck,
    StateCertification,
)
from app.forms.models import MappedForm
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

CHECK_ID = "18"


def _team(bid: Bid, by: User) -> None:
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team records 7.4h certifications and goals"})


def _file(
    bid: Bid, file_id: int | str | None, field: str, errors: dict[str, str]
) -> BidFile | None:
    if file_id in (None, ""):
        return None
    found = BidFile.objects.filter(pk=file_id, bid_ref=str(bid.bid_id)).first()
    if found is None:
        errors[field] = "not a file of this bid"
    return found


def _amount(value: Tracked | None, field: str, errors: dict[str, str]) -> Tracked:
    if value is None:
        return Tracked.unknown(f"{field} not entered")
    if value.marker is Marker.NOT_APPLICABLE:
        errors[field] = "an amount, Known zero with a reason, or Unknown (not Not applicable)"
    return value


def _save(row: StateCertification | ParticipationGoal | ParticipationFirm | GoodFaithEffort,
          by: User, reason: str) -> None:  # fmt: skip
    row.updated_by = by
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        row.save()


def record_certification(
    bid: Bid,
    *,
    by: User,
    cert_type: str,
    record_id: uuid.UUID | str | None = None,
    form_id: str = "",
    statute_citation: str = "",
    signer: str = "",
    evidence_id: int | str | None = None,
) -> StateCertification:
    """Add (record_id None) or update one state_certification of the bid."""
    _team(bid, by)
    errors: dict[str, str] = {}
    if not cert_type.strip():
        errors["cert_type"] = "the certification type is required"
    form = None
    if form_id.strip():
        form = MappedForm.objects.filter(pk=form_id.strip(), published_at__isnull=False).first()
        if form is None:
            errors["form_id"] = "not a published form-mapper form (4C)"
    evidence = _file(bid, evidence_id, "evidence_id", errors)
    row = (
        StateCertification(bid=bid, created_by=by)
        if record_id is None
        else StateCertification.objects.filter(bid=bid, pk=record_id).first()
    )
    if row is None:
        errors["record_id"] = "no such certification on this bid"
    if errors or row is None:
        raise GridInputError(errors)
    row.cert_type, row.form = cert_type.strip(), form
    row.statute_citation, row.signer = statute_citation.strip(), signer.strip()
    row.evidence = evidence
    _save(row, by, "7.4h state certification")
    return row


def record_goal(
    bid: Bid,
    *,
    by: User,
    program: str,
    goal: Tracked | None,
    goal_text: str = "",
    record_id: uuid.UUID | str | None = None,
) -> ParticipationGoal:
    """Add or update one participation goal (DBE, MBE, WBE or similar)."""
    _team(bid, by)
    errors: dict[str, str] = {}
    if not program.strip():
        errors["program"] = "the program (for example DBE, MBE or WBE) is required"
    amount = _amount(goal, "goal", errors)
    row = (
        ParticipationGoal(bid=bid, created_by=by)
        if record_id is None
        else ParticipationGoal.objects.filter(bid=bid, pk=record_id).first()
    )
    if row is None:
        errors["record_id"] = "no such goal on this bid"
    if errors or row is None:
        raise GridInputError(errors)
    row.program, row.goal_text = program.strip(), goal_text.strip()
    setattr(row, "goal", amount)  # noqa: B010 (TrackedField property)
    _save(row, by, "7.4h participation goal")
    return row


def _goal(bid: Bid, goal_id: uuid.UUID | str) -> ParticipationGoal:
    goal = ParticipationGoal.objects.filter(bid=bid, pk=goal_id).first()
    if goal is None:
        raise GridInputError({"goal": "no such goal on this bid"})
    return goal


def list_firm(
    bid: Bid,
    goal_id: uuid.UUID | str,
    *,
    by: User,
    firm_name: str,
    evidence_id: int | str | None,
    committed: Tracked | None,
    record_id: uuid.UUID | str | None = None,
) -> ParticipationFirm:
    """Add or update one listed firm with its certification evidence and committed amount."""
    _team(bid, by)
    goal = _goal(bid, goal_id)
    errors: dict[str, str] = {}
    if not firm_name.strip():
        errors["firm_name"] = "the firm's name is required"
    evidence = _file(bid, evidence_id, "evidence_id", errors)
    if evidence is None:
        errors.setdefault("evidence_id", "the firm's certification evidence file (7.4h)")
    amount = _amount(committed, "committed", errors)
    row = (
        ParticipationFirm(bid=bid, goal=goal, created_by=by)
        if record_id is None
        else ParticipationFirm.objects.filter(bid=bid, goal=goal, pk=record_id).first()
    )
    if row is None:
        errors["record_id"] = "no such firm on this goal"
    if errors or row is None or evidence is None:
        raise GridInputError(errors)
    row.firm_name, row.evidence = firm_name.strip(), evidence
    setattr(row, "committed", amount)  # noqa: B010 (TrackedField property)
    _save(row, by, "7.4h listed firm")
    return row


def record_good_faith(
    bid: Bid, goal_id: uuid.UUID | str, *, by: User, description: str, evidence_id: int | str | None
) -> GoodFaithEffort:
    """Add a good-faith-effort record for a goal (documented: a description and a file)."""
    _team(bid, by)
    goal = _goal(bid, goal_id)
    errors: dict[str, str] = {}
    if not description.strip():
        errors["description"] = "describe the good-faith efforts"
    evidence = _file(bid, evidence_id, "evidence_id", errors)
    if evidence is None:
        errors.setdefault("evidence_id", "the good-faith-effort documentation file")
    if errors or evidence is None:
        raise GridInputError(errors)
    row = GoodFaithEffort(
        bid=bid, goal=goal, description=description.strip(), evidence=evidence, created_by=by
    )
    _save(row, by, "7.4h good-faith effort")
    return row


def committed(goal: ParticipationGoal) -> Tracked:
    """The goal's committed total (Unknown while any listed firm's amount is Unknown)."""
    return total(getattr(f, "committed") for f in goal.firms.all()).as_tracked()  # noqa: B009


def goal_status(goal: ParticipationGoal) -> tuple[Outcome, str]:
    """(Passed, "") when met or good-faith efforts are documented; else why not."""
    name = f"{goal.program} goal"
    if goal.efforts.exists():
        return Outcome.PASSED, ""
    target: Tracked = getattr(goal, "goal")  # noqa: B009
    have = committed(goal)
    met = have.ge(target) if have.marker is not Marker.NOT_APPLICABLE else None
    if met is None:
        return Outcome.NOT_VERIFIED, f"{name}: goal or commitments Unknown (7.4h)"
    if not met:
        have_c, goal_c = have.to_cents().value, target.to_cents().value
        return (
            Outcome.FAILED,
            f"{name}: commitments {have_c} below the goal {goal_c} with no good-faith-effort "
            "record (7.4h)",
        )
    return Outcome.PASSED, ""


def unsigned(bid: Bid) -> list[str]:
    return [
        f"state certification {c.cert_type} is not signed (signer and signed evidence file)"
        for c in StateCertification.objects.filter(bid=bid).order_by("created_at")
        if not c.signer or c.evidence_id is None
    ]


def _has_records(bid: Bid) -> bool:
    return (
        StateCertification.objects.filter(bid=bid).exists()
        or ParticipationGoal.objects.filter(bid=bid).exists()
    )


def check18(bid: Bid) -> TestResult:
    """Automatic part of release check 18 (AT-ST2)."""
    version = release.latest_version(bid)
    marked_na = ReleaseCheck.objects.filter(
        bid=bid, version=version, check_id=CHECK_ID, result="N/A"
    ).exists()
    if marked_na:
        if _has_records(bid):
            return TestResult(
                Outcome.FAILED,
                ("the bid has state certifications or participation goals: check 18 applies",),
            )
        return TestResult.passed()
    failed = unsigned(bid)
    unverified: list[str] = []
    for goal in ParticipationGoal.objects.filter(bid=bid).order_by("created_at"):
        outcome, why = goal_status(goal)
        if outcome is Outcome.FAILED:
            failed.append(why)
        elif outcome is Outcome.NOT_VERIFIED:
            unverified.append(why)
    if failed:
        return TestResult(Outcome.FAILED, tuple(failed + unverified))
    if unverified:
        return TestResult(Outcome.NOT_VERIFIED, tuple(unverified))
    return TestResult.passed()


def load() -> None:
    """Called by apps.py: the automatic part of release check 18."""
    release.register_automatic(CHECK_ID, check18)
