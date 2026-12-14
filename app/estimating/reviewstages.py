"""Proposal review stages (design 7.14, block B72a).

"An optional company setting lists named proposal reviews (none by default). Each stage, when
set, sits before step 7 or step 8 and is an approval record by someone other than the
preparer; its findings go to T8 or T9."

- add_stage() / retire_stage(): an Administrator sets the company's stages (none by default).
- stages(step=None): the stages in effect (not retired).
- approve(): a bid-team member who is not the preparer records a stage's approval on the bid's
  latest version, naming the T8 RFI and T9 risk IDs where any findings were entered.
- missing(bid, step): the stages before that step with no approval on the latest version; a
  guard on steps 7 and 8 (acceptance.register_guard) holds the step while any is missing.
  With no stage set, nothing is added.

TODO(design): 7.14 calls the list "an optional company setting"; the 4D.3 Defaults page is in
app/core (outside this block), so the stages are kept in proposal_review_stage and only an
Administrator changes them (no second-person approval: it is not a Protected setting).
TODO(design): 7.14 does not define "the preparer": taken as the person who started the bid
(bid.created_by), as step 7's Second Reviewer rule does (B17a/B18a). 7.14 names no reviewer
designation: any bid-team member other than the preparer.
TODO(design): 7.14 does not say what happens to a review when a new version is made: approvals
are never copied (G-11), so each version needs its own stage approvals. A stage added while a
bid is open applies to that bid's later acceptances.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import date

from django.db import transaction
from django.utils import timezone

from app.core.access import is_administrator
from app.core.audit import audit_context
from app.core.models import BidFile, User
from app.estimating import acceptance, release
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    REVIEW_STAGE_STEPS,
    Bid,
    BidTeamMember,
    ProposalReview,
    ReviewStage,
    Rfi,
    Risk,
)

GATE_ID = "Review stage"
SOURCE = "Proposal review stage (7.14)"


class StageRefused(Exception):
    """The setting change is refused; the message says why."""


def add_stage(user: User, name: str, before_step: int) -> ReviewStage:
    """An Administrator adds a named review before step 7 or step 8."""
    if not is_administrator(user):
        raise StageRefused("Only an Administrator sets the proposal review stages.")
    if not name.strip():
        raise StageRefused("Name the review stage.")
    if before_step not in REVIEW_STAGE_STEPS:
        raise StageRefused("A review stage sits before step 7 or step 8.")
    if ReviewStage.objects.filter(name=name.strip(), retired_at=None).exists():
        raise StageRefused("A stage with this name is already in effect.")
    with transaction.atomic(), audit_context(person=str(user.pk), source="user", reason=SOURCE):
        return ReviewStage.objects.create(
            name=name.strip(), before_step=before_step, created_by=user
        )


def retire_stage(user: User, stage_id: uuid.UUID | str) -> ReviewStage:
    """An Administrator retires a stage (kept, never deleted)."""
    if not is_administrator(user):
        raise StageRefused("Only an Administrator sets the proposal review stages.")
    row = ReviewStage.objects.filter(pk=stage_id, retired_at=None).first()
    if row is None:
        raise StageRefused("Not a review stage in effect.")
    row.retired_at, row.updated_by = timezone.now(), user
    with transaction.atomic(), audit_context(person=str(user.pk), source="user", reason=SOURCE):
        row.save()
    return row


def stages(step: int | None = None) -> list[ReviewStage]:
    """The stages in effect, optionally only those before one step."""
    rows = ReviewStage.objects.filter(retired_at=None).order_by("before_step", "name")
    return list(rows if step is None else rows.filter(before_step=step))


def _known(bid: Bid, ids: Iterable[str], model: type[Rfi] | type[Risk], key: str,
           errors: dict[str, str], field: str) -> list[str]:  # fmt: skip
    kept = sorted({i.strip() for i in ids if i.strip()})
    found = set(model.objects.filter(bid=bid, **{f"{key}__in": kept}).values_list(key, flat=True))
    unknown = [i for i in kept if i not in found]
    if unknown:
        errors[field] = "not on this bid: " + ", ".join(unknown)
    return kept


def approve(
    bid: Bid,
    stage_id: uuid.UUID | str,
    *,
    by: User,
    findings: str = "",
    rfi_ids: Iterable[str] = (),
    risk_ids: Iterable[str] = (),
    evidence_id: int | str | None = None,
    on: date | None = None,
) -> ProposalReview:
    """Record one stage's approval on the latest version by a bid-team member other than the
    preparer. Findings are entered in T8 or T9 first and named here by their IDs."""
    errors: dict[str, str] = {}
    if by.pk not in {u.pk for u in team_people(bid)}:
        errors[""] = "only the bid team records a proposal review"
    elif by.pk == bid.created_by_id:
        errors[""] = "the reviewer cannot be the preparer (7.14)"
    stage = ReviewStage.objects.filter(pk=stage_id, retired_at=None).first()
    if stage is None:
        errors["stage_id"] = "not a review stage in effect"
    rfis = _known(bid, rfi_ids, Rfi, "rfi_id", errors, "rfi_ids")
    risks = _known(bid, risk_ids, Risk, "risk_id", errors, "risk_ids")
    if findings.strip() and not (rfis or risks):
        errors["findings"] = "findings go to T8 or T9: name the RFI or risk IDs"
    evidence = None
    if evidence_id not in (None, ""):
        evidence = BidFile.objects.filter(pk=evidence_id, bid_ref=str(bid.bid_id)).first()
        if evidence is None:
            errors["evidence_id"] = "not a file of this bid"
    version = release.latest_version(bid)
    if version is None:
        errors[""] = "the bid has no version"
    if errors or stage is None or version is None:
        raise GridInputError(errors)
    designations = BidTeamMember.objects.filter(bid=bid, user=by).values_list(
        "designation", flat=True
    )
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=SOURCE):
        return ProposalReview.objects.create(
            bid=bid, version=version, stage=stage, reviewer=by,
            designation=", ".join(sorted(d for d in designations if d)),
            on=on or timezone.localdate(), findings=findings.strip(), rfi_ids=rfis,
            risk_ids=risks, evidence=evidence, created_by=by,
        )  # fmt: skip


def missing(bid: Bid, step: int) -> list[str]:
    """The stages before `step` with no approval on the bid's latest version."""
    wanted = stages(step)
    if not wanted:
        return []
    version = release.latest_version(bid)
    done = set(
        ProposalReview.objects.filter(bid=bid, version=version)
        .exclude(reviewer_id=bid.created_by_id)
        .values_list("stage_id", flat=True)
    )
    return [f"{s.name} not approved" for s in wanted if s.stage_id not in done]


def _guard(step: int) -> acceptance.Guard:
    return lambda bid: missing(bid, step)


def load() -> None:
    for step in REVIEW_STAGE_STEPS:
        acceptance.register_guard(step, GATE_ID, _guard(step))
