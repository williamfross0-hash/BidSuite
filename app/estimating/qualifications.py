"""Qualifications-only bids and gate G-3 (block B61a; design 7.3a, 4D.5 G-3).

7.3a.2: procurement_phase Prequalification, QualificationsOnly or Phase1 makes the bid
version a qualifications-only version (evaluation.qualifications_only). On it:
- the Bid Coordinator confirms price_required against the solicitation at step 2, citing a
  T1 row (confirm_price_required; step 2 guard, AT-Q4);
- price items cannot enter the package index (migration 0030 trigger; AT-Q2, AT-C3);
- every evaluation factor is mapped to a response and evidence, and no claim lacks
  evidence (G-3 gate, release check 14; AT-Q3);
- step 7 is replaced by the qualifications review: the Second Reviewer, not the preparer,
  checks each claim's evidence and the factor map; no Pricing Approver approval
  (qualifications_review);
- steps 4–6 are not required for READY, and draft pricing does not block it (AT-Q1).

Build choices (B61a plan, standing approval 2026-12-03), each TODO(design):
- 7.3a.2 "must confirm that value ... at step 2": enforced where the latest version is
  qualifications-only or does not require a price; other bids are unchanged.
- 7.3a.3 "the Second Reviewer (not the preparer)": the preparer is whoever created or last
  updated a factor or claim of the version.
- 7.3a.4 "Factor map complete" with no factor recorded: Unknown, so it holds.
- 7.3a.6 evidence: a claim has evidence when evidence_attachment_id names a current file
  of the bid; evidence_source is the citation text. Attaching new evidence clears the
  review.
- 7.3a.4 check 14 on a priced version with no qualification claim: the T12 row decides.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import acceptance, evaluation, release, steps
from app.estimating.acceptance import TestResult
from app.estimating.models import (
    CLAIM_TYPES,
    ApprovalAction,
    Bid,
    BidTeamMember,
    BidVersion,
    ComplianceReq,
    EvaluationFactor,
    PackageItem,
    QualificationClaim,
    StepApproval,
    StepState,
)
from app.estimating.transitions import file_of
from app.rules.approvals import ApprovalRecord
from app.rules.contracts import Marker

GATE_ID = "G-3"
CLAIMS_CHECK = "14"  # T12 seed check 14 (7.3a.4, Product 4 WT-2)
REVIEW_STEP = 7
NOT_CONFIRMED = (
    "price required this phase is not confirmed by a T1 row citing where the solicitation "
    "says what this phase requests (7.3a.2)"
)


class QualificationRefused(Exception):
    """A qualifications-only rule refused the action (the reason is in words)."""


def latest_version(bid: Bid) -> BidVersion:
    version = bid.versions.order_by("-seq").first()
    if version is None:
        raise QualificationRefused("the bid has no version")
    return version


def _team(bid: Bid, by: User) -> None:
    if by.pk != bid.created_by_id and not BidTeamMember.objects.filter(bid=bid, user=by).exists():
        raise QualificationRefused("only the bid team records qualification content")


def confirm_price_required(bid: Bid, *, required: bool, req_id: str, by: User) -> BidVersion:
    """7.3a.2: the Bid Coordinator confirms whether this phase asks for a price, citing the
    T1 row where the solicitation says what the phase requests."""
    version = latest_version(bid)
    if not steps._may_act(bid, str(by.pk), steps.BID_COORDINATOR):
        raise QualificationRefused("only the bid's Bid Coordinator confirms this (7.3a.2)")
    if not ComplianceReq.objects.filter(bid=bid, req_id=req_id).exists():
        raise QualificationRefused(f"no T1 row {req_id!r} on this bid")
    if not required and _price_items(version).exists():
        raise QualificationRefused("the package index of this version holds a price item")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        version.price_required = required
        version.price_required_confirmed_req_id = req_id
        version.updated_by = by
        version.save()
    return version


def add_factor(
    bid: Bid,
    factor_id: str,
    factor: str,
    *,
    by: User,
    source_req_id: str = "",
    weight_or_order: str = "",
) -> EvaluationFactor:
    """An evaluation factor of this phase (7.3a.6, Estimating §3.8)."""
    _team(bid, by)
    if not factor_id.strip() or not factor.strip():
        raise QualificationRefused("a factor needs an ID and its text")
    version = latest_version(bid)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return EvaluationFactor.objects.create(
            bid=bid,
            version=version,
            factor_id=factor_id.strip(),
            factor=factor.strip(),
            source_req_id=source_req_id,
            weight_or_order=weight_or_order,
            created_by=by,
        )


def add_claim(
    bid: Bid,
    claim_id: str,
    factor_id: str,
    claim: str,
    claim_type: str,
    *,
    by: User,
    evidence_source: str = "",
    project_ref: str = "",
    pkg_item_id: str = "",
) -> QualificationClaim:
    """A qualification claim answering a factor; Not verified until evidence is attached
    and reviewed (7.3a.6). project_ref names a real project record (Estimating §4)."""
    _team(bid, by)
    version = latest_version(bid)
    if claim_type not in CLAIM_TYPES:
        raise QualificationRefused(f"claim type is one of {', '.join(CLAIM_TYPES)}")
    if not EvaluationFactor.objects.filter(bid=bid, version=version, factor_id=factor_id).exists():
        raise QualificationRefused(f"no evaluation factor {factor_id!r} on the latest version")
    if not claim_id.strip() or not claim.strip():
        raise QualificationRefused("a claim needs an ID and its text")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return QualificationClaim.objects.create(
            bid=bid,
            version=version,
            claim_id=claim_id.strip(),
            factor_id=factor_id,
            claim=claim.strip(),
            claim_type=claim_type,
            evidence_source=evidence_source,
            project_ref=project_ref,
            pkg_item_id=pkg_item_id,
            created_by=by,
        )


def attach_evidence(
    bid: Bid, claim_id: str, file_id: str, *, by: User, evidence_source: str = ""
) -> QualificationClaim:
    """Attach a current file of the bid as a claim's evidence (Estimating §4: "Cite ...
    factual proposal claims to a precise source"). The claim needs a new review."""
    _team(bid, by)
    version = latest_version(bid)
    row = QualificationClaim.objects.filter(bid=bid, version=version, claim_id=claim_id).first()
    if row is None:
        raise QualificationRefused(f"no claim {claim_id!r} on the latest version")
    found = file_of(bid, file_id)
    if found is None:
        raise QualificationRefused("the evidence must be a current file of this bid")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row.evidence_attachment_id = str(found.file_id)
        if evidence_source:
            row.evidence_source = evidence_source
        row.reviewed_by, row.reviewed_at, row.marker = None, None, Marker.NOT_VERIFIED.value
        row.updated_by = by
        row.save()
    return row


def _price_items(version: BidVersion) -> QuerySet[PackageItem]:
    return PackageItem.objects.filter(bid_id=version.bid_id, version=version, is_price_item=True)


def _has_evidence(bid: Bid, row: QualificationClaim) -> bool:
    return bool(row.evidence_attachment_id) and file_of(bid, row.evidence_attachment_id) is not None


def unsupported(bid: Bid) -> list[str]:
    """Claims of the latest version with no evidence (release check 14, WT-2 hold)."""
    version = latest_version(bid)
    rows = QualificationClaim.objects.filter(bid=bid, version=version).order_by("claim_id")
    return [
        f"claim {row.claim_id} has no supporting evidence"
        for row in rows
        if not _has_evidence(bid, row)
    ]


def problems(bid: Bid) -> list[str]:
    """7.3a.4: the factor map is complete and no claim lacks evidence."""
    version = latest_version(bid)
    factors = list(EvaluationFactor.objects.filter(bid=bid, version=version).order_by("factor_id"))
    if not factors:
        return ["factor map Unknown: no evaluation factor recorded for this phase"]
    claims = list(QualificationClaim.objects.filter(bid=bid, version=version))
    supported = {row.factor_id for row in claims if _has_evidence(bid, row)}
    found = [
        f"factor {f.factor_id} is not mapped to a response with evidence"
        for f in factors
        if f.factor_id not in supported
    ]
    return found + unsupported(bid)


def qualifications_review(bid: Bid, approval: ApprovalRecord) -> StepApproval:
    """7.3a.3 step 7 on a qualifications-only version: the Second Reviewer (not the
    preparer) checks each claim's evidence and the factor map. Accepts step 7; no Pricing
    Approver approval exists on this version."""
    if not evaluation.qualifications_only(bid):
        raise QualificationRefused(
            "the qualifications review replaces step 7 only on a "
            "qualifications-only version (7.3a.3)"
        )
    version = latest_version(bid)
    with transaction.atomic(), audit_context(person=approval.person, source="user"):
        row = steps._row(bid, REVIEW_STEP)
        if row.state != StepState.IN_PROGRESS:
            raise QualificationRefused("step 7 is not in progress")
        steps._check_approval(bid, approval, Designation.SECOND_REVIEWER.value)
        rows = (EvaluationFactor, QualificationClaim)
        preparers = {
            str(person)
            for model in rows
            for pair in model.objects.filter(bid=bid, version=version).values_list(
                "created_by_id", "updated_by_id"
            )
            for person in pair
            if person is not None
        }
        if approval.person in preparers:
            raise QualificationRefused("the Second Reviewer cannot be the preparer (7.3a.3)")
        found = problems(bid)
        if found:
            raise QualificationRefused("; ".join(found))
        reviewer, now = User.objects.get(pk=int(approval.person)), timezone.now()
        for claim in QualificationClaim.objects.filter(bid=bid, version=version):
            claim.reviewed_by, claim.reviewed_at, claim.marker = reviewer, now, ""
            claim.save()
        saved = steps._save_approval(bid, REVIEW_STEP, ApprovalAction.SECOND_REVIEW, approval, None)
        steps._set(row, StepState.ACCEPTED, approval.person, "Qualifications review (7.3a.3)")
        return saved


def step2_guard(bid: Bid) -> list[str]:
    """AT-Q4: step 2 is not accepted until a T1 row confirms whether price is required."""
    version = latest_version(bid)
    if not evaluation.qualifications_only(bid) and version.price_required:
        return []
    req_id = version.price_required_confirmed_req_id
    if req_id and ComplianceReq.objects.filter(bid=bid, req_id=req_id).exists():
        return []
    return [NOT_CONFIRMED]


def g3(bid: Bid) -> TestResult:
    """4D.5 G-3 on a qualifications-only version: no price item in the package index, the
    factor map complete and every claim supported (7.3a.4). Other versions pass."""
    if not evaluation.qualifications_only(bid):
        return TestResult.passed()
    found = problems(bid)
    if _price_items(latest_version(bid)).exists():  # the trigger refuses new ones
        found.insert(0, "the package index holds a price item")
    return TestResult.failed(found) if found else TestResult.passed()


def claims_check(bid: Bid) -> TestResult:
    """Release check 14's automatic part: every qualification, past-performance and
    capability claim has cited evidence (applies to qualifications-only versions and to
    any version with qualification content)."""
    claims = QualificationClaim.objects.filter(bid=bid, version=latest_version(bid))
    if not evaluation.qualifications_only(bid) and not claims.exists():
        return TestResult.passed()
    found = unsupported(bid)
    return TestResult.failed(found) if found else TestResult.passed()


def load() -> None:
    """Called by apps.py: gate G-3 (holds), its step 2 guard and release check 14."""
    evaluation.register(
        evaluation.Kind.GATE,
        GATE_ID,
        g3,
        name=dict(evaluation.GATES)[GATE_ID],
        holds=True,
    )
    acceptance.register_guard(2, GATE_ID, step2_guard)
    release.register_automatic(CLAIMS_CHECK, claims_check)
