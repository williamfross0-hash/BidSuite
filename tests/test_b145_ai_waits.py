"""Blocks B144 and B145: a page that waits for the AI holds nobody up (bsbugs BS-046, BS-048,
BS-049; design 4.4, 7.8, 10.1). SAMPLE data only; no network. The several-people case was run
by hand with gunicorn, the worker and PostgreSQL (BLOCKNOTES B145)."""

import json
import re
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]
import pytest
from django.db import connection
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory
from django.urls import reverse
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import _connector

from app.ai import registry, tasks
from app.ai.contracts import BudgetExceeded, DataLocation, Service, TaskFailed
from app.ai.relay import WORKER_ENV, RelayFailed
from app.core import pdflock
from app.core.audit import _non_atomic, commit_as_it_goes
from app.core.management.commands import run_worker

REPO = Path(__file__).resolve().parents[1]


def test_b144_web_command() -> None:
    """One process (sign-in limits are in its memory) with several threads."""
    lines = re.findall(r"^CMD (\[.*\])$", (REPO / "Dockerfile").read_text("utf-8"), re.M)
    command = json.loads(lines[-1])
    assert command[command.index("--worker-class") + 1] == "gthread"
    assert int(command[command.index("--threads") + 1]) >= 8
    assert "--workers" not in command and "-w" not in command


def test_b144_every_pdfium_call_takes_turns() -> None:
    assert pdflock.unguarded() == []  # installed when the app started
    inside, most = 0, 0

    def native(n: int) -> int:
        nonlocal inside, most
        inside += 1
        most = max(most, inside)
        time.sleep(0.005)
        inside -= 1
        return n

    call = pdflock._locked(native)
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(call, range(24))) == list(range(24))
    assert most == 1


def test_b144_pdfs_in_several_threads(tmp_path: Path) -> None:
    path = tmp_path / "SAMPLE.pdf"
    new = pdfium.PdfDocument.new()
    for _ in range(3):
        new.new_page(300, 200)
    new.save(path)
    new.close()

    def read(_: int) -> tuple[int, int]:
        pdf = pdfium.PdfDocument(path)
        try:
            sizes = [pdf[i].render(scale=1).to_pil().size for i in range(len(pdf))]
            return len(sizes), sizes[0][0]
        finally:
            pdf.close()

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(read, range(80))) == {(3, 300)}


def test_b144_pdfs_are_made_in_one_place() -> None:
    """A new PDF output uses html_to_pdf (the evaluation kit is a command, not a page)."""
    allowed = {"app/core/pdflock.py", "app/ai/evaldrawings.py"}
    users = {
        p.relative_to(REPO).as_posix()
        for p in (REPO / "app").rglob("*.py")
        if re.search(r"^\s*(from|import) weasyprint", p.read_text("utf-8"), re.M)
    }
    assert users == allowed


@pytest.mark.django_db
def test_b145_only_waiting_requests_commit_as_they_go() -> None:
    outer = len(connection.savepoint_ids)
    seen: list[int] = []

    @commit_as_it_goes("run")
    def view(request: HttpRequest) -> HttpResponse:
        seen.append(len(connection.savepoint_ids) - outer)
        return HttpResponse("SAMPLE")

    make = RequestFactory()
    for request in (
        make.post("/", {"action": "run"}), make.post("/", {"action": "accept"}),
        make.post("/"), make.get("/", {"action": "run"}),
    ):  # fmt: skip
        view(request)
    assert seen == [0, 1, 1, 1]


@pytest.mark.django_db
def test_b145_ai_pages_hold_no_transaction(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B145-001")
    make = RequestFactory()
    for name, args in (
        ("bid_ai", [bid.bid_id]), ("ask_ai_conversation", [1]),
        ("bid_supplier_messages", [bid.bid_id]),
    ):  # fmt: skip
        assert _non_atomic(make.get(reverse(name, args=args))), name
    assert not _non_atomic(make.get("/administration/"))


@pytest.mark.django_db
@pytest.mark.parametrize("error", [RelayFailed("SAMPLE reason"), BudgetExceeded("SAMPLE reason")])
def test_b145_failed_call_shows_its_reason(
    error: Exception,
    team: Team,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BS-049: the reason on the page, not an error page."""
    assert issubclass(RelayFailed, TaskFailed)

    def fail(*args: Any, **kwargs: Any) -> None:
        raise error

    monkeypatch.setattr(tasks, "start_task", fail)
    bid = _bid(team, "SAMPLE-B145-002")
    page = _client(team.estimator, _fresh_code(team.estimator))
    shown = page.post(reverse("bid_ai", args=[bid.bid_id]), {"action": "run", "task": "EST-01"})
    assert shown.status_code < 500 and "SAMPLE reason" in shown.content.decode()


def _fresh_code(user: Any) -> str:
    from allauth.mfa.models import Authenticator
    from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret

    Authenticator.objects.filter(user=user).delete()
    secret = str(generate_totp_secret())
    TOTP.activate(user, secret)
    return secret


@pytest.mark.django_db
def test_b145_used_name_is_refused(team: Team) -> None:  # noqa: F811
    """BS-048: also a removed connector's name."""
    row = _connector("SAMPLE used name", enabled=False, is_default=False)
    registry.remove(team.admin, row)
    with pytest.raises(registry.RegistryRefused, match="already used"):
        registry.add(
            team.admin, name=" SAMPLE used name ", service=Service.OLLAMA, model="sample-model",
            data_location=DataLocation.ON_PREMISES, base_url="http://sample:11434/v1",
        )  # fmt: skip


@pytest.fixture
def quiet_worker(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int]]:
    started: list[int] = []
    ready = threading.Event()

    def more(number: int, stop: threading.Event) -> None:
        started.append(number)
        if len(started) == 3:
            ready.set()

    monkeypatch.setenv(WORKER_ENV, "")
    monkeypatch.setattr(run_worker, "migrations_pending", lambda: False)
    monkeypatch.setattr(run_worker, "_schedule", lambda stop, minutes: None)
    monkeypatch.setattr(run_worker, "_more_ai_calls", more)
    monkeypatch.setattr(run_worker, "call_command", lambda *a, **k: ready.wait(5))
    yield started


def test_b145_worker_makes_several_ai_calls(
    settings: SettingsWrapper, quiet_worker: list[int]
) -> None:
    settings.BIDSUITE_AI_PARALLEL_CALLS = 4  # db_worker itself and three more
    run_worker.Command().handle(once=False)
    assert sorted(quiet_worker) == [2, 3, 4]
