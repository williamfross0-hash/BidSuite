"""The production AI gateway (B87, design 10.0, 10.1, 10.4, 5.5).

Until B87 nothing called app.ai.tasks.set_gateway_factory outside tests, so every AI button
in a running install said "AI is not available on this bid". install() registers the real
gateway: the provider clients (B65), every task template (10.2a), the role table, the bid's
data-approval record (B86, app.ai.dataapproval.DbDataGate), the 10.5 budget guard and the
10.4 step 3 checks (a number without a citation becomes Not verified; TKO-03 also recounts
its boxes).

With no enabled connector the gateway still refuses each call ("No enabled AI connector"),
so manual entry, calculations, QA and exports keep working (10.0).

TODO(design): no redaction authorization table exists yet (4D.4 G); the gateway is given no
redaction lookup, so a call that carries a redacted file is refused (G-9), never allowed.
TODO(design): 10.1 names no request timeout; BIDSUITE_AI_TIMEOUT_SECONDS (default 120).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from importlib import import_module

from django.conf import settings
from pydantic import BaseModel

from app.ai.budgets import DbBudgetGuard
from app.ai.clients import provider_clients
from app.ai.contracts import AiGateway, PostProcessor, PromptTemplate, ProviderClient, Service
from app.ai.dataapproval import DbDataGate
from app.ai.gateway import Gateway
from app.ai.schemas import uncited_not_verified
from app.core.access import DbRoleTable

# Every module that defines TEMPLATES (a dict) or TEMPLATE (one template).
TEMPLATE_MODULES = (
    "awarddraft", "awardtask", "cfgtask", "changetask", "chat", "costtask", "drafttasks",
    "esttasks", "helpassist", "latetasks", "messagetask", "midtasks", "notestask",
    "packagetasks", "purtemplates", "romtask", "steponetasks", "submittaltask", "svctask",
    "termstask", "tkotasks", "wagetask",
)  # fmt: skip
DEFAULT_TIMEOUT_SECONDS = 120


def templates() -> dict[str, PromptTemplate]:
    found: dict[str, PromptTemplate] = {}
    for name in TEMPLATE_MODULES:
        module = import_module(f"app.ai.{name}")
        many = getattr(module, "TEMPLATES", None)
        if isinstance(many, dict):
            found.update(many)
        one = getattr(module, "TEMPLATE", None)
        if one is not None:
            found[one.template_id] = one
    return found


def _recount_then_cite(payload: BaseModel, /) -> BaseModel:
    from app.ai import tkocount

    return uncited_not_verified(tkocount.recount(payload))


class _EveryTask(Mapping[str, PostProcessor]):
    """10.4 step 3 for every task: uncited numbers become Not verified; TKO-03 recounts."""

    def __getitem__(self, task_id: str) -> PostProcessor:
        return _recount_then_cite if task_id == "TKO-03" else uncited_not_verified

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return 0

    def __bool__(self) -> bool:  # Gateway uses "post_processors or {}"
        return True

    def __contains__(self, task_id: object) -> bool:
        return isinstance(task_id, str)

    def get(self, task_id: str, default: object = None) -> PostProcessor:
        return self[task_id]


def timeout_seconds() -> int:
    return int(getattr(settings, "BIDSUITE_AI_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))


def clients() -> dict[Service, ProviderClient]:
    """The provider clients for the gateway and the connectors page's test calls: in
    production the web hands each call to the worker (B88, app.ai.relay)."""
    from app.ai import relay

    if relay.relay_on() and not relay.in_worker():
        return relay.relay_clients()
    return provider_clients()


def build() -> AiGateway:
    return Gateway(
        clients=clients(),
        templates=templates(),
        authority=DbRoleTable(),
        timeout_s=timeout_seconds(),
        gate=DbDataGate(),
        redaction=None,
        budget=DbBudgetGuard(),
        post_processors=_EveryTask(),
    )


def install() -> None:
    """Called from AiConfig.ready() when settings.BIDSUITE_AI_PRODUCTION_GATEWAY is True."""
    from app.ai import tasks

    tasks.set_gateway_factory(build)
