"""AI tasks EST-12 Package draft, EST-13 Addendum impact and EST-14 Checkpoint (design 7.8
rows EST-12 to EST-14 and "How AI tasks start", 10.2a; block B30c).

Each task registers its TaskSpec (B28b) and runs only through tasks.start_task (or an
accepted offer). When a person accepts a row:

- EST-12 (Bid Coordinator, step 8): an Evidence row becomes a 7.3a.6 qualification_claim
  through qualifications.add_claim and attach_evidence (Not verified until the step 7
  qualifications review); a Scope letter row is checked against the bid's primes and stays
  an accepted Review row.
- EST-13 (Estimator, Bid Coordinator, step 9; offered by a new addendum, B28b
  offer_on_change): the named requirement, item, form row or step must exist; nothing is
  written and no step is reopened.
- EST-14 (any step, report only): no Review rows and no writer; checkpoint() reads the
  latest report back from ai_call_log.output.

No task sets an approval, a status, a selection or a price, and no request carries a
supplier's quote (5.5): the price sent is the program's 7.6 price (10.4 3).

TODO(design): 7.8 EST-12 "Approved price": the 7.6 price (markups.price_summary) is sent only
while an uncleared step 7 Price approval exists; otherwise it is Unknown (not a gate slot, so
a qualifications-only version with no price approval, B61a, can still map its factors).
TODO(design): 7.8 EST-12 "scope letter draft (sub bid)" names no stored record: B63b2 builds
the scope letter from records, so an accepted draft stays a Review row.
TODO(design): 7.8 EST-13 "steps to reopen": proposed only. Reopening is the 7.3 action of
the person who records the change (ChangeEvent.steps_reopened); accepting a Step row reopens
nothing. "Affected requirements, items, forms" name no record to change: Review rows only.
TODO(design): 7.8 EST-13 "New addendum": the addendum text comes from ai.doctext (B106; PDF
text layer only, no OCR) and is Unknown without one; the slot also carries the offered change
detail and the T2 Addendum rows. A button start names no addendum, so its gate slot stops
the call.
B91c: the EST-14 "Checkpoint summary report" page is draftpages.checkpoint_page; the parts
are the five named in Estimating §5 ("document register and revisions, open items and owners,
current price and basis, approvals, and status"). T7 quotes are not sent (5.5).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from app.ai import doctext, esttasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask
from app.ai.esttemplates import ASSET, CHECKPOINT_ASSET, EST_12, EST_13, EST_14
from app.ai.midtasks import ESTIMATOR
from app.ai.models import CURRENT_START, AiCallLog, AiTaskStart, CallOutcome
from app.ai.schemas.estimating import CheckpointOut, ImpactOut, PackageOut
from app.ai.steponetasks import _plain
from app.estimating import markups, missing
from app.estimating.contracts import BidRole
from app.estimating.models import (
    ApprovalAction,
    BidStep,
    ChangeEvent,
    ComplianceReq,
    Document,
    EstimateLine,
    EvaluationFactor,
    PackageItem,
    QualificationClaim,
    Rfi,
    ScopeAssignment,
    StepApproval,
    StepDefinition,
    UploadCheck,
)
from app.estimating.qualifications import (
    QualificationRefused,
    add_claim,
    attach_evidence,
    latest_version,
)

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid, BidVersion

COORDINATOR = esttasks.COORDINATOR
PRICE_STEP = 7
ADDENDUM_TYPES = ("addendum", "sf 30")  # T2 Document Type (casefolded) of an addendum
TASK_12 = AiTask("EST-12", EST_12.template_id, ASSET, PackageOut, False, CATEGORY_ORDER[-1])
TASK_13 = AiTask("EST-13", EST_13.template_id, ASSET, ImpactOut, False, CATEGORY_ORDER[-1])
TASK_14 = AiTask(
    "EST-14", EST_14.template_id, CHECKPOINT_ASSET, CheckpointOut, False, CATEGORY_ORDER[-1]
)
TEMPLATES = {t.template_id: t for t in (EST_12, EST_13, EST_14)}
NOT_SUB_BID = {"value": None, "marker": "Not applicable", "reason": "not a subcontract bid"}


def _version(bid: Bid) -> BidVersion | None:
    try:
        return latest_version(bid)
    except QualificationRefused:
        return None


def _rows(rows: Any, names: tuple[str, ...]) -> list[dict[str, object]]:
    """Records as JSON; a blank text is Unknown (None), Tracked stays {value, marker}."""
    out = []
    for row in rows:
        record = {n: _plain(getattr(row, n)) for n in names}
        out.append({n: None if v == "" else v for n, v in record.items()})
    return out


def _approved(bid: Bid) -> bool:
    """An uncleared step 7 Price approval exists (7.3b part 2)."""
    return StepApproval.objects.filter(
        bid=bid, step_id=PRICE_STEP, action=ApprovalAction.PRICE_APPROVAL, cleared_at__isnull=True
    ).exists()


def _steps(bid: Bid) -> list[dict[str, object]]:
    rows = BidStep.objects.filter(bid=bid).select_related("step").order_by("step_id")
    return [{"number": s.step_id, "name": s.step.name, "state": s.state} for s in rows]


def _record(bid: Bid) -> dict[str, object]:
    return esttasks._bid(bid) | {"role": bid.role, "status": bid.status}


def input_12(bid: Bid) -> AiInput:
    version, files = _version(bid), esttasks._files(bid)
    factors = EvaluationFactor.objects.filter(bid=bid, version=version).order_by("factor_id")
    claims = QualificationClaim.objects.filter(bid=bid, version=version).order_by("claim_id")
    scope = ScopeAssignment.objects.filter(bid=bid, version=version).order_by("item_id")
    sub = bid.role == BidRole.SUBCONTRACTOR.value
    slots: dict[str, object] = {
        "bid": _record(bid),
        "price": _plain(markups.price_summary(bid).price) if _approved(bid) else None,
        "factors": _rows(factors, ("factor_id", "factor", "source_req_id", "weight_or_order")),
        "claims": _rows(
            claims, ("claim_id", "factor_id", "claim", "claim_type", "evidence_attachment_id")
        ),
        "files": [
            {"file_id": str(f.file_id), "name": f.name, "revision": f.revision} for f in files
        ],
        "primes": (
            _rows(bid.primes.order_by("prime_name"), ("prime_name", "scope_offered"))
            if sub
            else NOT_SUB_BID
        ),
        "scope": _rows(
            scope,
            (
                "item_id",
                "package_id",
                "performer",
                "furnish",
                "install",
                "test",
                "warrant",
                "exclusion_id",
                "allowance_id",
                "basis",
            ),
        ),  # fmt: skip
    }
    return AiInput(
        slots=slots,
        categories=esttasks._categories(bid, files),
        file_ids=tuple(str(f.file_id) for f in files),
    )


def _offered_change(bid: Bid) -> ChangeEvent | None:
    """The addendum of the offer this start accepted (None for a button start)."""
    start_pk = CURRENT_START.get()
    if start_pk is None:
        return None
    start = AiTaskStart.objects.filter(pk=start_pk).select_related("offer").first()
    source = start.offer.source if start and start.offer else ""
    if not source.startswith("change_event:"):
        return None
    return ChangeEvent.objects.filter(bid=bid, pk=source.removeprefix("change_event:")).first()


def _offered_upload(bid: Bid) -> dict[str, object] | None:
    """BS-096: a proposed addendum or revision, offered on upload before it is registered
    (7.8a): the uploaded file's own text, cited by its file name."""
    start_pk = CURRENT_START.get()
    if start_pk is None:
        return None
    start = AiTaskStart.objects.filter(pk=start_pk).select_related("offer").first()
    source = start.offer.source if start and start.offer else ""
    if not source.startswith("upload_check:"):
        return None
    check = UploadCheck.objects.filter(bid=bid, pk=source.removeprefix("upload_check:")).first()
    if check is None:
        return None
    text = doctext.file_text(check.file)
    return {
        "detail": f"Proposed {check.kind.lower()}, not confirmed yet: {check.found}",
        "steps_reopened": [],
        "documents": [{"doc_id": check.file.name, "title": check.file.name,
                       "revision": None, "issue_date": None}],
        "text": [{"doc_id": check.file.name, "text": text}] if text else None,
    }  # fmt: skip


def input_13(bid: Bid) -> AiInput:
    change, version = _offered_change(bid), _version(bid)
    docs = [
        d
        for d in Document.objects.filter(bid=bid).order_by("doc_id")
        if d.document_type.strip().casefold() in ADDENDUM_TYPES
    ]
    addendum = _offered_upload(bid)  # None = Unknown: the gate slot stops the call
    if change is not None:
        addendum = {
            "detail": change.detail,
            "steps_reopened": change.steps_reopened,
            "documents": _rows(docs, ("doc_id", "title", "revision", "issue_date")),
            # B106: the addendum documents' text layer (doctext); None = Unknown
            "text": [{"doc_id": d.doc_id, "text": doctext.document_text(bid, d)} for d in docs]
            if any(doctext.document_text(bid, d) for d in docs)
            else None,
        }
    lines = EstimateLine.objects.filter(bid=bid).order_by("item_id")
    forms = PackageItem.objects.filter(bid=bid, version=version).order_by("pkg_item_id")
    reqs = ComplianceReq.objects.filter(bid=bid).order_by("req_id")
    slots = {
        "bid": _record(bid),
        "addendum": addendum,
        "register": esttasks._register(bid),
        "requirements": _rows(
            reqs, ("req_id", "source_doc_id", "section_page_clause", "addendum_ref", "obligation")
        ),
        "items": _rows(lines, ("item_id", "bid_item", "description")),
        "forms": _rows(forms, ("pkg_item_id", "req_id", "item", "form_number")),
        "steps": _steps(bid),
    }
    return AiInput(slots=slots, categories=esttasks._categories(bid, []))


def input_14(bid: Bid) -> AiInput:
    summary = markups.price_summary(bid)
    rfis = Rfi.objects.filter(bid=bid, response="").select_related("owner").order_by("rfi_id")
    approvals = StepApproval.objects.filter(bid=bid, cleared_at__isnull=True).order_by(
        "step_id", "on", "pk"
    )
    slots = {
        "bid": _record(bid),
        "register": esttasks._register(bid),
        "open_items": {
            "missing_inputs": [
                {"label": e.label, "marker": e.marker, "owner": e.owner, "step": e.step}
                for e in missing.missing_inputs(bid)
            ],
            "open_rfis": [
                {
                    "rfi_id": r.rfi_id,
                    "question": r.question,
                    "owner": r.owner.get_username() if r.owner else None,
                }
                for r in rfis
            ],
        },
        "price": {
            "cost": _plain(summary.cost),
            "price": _plain(summary.price),
            "approved": _approved(bid),
        },
        "approvals": [
            {
                "step": a.step_id,
                "action": a.action,
                "designation": a.designation,
                "on": a.on.isoformat(),
                "decision": a.decision or None,
            }
            for a in approvals
        ],
        "steps": _steps(bid),
    }
    return AiInput(slots=slots, categories=esttasks._categories(bid, []))


def write_12(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An Evidence row becomes a qualification claim (with its evidence file); a Scope letter
    row is checked against the bid's primes and writes nothing."""
    if row["kind"] == "Scope letter":
        if bid.role != BidRole.SUBCONTRACTOR.value:
            raise tasks.DecisionRefused("A scope letter is only for a subcontract bid")
        if not bid.primes.filter(prime_name=row.get("prime") or "").exists():
            raise tasks.DecisionRefused(f"No prime {row.get('prime')!r} on this bid")
        return
    try:
        add_claim(
            bid,
            row.get("claim_id") or "",
            row.get("factor_id") or "",
            row.get("claim") or "",
            row.get("claim_type") or "",
            by=user,
            evidence_source=row.get("evidence_source") or "",
            project_ref=row.get("project_ref") or "",
            pkg_item_id=row.get("pkg_item_id") or "",
        )
        if row.get("evidence_file_id"):
            attach_evidence(bid, row["claim_id"], row["evidence_file_id"], by=user)
    except QualificationRefused as error:
        raise tasks.DecisionRefused(f"The factor map refused it: {error}") from None


def write_13(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """Checks that the named record or step exists; writes nothing and reopens nothing."""
    ref, kind = str(row.get("ref") or "").strip(), row["kind"]
    found = {
        "Requirement": lambda: ComplianceReq.objects.filter(bid=bid, req_id=ref).exists(),
        "Item": lambda: EstimateLine.objects.filter(bid=bid, item_id=ref).exists(),
        "Form": lambda: PackageItem.objects.filter(
            bid=bid, version=_version(bid), pkg_item_id=ref
        ).exists(),
        "Step": lambda: ref.isdecimal() and StepDefinition.objects.filter(number=ref).exists(),
    }[kind]()
    if not found:
        raise tasks.DecisionRefused(f"No {kind.lower()} {ref!r} on this bid")


def checkpoint(bid: Bid) -> CheckpointOut | None:
    """The latest EST-14 checkpoint report of the bid (None when there is none)."""
    log = (
        AiCallLog.objects.filter(bid=bid, task_id=TASK_14.task_id, outcome=CallOutcome.OK)
        .order_by("-at", "-pk")
        .first()
    )
    try:
        return CheckpointOut.model_validate_json(log.output) if log else None
    except ValidationError:
        return None


SPECS = (
    tasks.TaskSpec(TASK_12, "Draft the package", (8,), (COORDINATOR,), "rows", input_12),
    tasks.TaskSpec(
        TASK_13, "Assess the addendum", (9,), (ESTIMATOR, COORDINATOR), "impacts", input_13
    ),
    tasks.TaskSpec(TASK_14, "Checkpoint report", (), (), "", input_14),
)


def load() -> None:
    """Called from apps.py: registers the three tasks and the EST-12/EST-13 writers."""
    for spec in SPECS:
        tasks.register(spec)
    tasks.WRITERS[TASK_12.task_id] = write_12
    tasks.WRITERS[TASK_13.task_id] = write_13
