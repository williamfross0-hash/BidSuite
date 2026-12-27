"""User-started AI tasks, offers and the Review panel decisions (block B28b; design 7.8 "How
AI tasks start", 10.4 4, 4D.7 3, 11.2a "AI kept apart").

- No AI task starts by itself (7.8). start_task() runs a task only for a person who may work
  on its step, records that action (AiTaskStart), and runs the gateway inside it; the
  gateway refuses any call made outside a recorded start (Gateway(require_start=True)), and
  every ai_call_log row links to its start.
- Events make offers, never calls: offer() records an AiOffer; accept_offer() is the person's
  action that starts the task. A new addendum or SF 30 (ChangeEvent with trigger Addendum)
  offers EST-13 (offer_on_change, connected in apps.py). The other 7.8 offers (EST-08,
  EST-16, TKO-01, EST-18 to EST-24) are made by those tasks' blocks through offer().
- Each proposed row lands as an AiReviewRow, Not verified; decide() accepts, edits or rejects
  it and records who and when (10.4 4). Nothing else in the bid changes here: each task
  block reads accepted_rows() and writes its own record.
- Each task block registers a TaskSpec (register()); a later block supplies the gateway
  (set_gateway_factory()).

TODO(design): 7.8 "a user who may work on that step": read as holding, on this bid, the
step's accountable designation (7.3 StepDefinition) or one of the task's acceptor
designations in the 7.8 table, checked with app.estimating.steps._may_act (private; the
11.6 permission matrix as B18a built it).
TODO(design): the gateway "runs in the background worker" (10.1): no background-job set-up
exists yet (11.6 background-jobs block), so start_task runs the call in the request.
TODO(design): no production gateway exists: the data-approval record is not stored (B27a
Q3), so with no factory set every task is refused as "AI is not available on this bid".
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, get_args

from django.db import transaction
from django.utils import timezone
from pydantic import BaseModel, ValidationError

from app.ai.contracts import AiGateway, AiInput, AiTask, Connector
from app.ai.models import (
    CURRENT_START,
    AiOffer,
    AiReviewRow,
    AiTaskStart,
    Decision,
    StartedBy,
)
from app.core.access import person_id
from app.estimating.models import ChangeEvent, ChangeTrigger, StepDefinition
from app.estimating.steps import _may_act

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

ADDENDUM_TASK = "EST-13"  # 7.8: a new addendum or SF 30 offers EST-13 (template: B30)
NOT_AVAILABLE = "AI is not available on this bid"


class StartRefused(Exception):
    """The task was not started; the message says why in plain words."""


class DecisionRefused(Exception):
    """A Review panel decision was refused; the message says why."""


@dataclass(frozen=True)
class TaskSpec:
    """One AI task as the Review panel and the start rule see it (7.8 task table).

    steps: the task's step numbers (() = "Any"). acceptors: the 7.8 "Human acceptance"
    designations. rows_field: the payload list holding the rows to review ("" = report only,
    EST-14). build_input: the task's AiInput from the bid's data (10.2a slots).
    """

    task: AiTask
    label: str
    steps: tuple[int, ...]
    acceptors: tuple[str, ...]
    rows_field: str
    build_input: Callable[[Bid], AiInput]


TASKS: dict[str, TaskSpec] = {}
# B29a: task ID -> writer(bid, person, accepted row) that writes the task's own record when a
# row is accepted or edited, inside the decision; it raises DecisionRefused to undo it.
WRITERS: dict[str, Callable[[Bid, User, Mapping[str, Any]], None]] = {}
_factory: list[Callable[[], AiGateway]] = []


def register(spec: TaskSpec) -> None:
    TASKS[spec.task.task_id] = spec


def set_gateway_factory(factory: Callable[[], AiGateway] | None) -> None:
    _factory.clear()
    if factory is not None:
        _factory.append(factory)


def gateway() -> AiGateway:
    """The gateway the set factory builds (B66 Ask AI); StartRefused when none is set."""
    if not _factory:
        raise StartRefused(NOT_AVAILABLE)
    return _factory[0]()


def _designations(spec: TaskSpec) -> set[str]:
    # B30c: steps () = "Any" (EST-14): every step's accountable designation.
    found = StepDefinition.objects.all()
    steps = found.filter(number__in=spec.steps) if spec.steps else found
    return set(spec.acceptors) | {s.accountable_designation for s in steps}


def may_work(bid: Bid, user: User, spec: TaskSpec) -> bool:
    """7.8: the person may work on the task's step on this bid."""
    return any(_may_act(bid, person_id(user), d) for d in sorted(_designations(spec)))


def may_decide(bid: Bid, user: User, spec: TaskSpec) -> bool:
    """10.4 4 / 7.8: the person holds one of the task's acceptor designations on the bid."""
    return any(_may_act(bid, person_id(user), d) for d in spec.acceptors)


def _spec(task_id: str) -> TaskSpec:
    spec = TASKS.get(task_id)
    if spec is None:
        raise StartRefused(f"{task_id} is not available yet")
    return spec


def start_task(
    task_id: str,
    bid: Bid,
    user: User,
    *,
    offer: AiOffer | None = None,
    connector: Connector | None = None,
) -> AiTaskStart:
    """The person pressed the task's button (offer None) or accepted the offer. Records the
    action, runs the task once and lands each proposed row in the Review panel. Gateway
    errors (data gate, budget, missing gate inputs, schema failure) propagate; the start
    and the call log stay recorded."""
    spec = _spec(task_id)
    if not may_work(bid, user, spec):
        raise StartRefused(f"Only a person who works on this step can run {task_id}")
    if not _factory:
        raise StartRefused(NOT_AVAILABLE)
    with transaction.atomic():
        if offer is not None:
            offer = AiOffer.objects.select_for_update().get(pk=offer.pk)
            if offer.accepted_by_id is not None:
                raise StartRefused("This offer was already accepted")
            offer.accepted_by, offer.accepted_at = user, timezone.now()
            offer.save()
        start = AiTaskStart.objects.create(
            task_id=task_id,
            bid=bid,
            user=user,
            how=StartedBy.BUTTON if offer is None else StartedBy.OFFER,
            offer=offer,
        )
    token = CURRENT_START.set(start.pk)
    try:
        proposal = _factory[0]().run(spec.task, bid, spec.build_input(bid), user, connector)
    finally:
        CURRENT_START.reset(token)
    rows: list[Any] = list(getattr(proposal.payload, spec.rows_field)) if spec.rows_field else []
    with transaction.atomic():  # every proposed row, or none
        for number, row in enumerate(rows, start=1):
            AiReviewRow.objects.create(
                call_log_id=proposal.call_log_id,
                start=start,
                bid=bid,
                task_id=task_id,
                row_no=number,
                proposed=row.model_dump(mode="json") if isinstance(row, BaseModel) else row,
            )
    return start


def offer(bid: Bid, task_id: str, reason: str, source: str) -> AiOffer:
    """7.8: an event shows an offer instead of running the task. Makes no AI call."""
    row, _ = AiOffer.objects.get_or_create(
        task_id=task_id, source=source, defaults={"bid": bid, "reason": reason}
    )
    return row


def accept_offer(row: AiOffer, user: User, connector: Connector | None = None) -> AiTaskStart:
    return start_task(row.task_id, row.bid, user, offer=row, connector=connector)


def open_offers(bid: Bid) -> list[AiOffer]:
    return list(AiOffer.objects.filter(bid=bid, accepted_by=None).order_by("offered_at", "pk"))


def offer_on_change(sender: object, instance: ChangeEvent, created: bool, **_: object) -> None:
    """post_save on ChangeEvent: a new addendum or SF 30 offers EST-13 (7.8)."""
    if created and instance.trigger == ChangeTrigger.ADDENDUM:
        offer(
            instance.bid,
            ADDENDUM_TASK,
            f"New addendum or SF 30: {instance.detail}",
            f"change_event:{instance.pk}",
        )


def offer_on_upload(sender: object, instance: Any, created: bool, **_: object) -> None:
    """post_save on estimating.UploadCheck (B81a, 7.8a): a proposed addendum or revision
    offers EST-13 while the Bid Coordinator confirms it (no AI call)."""
    if created and instance.status == "Proposed":
        offer(
            instance.bid,
            ADDENDUM_TASK,
            f"Proposed {instance.kind.lower()} on upload of {instance.file.name}: {instance.found}",
            f"upload_check:{instance.pk}",
        )


def row_model(spec: TaskSpec) -> type[BaseModel]:
    """The pydantic type of one row in spec.rows_field (list[Row])."""
    annotation = spec.task.schema.model_fields[spec.rows_field].annotation
    (item,) = get_args(annotation)
    if not (isinstance(item, type) and issubclass(item, BaseModel)):
        raise TypeError(f"{spec.task.task_id}.{spec.rows_field} is not a list of models")
    return item


def decide(
    row: AiReviewRow, user: User, decision: Decision, values: Mapping[str, object] | None = None
) -> AiReviewRow:
    """10.4 4: accept, edit (values = the person's row, checked against the task schema) or
    reject one row; records who and when."""
    if decision == Decision.PENDING:
        raise DecisionRefused("Choose accept, edit or reject")
    spec = TASKS.get(row.task_id)
    if spec is None or row.bid is None or not may_decide(row.bid, user, spec):
        raise DecisionRefused(
            f"Only the {' or '.join(spec.acceptors) if spec else 'acceptor'}"
            " on this bid can decide this row"
        )
    edited = None
    if decision == Decision.EDITED:
        if values is None:
            raise DecisionRefused("Enter the row's values to save an edit")
        try:
            edited = row_model(spec).model_validate(dict(values)).model_dump(mode="json")
        except ValidationError as error:
            raise DecisionRefused(f"The edited row does not fit the task: {error}") from None
    with transaction.atomic():
        row = AiReviewRow.objects.select_for_update().get(pk=row.pk)
        if row.decision != Decision.PENDING:
            raise DecisionRefused("This row was already decided")
        row.decision, row.edited = decision, edited
        row.decided_by, row.decided_at = user, timezone.now()
        row.save()
        writer = WRITERS.get(row.task_id)
        if writer is not None and row.bid is not None and decision != Decision.REJECTED:
            writer(row.bid, user, edited if edited is not None else row.proposed)
    return row


def accepted_rows(bid: Bid, task_id: str) -> list[dict[str, Any]]:
    """The rows people accepted (their edits where they edited), for the task's own block."""
    rows = AiReviewRow.objects.filter(
        bid=bid, task_id=task_id, decision__in=[Decision.ACCEPTED, Decision.EDITED]
    ).order_by("start__at", "row_no")
    return [r.edited if r.edited is not None else r.proposed for r in rows]
