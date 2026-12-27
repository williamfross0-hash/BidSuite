"""Block B142: AI calls reach the worker from inside a page (bsbugs BS-044, BS-045; design
4.4, 10.0, 10.1, 10.4). SAMPLE data only; no network (a fake client answers).

The real two-process case (gunicorn, worker, PostgreSQL) was run by hand (BLOCKNOTES B142):
the test settings use one in-memory SQLite database and the immediate task backend.
"""

import json
import re
import threading
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from django.db import connection
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b27a_gateway import _connector

from app.ai import production, relay
from app.ai.contracts import Connector, ProviderResult, Service, Usage
from app.ai.gateway import SCHEMA_ATTEMPTS
from app.ai.keys import store_key
from app.ai.models import AiConnector
from app.core.contracts import Role

REPO = Path(__file__).resolve().parents[1]
URL = "/administration/ai-connectors/"
NEW_KEY = "sk-SAMPLE-new-5678"  # pragma: allowlist secret (SAMPLE)


class WatchingClient:
    """Records the page's open transactions during the call, and which key is saved."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.outer = len(connection.savepoint_ids)  # the test's own transaction
        self.seen: list[tuple[int, str]] = []

    def chat(
        self, connector: Connector, system: str, messages: list[dict[str, str]], timeout_s: int
    ) -> ProviderResult:
        row = AiConnector.objects.get(pk=int(connector.connector_id))
        self.seen.append((len(connection.savepoint_ids) - self.outer, row.key_last4))
        if self.fail:
            raise RuntimeError("SAMPLE failure")
        return ProviderResult("OK", Usage(1, 1), "sample-model", None)


@pytest.mark.django_db
@pytest.mark.parametrize("fail", [False, True])
def test_b142_key_is_committed_before_its_test(
    fail: bool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """BS-044: no transaction is open during the test call, so the worker sees the new key;
    a failed test shows a message and keeps the key."""
    key_file = tmp_path / "ai-key"
    key_file.write_bytes(Fernet.generate_key())
    monkeypatch.setenv("BIDSUITE_AI_KEY_FILE", str(key_file))
    row = _connector()
    store_key(row, "sk-SAMPLE-old-1234")  # pragma: allowlist secret (SAMPLE)
    fake = WatchingClient(fail)
    monkeypatch.setattr(production, "clients", lambda: {Service(row.service): fake})
    admin, secret = _account("b142-admin", role=Role.ADMINISTRATOR)
    page = _client(admin, secret)
    sent = page.post(URL, {"action": "rotate", "connector": row.pk, "key": NEW_KEY})
    assert sent.status_code == 302
    assert page.post(URL, {"action": "test", "connector": row.pk}).status_code == 302
    assert fake.seen == [(0, "5678"), (0, "5678")]  # 0: the page added no transaction
    row.refresh_from_db()
    assert row.key_last4 == "5678" and row.last_test_ok is (not fail)
    shown = page.get(URL).content.decode()
    assert f"Test connection {'failed' if fail else 'succeeded'}" in shown


@pytest.mark.django_db
def test_b142_queue_row_has_its_own_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    """BS-044: with the database queue, the call is queued and awaited outside the page's
    transaction (another thread, so another connection); its errors reach the page."""
    row = _connector()
    here = threading.get_ident()
    where: list[tuple[int, bool]] = []

    class Task:
        def enqueue(self, *args: Any) -> str:
            where.append((threading.get_ident(), connection.in_atomic_block))
            return "SAMPLE result"

    answer = ProviderResult("OK", Usage(1, 1), "sample-model", None)
    monkeypatch.setattr(relay, "_queued", lambda: True)
    monkeypatch.setattr(relay, "provider_call", Task())
    monkeypatch.setattr(relay, "_wait", lambda result, timeout_s: answer)
    assert connection.in_atomic_block  # as inside a page
    client = relay.RelayClient(Service(row.service))
    assert client.chat(row.as_connector(), "S", [], 5) is answer
    assert client.complete(row.as_connector(), "S", "T", [], "N", {}, 5) is answer
    assert len(where) == 2 and all(t != here and not atomic for t, atomic in where)

    def late(result: object, timeout_s: int) -> ProviderResult:
        raise relay.RelayFailed("SAMPLE late")

    monkeypatch.setattr(relay, "_wait", late)
    with pytest.raises(relay.RelayFailed, match="SAMPLE late"):
        client.chat(row.as_connector(), "S", [], 5)


def test_b142_web_limit_is_longer_than_the_ai_wait(settings: SettingsWrapper) -> None:
    """BS-045: gunicorn must not stop a page that still waits for its AI answer."""
    lines = re.findall(r"^CMD (\[.*\])$", (REPO / "Dockerfile").read_text("utf-8"), re.M)
    command = json.loads(lines[-1])
    limit = int(command[command.index("--timeout") + 1])
    assert limit > SCHEMA_ATTEMPTS * (settings.BIDSUITE_AI_TIMEOUT_SECONDS + relay.RELAY_SLACK_S)
