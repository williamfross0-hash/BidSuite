"""AI calls run in the worker (B88; CLAUDE.md 5 "decrypted only inside the worker", design
4.4 "worker ... runs all AI").

In the web process the provider clients are RelayClients: each call is handed to the
worker as one background task (django.tasks, the django-tasks-db backend) and the web waits
for its answer. The worker runs the real provider client (app.ai.clients), which is the only
code that reads a connector's key (app.ai.keys.DbKeyStore.reveal refuses elsewhere when
settings.BIDSUITE_AI_IN_WORKER is True). The task row holds the prompt only while the call
runs: the web deletes it once it has read the answer.

A page runs in one database transaction (app.core.audit.AuditMiddleware), and the worker sees
only committed rows. So the queue row is written, watched and deleted on a connection of its
own (B142, BS-044): inside the page's transaction the worker would never find it. For the
same reason a page must commit a connector change before it runs a call that depends on it.

TODO(design): 4.4 names no wait limit; the web waits the call's timeout plus RELAY_SLACK_S.
"""

from __future__ import annotations

import base64
import os
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.db import connection
from django.tasks import TaskResult, TaskResultStatus, task

from app.ai.contracts import (
    Connector,
    ProviderClient,
    ProviderResult,
    Service,
    TaskFailed,
    Usage,
)

WORKER_ENV = "BIDSUITE_PROCESS"  # "worker" in the worker container (deploy/compose.yaml)
QUEUE = "default"
RELAY_SLACK_S = 30
POLL_S = 0.5
REFUSED = "refused"  # the task result's key when the service refused the call (BS-089)


class RelayFailed(TaskFailed):
    """The worker could not make the call; the message names the error class only. A TaskFailed,
    so each AI page shows the message instead of an error page (B145, BS-049)."""


def in_worker() -> bool:
    return os.environ.get(WORKER_ENV, "") == "worker"


def relay_on() -> bool:
    """True when AI calls must go through the worker (production)."""
    return bool(getattr(settings, "BIDSUITE_AI_IN_WORKER", False))


def _result(value: ProviderResult) -> dict[str, Any]:
    return {
        "text": value.text,
        "model": value.model,
        "response_id": value.response_id,
        "input_tokens": value.usage.input_tokens,
        "output_tokens": value.usage.output_tokens,
        "estimated": value.usage.estimated,
    }


def _back(data: Mapping[str, Any]) -> ProviderResult:
    usage = Usage(data["input_tokens"], data["output_tokens"], bool(data["estimated"]))
    return ProviderResult(data["text"], usage, str(data["model"]), data["response_id"])


@task(queue_name=QUEUE)
def provider_call(connector_id: str, method: str, call: dict[str, Any]) -> dict[str, Any]:
    """Runs in the worker: one provider call through the real client."""
    from app.ai.clients import provider_clients
    from app.ai.models import AiConnector
    from app.ai.transport import ProviderError

    connector = AiConnector.objects.get(pk=int(connector_id)).as_connector()
    client = provider_clients()[connector.service]
    try:
        if method == "chat":
            answer = client.chat(connector, call["system"], call["messages"], call["timeout_s"])
        else:
            images = [base64.b64decode(i) for i in call["images"]]
            answer = client.complete(
                connector,
                call["system"],
                call["user_text"],
                images,
                call["schema_name"],
                call["schema"],
                call["timeout_s"],
            )
    except ProviderError as error:  # its message names no secret (transport.py); BS-089
        return {REFUSED: str(error)}
    return _result(answer)


def _queued() -> bool:
    """True when calls wait in the database queue for the worker (every installed instance)."""
    if "django_tasks_db" not in settings.INSTALLED_APPS:
        return False
    from django_tasks_db.backend import DatabaseBackend

    return isinstance(provider_call.get_backend(), DatabaseBackend)


def _forget(result: TaskResult[Any, Any]) -> None:
    """Delete the task row (it holds the prompt) once the answer is read."""
    if _queued():
        from django_tasks_db.models import DBTaskResult

        DBTaskResult.objects.filter(pk=result.id).delete()  # not change-logged: queue row


def _wait(result: TaskResult[Any, Any], timeout_s: int) -> ProviderResult:
    deadline = time.monotonic() + timeout_s + RELAY_SLACK_S
    try:
        while result.status in (TaskResultStatus.READY, TaskResultStatus.RUNNING):
            if time.monotonic() > deadline:
                raise RelayFailed("The worker did not answer in time; is the worker running?")
            time.sleep(POLL_S)
            result.refresh()
        if result.status == TaskResultStatus.FAILED:
            names = [e.exception_class_path.rsplit(".", 1)[-1] for e in result.errors]
            raise RelayFailed(f"The AI call failed in the worker ({', '.join(names) or 'error'})")
        if REFUSED in result.return_value:
            raise RelayFailed(f"The AI call failed in the worker. {result.return_value[REFUSED]}")
        return _back(result.return_value)
    finally:
        _forget(result)


def _hand_over(
    connector: Connector, method: str, call: dict[str, Any], timeout_s: int
) -> ProviderResult:
    """Queue the call and wait for the worker's answer. Django keeps one connection per
    thread, so a short-lived thread commits the queue row at once, whatever transaction the
    page has open."""

    def ask() -> ProviderResult:
        return _wait(provider_call.enqueue(connector.connector_id, method, call), timeout_s)

    def ask_and_close() -> ProviderResult:
        try:
            return ask()
        finally:
            connection.close()  # this thread's own connection

    if not _queued():  # the immediate backend (tests) has no queue
        return ask()
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-relay") as pool:
        return pool.submit(ask_and_close).result()


@dataclass(frozen=True)
class RelayClient:
    """Satisfies app.ai.contracts.ProviderClient: hands the call to the worker."""

    service: Service

    def complete(
        self,
        connector: Connector,
        system: str,
        user_text: str,
        images: list[bytes],
        schema_name: str,
        schema: dict[str, object],
        timeout_s: int,
    ) -> ProviderResult:
        call = {
            "system": system,
            "user_text": user_text,
            "images": [base64.b64encode(i).decode() for i in images],
            "schema_name": schema_name,
            "schema": schema,
            "timeout_s": timeout_s,
        }
        return _hand_over(connector, "complete", call, timeout_s)

    def chat(
        self, connector: Connector, system: str, messages: list[dict[str, str]], timeout_s: int
    ) -> ProviderResult:
        call = {"system": system, "messages": messages, "timeout_s": timeout_s}
        return _hand_over(connector, "chat", call, timeout_s)


def relay_clients() -> dict[Service, ProviderClient]:
    return {service: RelayClient(service) for service in Service}
