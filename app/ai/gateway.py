"""The AI gateway (design 10.1, 10.2a, 10.3, 10.4, 10.5; 4D.5 G-9; 5.5).

Every AI call goes through Gateway.run(): the 5.5 data gate and G-9 first, then the
template, the budget guard, the provider client, the schema check with its one retry
(10.4), the call log and the usage count. Usage totals for budgets are read back from
ai_call_log with tokens_used().
"""

import hashlib
import json
import math
from collections.abc import Callable, Mapping
from datetime import datetime

from django.db.models import Sum
from pydantic import BaseModel, ValidationError

from app.ai.contracts import (
    CATEGORY_ORDER,
    AiInput,
    AiProposal,
    AiTask,
    BudgetGuard,
    Connector,
    DataGateError,
    DataGateSource,
    MissingGateInputs,
    PostProcessor,
    PromptTemplate,
    ProviderClient,
    ProviderResult,
    RedactionLookup,
    Service,
    TaskFailed,
    Usage,
)
from app.ai.models import CURRENT_START, AiCallLog, AiConnector, CallOutcome
from app.ai.prompting import fill
from app.ai.schemas import citations_of
from app.core.models import User
from app.estimating.models import Bid
from app.rules.approvals import AuthorityLookup
from app.rules.datagate import (
    AiCallBlocked,
    ConfidentialQuoteError,
    SearchRestrictedError,
    require_ai_allowed,
    require_supplier_scope,
    require_web_search_allowed,
)

# 10.4 1: "on failure, one retry, then the task is marked failed".
SCHEMA_ATTEMPTS = 2
# 10.6 6: Ask AI is logged "with hashes of the prompt and history, not the text" (B66): the
# answer text is not kept in ai_call_log either. B82a: the Help assistant too (10.6a "with
# hashes only").
HASH_ONLY_TASKS = frozenset({"CHAT-01", "CHAT-02"})
# B52c: task ID -> its package-scope check, used instead of the one-supplier check (5.5) for
# a task whose request is about one package and carries that package's competing quotes
# (PUR-06, 9.8). The check reads the records and raises ConfidentialQuoteError for any quote
# or supplier that is not the package's. TODO(design): 5.5 "one supplier's quote is never
# sent in a request about another supplier" read for PUR-06 as "about the package".
PACKAGE_SCOPES: dict[str, Callable[[Bid, AiInput], None]] = {}


def extract_json(text: str) -> object:
    """Reduce an answer wrapped in code fences or prose to its one JSON object (10.4)."""
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in the answer")
    obj, _end = json.JSONDecoder().raw_decode(text, start)
    return obj


def estimate_tokens(system: str, user_text: str) -> int:
    """Pre-run estimate (10.5).

    TODO(design): 10.5 gives no formula: one token per 4 UTF-8 bytes of the prompt,
    rounded up, input only (B27 plan Q5).
    """
    return math.ceil(len((system + user_text).encode()) / 4)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def default_connector() -> Connector | None:
    """The install's default connector, when enabled (10.0)."""
    row = AiConnector.objects.filter(is_default=True, enabled=True).first()
    return None if row is None else row.as_connector()


def tokens_used(
    since: datetime,
    until: datetime,
    *,
    connector_id: str | None = None,
    project_id: str | None = None,
) -> int:
    """Tokens counted in ai_call_log between since and until (10.5): every connector,
    local ones too; calls with no bid count for the month and the connector, never for a
    project. TODO(design): "project" read as the bid's project_id (B27 plan Q8)."""
    rows = AiCallLog.objects.filter(at__gte=since, at__lt=until)
    if connector_id is not None:
        rows = rows.filter(connector_id=int(connector_id))
    if project_id is not None:
        rows = rows.filter(bid__project_id=project_id)
    sums = rows.aggregate(i=Sum("input_tokens"), o=Sum("output_tokens"))
    return int(sums["i"] or 0) + int(sums["o"] or 0)


class Gateway:
    """Satisfies app.ai.contracts.AiGateway.

    clients: one ProviderClient per service (B65 writes the real ones).
    templates: template ID → PromptTemplate (B28 on). post_processors: task ID → the
    task's 10.4 2-3 step. gate: the 5.5 inputs; with none, every bid call is refused.
    redaction: the G-9 lookup; with none, every call carrying a redacted file is refused.
    budget: the 10.5 guard (B27b); with none, no budget is set.
    require_start (B28b, 7.8): a call runs only inside a recorded user action
    (app.ai.tasks.start_task); False only in tests of the gateway itself.
    TODO(design): timeout_s is not stated in the reading list; the caller supplies it.
    TODO(design): 10.0 "the choice is recorded on the bid version" is not built: a bid call
    uses the connector passed in, else the default connector.
    """

    def __init__(
        self,
        *,
        clients: Mapping[Service, ProviderClient],
        templates: Mapping[str, PromptTemplate],
        authority: AuthorityLookup,
        timeout_s: int,
        gate: DataGateSource | None = None,
        redaction: RedactionLookup | None = None,
        budget: BudgetGuard | None = None,
        post_processors: Mapping[str, PostProcessor] | None = None,
        require_start: bool = True,
    ) -> None:
        self.clients = clients
        self.templates = templates
        self.authority = authority
        self.timeout_s = timeout_s
        self.gate = gate
        self.redaction = redaction
        self.budget = budget
        self.post_processors = post_processors or {}
        self.require_start = require_start

    # ---- the gate (5.5, 10.1, 4D.5 G-9) ----
    def _check(
        self, task: AiTask, bid: Bid | None, ai_input: AiInput, connector: Connector | None
    ) -> Connector:
        if bid is None and task.needs_bid:
            raise DataGateError(f"{task.task_id} needs a bid")
        if connector is None or not connector.enabled:
            raise DataGateError("No enabled AI connector")
        if (task.needs_images or ai_input.images) and not connector.image_input:
            raise DataGateError(f"The connector {connector.name} does not accept image input")
        limit = -1 if task.max_category is None else CATEGORY_ORDER.index(task.max_category)
        over = [c for c in ai_input.categories if CATEGORY_ORDER.index(c) > limit]
        if over:
            raise DataGateError(f"{task.task_id} may not receive {', '.join(sorted(over))}")
        if ai_input.redacted_file_ids:
            auth = None
            if bid is not None and self.redaction is not None:
                auth = self.redaction.authorization(bid)
            if auth is None or not auth.authorized:
                raise DataGateError("G-9: a redacted file needs a redaction authorization")
        categories = set(ai_input.categories)
        if bid is not None:
            state = None if self.gate is None else self.gate.state(bid)
            if self.gate is None or state is None:
                raise DataGateError("The bid has no data-approval record")
            try:
                require_ai_allowed(
                    policy=self.gate.policy(),
                    state=state,
                    record=self.gate.record(bid),
                    input_categories=ai_input.categories,
                    authority=self.authority,
                )
            except AiCallBlocked as error:
                record = self.gate.record(bid)
                extra = categories - (record.categories if record else categories)
                fix = (  # BS-094: say which kind of information, and what to do
                    f" This task sends: {', '.join(sorted(extra))}. Tick it for the bid, then "
                    "have the Compliance Officer approve Data handling again."
                    if extra else ""
                )  # fmt: skip
                raise DataGateError(f"{error}.{fix}" if fix else str(error)) from None
            categories |= state.categories
        try:
            if task.allows_web_search:
                require_web_search_allowed(categories)
            scope = PACKAGE_SCOPES.get(task.task_id)
            if scope is not None and bid is not None:
                scope(bid, ai_input)
            else:
                require_supplier_scope(ai_input.supplier, ai_input.quote_suppliers)
        except (SearchRestrictedError, ConfidentialQuoteError) as error:
            raise DataGateError(str(error)) from None
        return connector

    # ---- the template (10.2a) ----
    def _fill(self, task: AiTask, ai_input: AiInput) -> tuple[PromptTemplate, dict[str, str]]:
        template = self.templates[task.template_id]
        filled = fill(template, ai_input.slots)  # Unknown slot = UNKNOWN_SLOT (B28a)
        unknown_gates = [
            s.name
            for s in template.slots
            if s.name in template.gate_slots and ai_input.slots.get(s.name) is None
        ]
        if unknown_gates:
            raise MissingGateInputs(tuple(unknown_gates))
        return template, filled

    def run(
        self,
        task: AiTask,
        bid: Bid | None,
        ai_input: AiInput,
        user: User,
        connector: Connector | None = None,
    ) -> AiProposal[BaseModel]:
        start = CURRENT_START.get()
        if self.require_start and start is None:
            raise DataGateError("7.8: an AI task runs only when a person starts it")
        connector = self._check(task, bid, ai_input, connector or default_connector())
        template, filled = self._fill(task, ai_input)
        prompt = template.render(filled)
        estimate = estimate_tokens(prompt.system, prompt.user_text)
        if self.budget is not None:
            self.budget.check(bid, connector, estimate)
        schema = task.schema.model_json_schema()
        request_hash = _sha(json.dumps([prompt.system, prompt.user_text, schema], sort_keys=True))
        client = self.clients[connector.service]
        hashes = {name: _sha(text) for name, text in filled.items()}

        def log(result: ProviderResult | None, outcome: str) -> tuple[AiCallLog, Usage]:
            usage = _usage(result, estimate)
            row = AiCallLog.objects.create(
                task_id=task.task_id,
                bid=bid,
                connector_id=int(connector.connector_id),
                service=connector.service.value,
                model=connector.model if result is None else result.model,
                template_id=template.template_id,
                template_version=template.version,
                prompt_version=task.system_prompt_id,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                estimated=usage.estimated,
                input_hashes=hashes,
                request_hash=request_hash,
                response_id="" if result is None else (result.response_id or ""),
                output="" if result is None or task.task_id in HASH_ONLY_TASKS else result.text,
                outcome=outcome,
                user=user,
                start_id=start,
            )
            return row, usage

        for _attempt in range(SCHEMA_ATTEMPTS):
            try:
                result = client.complete(
                    connector,
                    prompt.system,
                    prompt.user_text,
                    list(ai_input.images),
                    task.schema.__name__,
                    schema,
                    self.timeout_s,
                )
            except Exception:
                log(None, CallOutcome.PROVIDER_ERROR)  # no retry (10.1)
                raise
            try:
                payload = task.schema.model_validate(extract_json(result.text))
            except ValueError, ValidationError:
                log(result, CallOutcome.SCHEMA_FAILED)
                continue
            row, usage = log(result, CallOutcome.OK)
            post: Callable[[BaseModel], BaseModel] | None = self.post_processors.get(task.task_id)
            if post is not None:
                payload = post(payload)
            missing = getattr(payload, "missing_inputs", [])
            return AiProposal(
                payload=payload,
                citations=citations_of(payload),  # B28a
                connector_id=connector.connector_id,
                model=result.model,
                template_version=template.version,
                request_hash=request_hash,
                usage=usage,
                call_log_id=row.pk,
                missing_inputs=[str(m) for m in missing] if isinstance(missing, list) else [],
            )
        raise TaskFailed(f"{task.task_id}: the response did not match the schema after one retry")


def _usage(result: ProviderResult | None, estimate: int) -> Usage:
    """The service's own report; when it reports none, the pre-run estimate, marked
    estimated (10.1, 10.5)."""
    if result is not None and result.usage.input_tokens is not None:
        return result.usage
    output = None if result is None else result.usage.output_tokens
    return Usage(input_tokens=estimate, output_tokens=output, estimated=True)
