"""AI task CFG-01 Company setup draft: the Generate with AI helper of Company settings (design
7.2, 4D.7 6, 10.2a, 10.4; block B29c, AT-E24).

- It sends only the company settings fields on the page and the Administrator's notes:
  the Defaults page (4D.3, Appendix B) Settings and Protected settings with their current
  values, and the B.3 values with no default as Unknown. Never bid data, uploaded files,
  FCI or CUI: the call has no bid and no categorised input (AiInput.categories empty).
- It runs with no bid (AiTask.needs_bid False; 10.1 "bid may be None only when
  task.needs_bid is False"). Only an Administrator starts it (7.2 "the Administrator's
  Company settings page"); the start is recorded (AiTaskStart, bid None; 7.8) and the
  gateway runs inside it, so the B28b start rule holds. tasks.TASKS is not used: its start
  and decide paths are per bid.
- Each proposal lands as an AiReviewRow (bid None), Not verified. Nothing changes until the
  Administrator accepts (or edits and accepts) each row (7.2, 10.4 4). Accepting calls the
  Defaults page's change(): a Setting takes effect at once; a Protected setting becomes a
  change request that still needs the Compliance Officer or another Administrator (4D.3).
  A refused write leaves the row Pending. Rejected rows write nothing.
- Blank fields stay Unknown (7.2, 4D.7 6): B.3 values are never written here, and are shown
  on the page as assumptions.

TODO(design): 7.2 "the company settings fields on the page": Company settings has many groups
(units, thresholds, rates, licences, ...), each with its own versioned record; CFG-01 v1
sends and fills the Defaults page only. A proposal for any other field stays Pending.
TODO(design): 7.2 "runs only when the install-time data-handling approval allows AI": the
install policy (app.rules.datagate.InstallAiPolicy) is a per-category allow list and CFG-01
sends nothing categorised, so only the enabled connector (gateway) is checked, as CHAT-01.
TODO(design): 7.2 "loads any returned template changes as proposals": no record or apply
rule is named (schemas/company.py). 10.2 names no asset section for CFG-01: Estimating §1
(Workflow Design mode), §4 and §5 are used.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.utils import timezone
from pydantic import ValidationError

from app.ai import tasks
from app.ai.contracts import AiInput, AiTask, Connector, SlotSpec
from app.ai.models import CURRENT_START, AiReviewRow, AiTaskStart, Decision, StartedBy
from app.ai.prompting import TaskTemplate
from app.ai.schemas.company import SetupOut, SetupRow
from app.core import defaults
from app.core.access import is_administrator
from app.core.defaults_register import BUILD_RULE

if TYPE_CHECKING:
    from app.core.models import User

TASK_ID = "CFG-01"
ASSET = "estimating@10.1:§1,§4,§5"  # Workflow Design mode, evidence rules, work products

TEMPLATE = TaskTemplate(
    template_id="TPL-CFG-01",
    version="1.0",
    role="Company setup assistant for a construction and service estimating company",
    task=(
        "Propose company default values for the Defaults page from the current settings "
        "and the Administrator's notes, one proposal per field, each naming the Appendix B "
        "ID it would fill. The Administrator accepts or rejects each proposal."
    ),
    system_prompt_id=ASSET,
    schema=SetupOut,
    slots=(
        SlotSpec(
            "defaults",
            "Defaults page fields",
            "company settings, Defaults page (4D.3, Appendix B): ID, question, current "
            "value, kind (Setting or Protected setting)",
        ),
        SlotSpec(
            "no_default",
            "Values with no default",
            "company settings, Appendix B.3: values the company has not entered (Unknown)",
        ),
        SlotSpec("notes", "Administrator's notes", "typed by the Administrator on the page"),
    ),
    task_rules=(
        "Propose a value only for an ID in the Defaults page fields slot; field_key is that ID.",
        "Propose a value only when the Administrator's notes support it, citing record "
        '"notes"; never propose a value the notes do not give, and never repeat the current '
        "value.",
        "Never propose a value for an item in the Values with no default slot: list it in "
        "missing_inputs; it stays Unknown until the Administrator enters it.",
        "Use no bid, project, customer or supplier information; there is none in the inputs.",
    ),
    examples=(
        'SAMPLE: notes "SAMPLE: we keep starting values until refresh" -> {"field_key": '
        '"Q3", "value": "A bid keeps its starting values until someone presses refresh", '
        '"basis": "SAMPLE notes", "citations": [{"document_id": "", "record": "notes"}]}',
    ),
)
CFG_01 = AiTask(TASK_ID, TEMPLATE.template_id, ASSET, SetupOut, False, None, needs_bid=False)
TEMPLATES = {TEMPLATE.template_id: TEMPLATE}  # for the gateway factory


class SetupRefused(Exception):
    """CFG-01 was not started, or a decision was refused; the message says why."""


def fields() -> list[dict[str, str]]:
    """The Defaults page fields CFG-01 sends (build rules cannot change and are left out)."""
    return [
        {
            "id": row.entry.key,
            "question": row.entry.name,
            "current_value": row.current.value,
            "kind": row.entry.kind,
        }
        for row in defaults.listing()
        if row.entry.kind != BUILD_RULE
    ]


def build_input(notes: str) -> AiInput:
    """The only data CFG-01 sends (7.2): company settings fields and the notes. No bid, no
    files, no categories."""
    return AiInput(
        slots={
            "defaults": fields(),
            "no_default": [{"name": n, "marker": "Unknown"} for n in defaults.no_default()],
            "notes": notes.strip() or None,  # blank notes go as Unknown (10.2a)
        }
    )


def _admin(user: User) -> None:
    if not is_administrator(user):
        raise SetupRefused("Only an Administrator can use Generate with AI on company settings")


def start(user: User, notes: str, connector: Connector | None = None) -> AiTaskStart:
    """The Administrator pressed Generate with AI. Records the start, runs CFG-01 once with no
    bid and lands each proposal as a Not verified review row. Gateway errors propagate."""
    _admin(user)
    gateway = tasks.gateway()  # StartRefused when AI is not available
    start_row = AiTaskStart.objects.create(
        task_id=TASK_ID, bid=None, user=user, how=StartedBy.BUTTON
    )
    token = CURRENT_START.set(start_row.pk)
    try:
        proposal = gateway.run(CFG_01, None, build_input(notes), user, connector)
    finally:
        CURRENT_START.reset(token)
    payload = proposal.payload
    rows = payload.proposals if isinstance(payload, SetupOut) else []
    for number, row in enumerate(rows, start=1):
        AiReviewRow.objects.create(
            call_log_id=proposal.call_log_id,
            start=start_row,
            bid=None,
            task_id=TASK_ID,
            row_no=number,
            proposed=row.model_dump(mode="json"),
        )
    return start_row


def rows() -> list[AiReviewRow]:
    """Every CFG-01 review row, newest run first, in the order proposed."""
    return list(
        AiReviewRow.objects.filter(task_id=TASK_ID, bid=None)
        .select_related("decided_by")
        .order_by("-start__at", "-start_id", "row_no")
    )


def _write(user: User, row: AiReviewRow, values: Mapping[str, Any]) -> None:
    key = str(values.get("field_key", ""))
    if key not in defaults.ENTRY or defaults.ENTRY[key].kind == BUILD_RULE:
        raise SetupRefused(
            f"{key or 'This field'} is not a Defaults page field Generate with AI can fill;"
            " enter it on its own Company settings page"
        )
    reason = f"CFG-01 proposal accepted (review row {row.pk}): {values.get('basis', '')}"
    try:
        defaults.change(user, key, str(values.get("value", "")), reason.strip())
    except defaults.DefaultRefused as error:
        raise SetupRefused(f"{key}: {error.reason}") from None


def decide(
    row: AiReviewRow, user: User, decision: Decision, values: Mapping[str, object] | None = None
) -> AiReviewRow:
    """10.4 4: the Administrator accepts, edits and accepts, or rejects one proposal; who and
    when are recorded. An accepted proposal is written through the Defaults page rules; when
    that write is refused, the row stays Pending."""
    _admin(user)
    if row.task_id != TASK_ID or row.bid_id is not None:
        raise SetupRefused("This is not a company setup proposal")
    if decision == Decision.PENDING:
        raise SetupRefused("Choose accept, edit or reject")
    edited = None
    if decision == Decision.EDITED:
        try:
            edited = SetupRow.model_validate(dict(values or {})).model_dump(mode="json")
        except ValidationError as error:
            raise SetupRefused(f"The edited proposal does not fit CFG-01: {error}") from None
    with transaction.atomic():
        row = AiReviewRow.objects.select_for_update().get(pk=row.pk)
        if row.decision != Decision.PENDING:
            raise SetupRefused("This proposal was already decided")
        row.decision, row.edited = decision, edited
        row.decided_by, row.decided_at = user, timezone.now()
        row.save()
        if decision != Decision.REJECTED:
            _write(user, row, edited if edited is not None else row.proposed)
    return row
