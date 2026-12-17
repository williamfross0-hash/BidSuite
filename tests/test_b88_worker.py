"""Block B88: the background worker (design 4.1, 4.4; CLAUDE.md 5 "decrypted only inside the
worker"). SAMPLE data only; no network (a fake transport answers).

Done when: test_b88_web_hands_ai_calls_to_the_worker, test_b88_relay_reports_a_failure,
test_b88_keys_are_read_in_the_worker_only, test_b88_jobs_run_and_survive_a_failure and
test_b88_run_worker_once.
"""

import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b27a_gateway import _connector
from test_b65_clients import FakeNet

from app.ai import clients, keys, production, relay
from app.ai.contracts import Service
from app.ai.keys import DbKeyStore, KeyUnreadable
from app.ai.transport import HttpResponse
from app.core import jobs

pytestmark = pytest.mark.django_db


@pytest.fixture
def web(
    settings: SettingsWrapper, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[FakeNet]:
    """Production-like: AI calls go to the worker; this process is the web."""
    settings.BIDSUITE_AI_IN_WORKER = True
    key_file = tmp_path / "ai-key"
    key_file.write_bytes(Fernet.generate_key())
    monkeypatch.setenv("BIDSUITE_AI_KEY_FILE", str(key_file))
    monkeypatch.delenv(relay.WORKER_ENV, raising=False)
    fake = FakeNet()
    real = clients.provider_clients
    monkeypatch.setattr(clients, "provider_clients", lambda: real(fake))
    yield fake


def worker_runs_here(monkeypatch: pytest.MonkeyPatch) -> None:
    """The immediate backend runs the task in this process: from here on the process
    counts as the worker, as the worker container does."""
    monkeypatch.setattr(relay, "in_worker", lambda: True)


def test_b88_web_hands_ai_calls_to_the_worker(
    web: FakeNet, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = _connector()
    keys.store_key(row, "sk-SAMPLE-1234")  # pragma: allowlist secret (SAMPLE)
    handed = production.clients()
    assert all(isinstance(c, relay.RelayClient) for c in handed.values())
    worker_runs_here(monkeypatch)
    web.content = '{"answer": "SAMPLE"}'
    result = handed[Service.OLLAMA].complete(
        row.as_connector(),
        "SAMPLE system",
        "SAMPLE text",
        [b"\x89PNG\r\n\x1a\nSAMPLE"],
        "S",
        {"type": "object"},
        5,
    )
    assert result.text == '{"answer": "SAMPLE"}'
    assert web.sent and web.sent[0].headers.get("Authorization", "").endswith("1234")
    chat = handed[Service.OLLAMA].chat(
        row.as_connector(), "SAMPLE", [{"role": "user", "content": "hi"}], 5
    )
    assert chat.text == '{"answer": "SAMPLE"}'


def test_b88_relay_reports_a_failure(web: FakeNet, monkeypatch: pytest.MonkeyPatch) -> None:
    row = _connector()
    web.answers.append(HttpResponse(500, {"error": {"message": "SAMPLE failure"}}))
    with pytest.raises(relay.RelayFailed) as failed:
        relay.RelayClient(Service.OLLAMA).chat(row.as_connector(), "S", [], 5)
    assert "worker" in str(failed.value) and "SAMPLE failure" not in str(failed.value)


def test_b88_keys_are_read_in_the_worker_only(
    web: FakeNet, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = _connector()
    keys.store_key(row, "sk-SAMPLE-5678")  # pragma: allowlist secret (SAMPLE)
    with pytest.raises(KeyUnreadable, match="worker"):
        DbKeyStore().reveal(str(row.pk))
    monkeypatch.setenv(relay.WORKER_ENV, "worker")
    assert DbKeyStore().reveal(str(row.pk)) == "sk-SAMPLE-5678"  # pragma: allowlist secret


def test_b88_jobs_run_and_survive_a_failure() -> None:
    done = jobs.run_due()
    assert [o.name for o in done] == [j.name for j in jobs.JOBS]
    assert all(o.ok for o in done), done

    def broken() -> str:
        raise RuntimeError("SAMPLE")

    mixed = jobs.run_due((jobs.Job("SAMPLE broken", broken), *jobs.JOBS[:1]))
    assert [o.ok for o in mixed] == [False, True] and mixed[0].text == "RuntimeError"


def test_b88_run_worker_once() -> None:
    out = io.StringIO()
    call_command("run_worker", "--once", stdout=out)
    assert "Scheduled reports: ok" in out.getvalue()


def test_b88_worker_waits_for_migrations(monkeypatch: pytest.MonkeyPatch) -> None:
    """The worker waits, not crashes, on a database the installer has not migrated yet."""
    import threading

    from app.core.management.commands import run_worker

    assert run_worker.migrations_pending() is False  # the test database is migrated
    answers = iter([True, True, False])
    monkeypatch.setattr(run_worker, "migrations_pending", lambda: next(answers))
    run_worker.wait_for_migrations(threading.Event(), seconds=0)
    assert next(answers, "done") == "done"
