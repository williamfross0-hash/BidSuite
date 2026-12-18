"""Block B87: the production AI gateway and Administration -> AI connectors (design 10.0,
10.1, 10.4, 10.5, 5.5). SAMPLE data only; no network (a fake transport answers).

Done when: test_b87_every_task_has_its_template, test_b87_post_processors,
test_b87_production_gateway_runs_through_the_gate, test_b87_connectors_page and
test_b87_connectors_page_access.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import _connector
from test_b65_clients import FakeNet

from app.ai import helpassist, production, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import DataGateError
from app.ai.gateway import Gateway
from app.ai.models import AiCallLog, AiConnector
from app.ai.schemas import uncited_not_verified
from app.ai.tasks import TASKS
from app.core.access import grant_designation
from app.core.contracts import Designation, Role

pytestmark = pytest.mark.django_db
SECRET_KEY = "sk-SAMPLE-not-a-real-key-1234"  # noqa: S105 (SAMPLE, not a key)  # pragma: allowlist secret


@pytest.fixture
def net(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[FakeNet]:
    key_file = tmp_path / "ai-key"
    key_file.write_bytes(Fernet.generate_key())
    monkeypatch.setenv("BIDSUITE_AI_KEY_FILE", str(key_file))
    fake = FakeNet()
    monkeypatch.setattr(production, "clients", lambda: provider_clients(fake))
    production.install()
    yield fake
    tasks.set_gateway_factory(None)


def test_b87_every_task_has_its_template() -> None:
    """Each registered task's template is in the production gateway, plus CHAT-01, CHAT-02
    and CFG-01 (10.2a)."""
    found = production.templates()
    missing = [t for t, spec in TASKS.items() if spec.task.template_id not in found]
    assert missing == []
    assert {"TPL-CHAT-01", helpassist.CHAT_02.template_id} <= set(found)
    assert len(found) >= len({spec.task.template_id for spec in TASKS.values()})


def test_b87_post_processors() -> None:
    """10.4 step 3 for every task; TKO-03 also recounts its boxes."""
    gateway = production.build()
    assert isinstance(gateway, Gateway)
    assert gateway.post_processors.get("EST-01") is uncited_not_verified
    assert gateway.post_processors.get("ANY-NEW") is uncited_not_verified
    assert gateway.post_processors.get("TKO-03") is not uncited_not_verified
    assert gateway.gate is not None and gateway.budget is not None
    assert gateway.redaction is None  # TODO(design): no redaction table; redacted files refused


def test_b87_production_gateway_runs_through_the_gate(team: Team, net: FakeNet) -> None:  # noqa: F811
    """The Help assistant (no bid data, 10.6a) runs through the production gateway; a bid
    task with no data-approval record is refused by the 5.5 gate."""
    _connector()
    net.content = json.dumps(
        {"answer": "SAMPLE answer", "topics": [], "covered": False, "missing_inputs": []}
    )
    reply = helpassist.ask(team.estimator, "home", "SAMPLE question", ticked=True)
    assert not reply.covered
    assert AiCallLog.objects.filter(task_id="CHAT-02", outcome="ok").count() == 1
    bid = _bid(team, "SAMPLE-B87-001")
    with pytest.raises(DataGateError, match="data-approval|approval"):
        tasks.start_task("EST-01", bid, team.coordinator)
    assert not AiCallLog.objects.filter(task_id="EST-01").exists()


def test_b87_connectors_page(team: Team, net: FakeNet) -> None:  # noqa: F811
    admin, secret = _account("b87-admin", role=Role.ADMINISTRATOR)
    page = _client(admin, secret)
    url = "/administration/ai-connectors/"
    first = page.get(url)
    assert first.status_code == 200
    assert 'id="no-ai"' in first.content.decode()
    mistral = page.get(url, {"preset": "mistral"}).content.decode()
    assert "https://api.mistral.ai/v1" in mistral and "Not verified" in mistral
    faradex = page.get(url, {"preset": "faradex"}).content.decode()
    assert "Faradex AI" in faradex and "Not verified" in faradex
    assert "CUI capable" not in faradex
    blank = {"action": "add", "name": "SAMPLE Faradex", "model": "sample", "data_location": "Cloud"}
    refused = page.post(url, {**blank, "service": "Other OpenAI-compatible"})
    assert refused.status_code == 400  # Other OpenAI-compatible needs an address
    added = page.post(
        url,
        {
            "action": "add",
            "name": "SAMPLE Mistral",
            "service": "Other OpenAI-compatible",
            "model": "sample-model",
            "base_url": "https://api.mistral.ai/v1",
            "key": SECRET_KEY,
            "data_location": "Cloud",
            "monthly_token_budget": "100000",
        },
    )
    assert added.status_code == 302
    row = AiConnector.objects.get(name="SAMPLE Mistral")
    assert not row.enabled and row.key_last4 == "1234"
    shown = page.get(url).content.decode()
    assert SECRET_KEY not in shown and "…1234" in shown
    for action in ("test", "enable", "default"):
        assert page.post(url, {"action": action, "connector": row.pk}).status_code == 302
    row.refresh_from_db()
    assert row.enabled and row.is_default and row.last_test_ok
    assert net.sent and net.sent[0].url.startswith("https://api.mistral.ai/v1")
    assert page.post(url, {"action": "remove", "connector": row.pk}).status_code == 302
    row.refresh_from_db()
    assert row.removed_at is not None and not row.enabled
    assert re.search(r"Removed", page.get(url).content.decode())


def test_b87_connectors_page_access(team: Team) -> None:  # noqa: F811
    """Only Administrators change connectors; a Compliance Officer may open the page;
    anyone else gets 403."""
    user, secret = _account("b87-user")
    assert _client(user, secret).get("/administration/ai-connectors/").status_code == 403
    person, officer_secret = _account("b87-officer")
    grant_designation(team.admin, person, Designation.COMPLIANCE_OFFICER)
    officer = _client(person, officer_secret)
    response = officer.get("/administration/ai-connectors/")
    assert response.status_code == 200 and 'id="add-form"' not in response.content.decode()
    row = _connector("SAMPLE B87 connector", enabled=False, is_default=False)
    denied = officer.post(
        "/administration/ai-connectors/", {"action": "enable", "connector": row.pk}
    )
    assert denied.status_code == 400
