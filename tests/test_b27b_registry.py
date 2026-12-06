"""B27b: the 10.0 connector registry (add, test, enable, disable, default, remove), Rotate AI
key with a test call (10.1) and the CUI/ITAR mark (Enclave only). Every connector change must
leave a change-log entry. Every value is SAMPLE; the provider client is a fake."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.test import override_settings
from test_b18a_steps import Team
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import _ok

from app.ai import keys, registry
from app.ai.contracts import Connector, DataLocation, OutputMode, ProviderResult, Service
from app.ai.models import AiConnector
from app.config.signin import SecurityProfile
from app.core.contracts import NotPermitted
from app.core.models import AuditEvent, ChangeLog
from app.core.signin import policy

pytestmark = pytest.mark.django_db
KEY = "SAMPLE-not-a-real-key-ABCD"  # pragma: allowlist secret (SAMPLE)
NEW_KEY = "SAMPLE-not-a-real-key-WXYZ"  # pragma: allowlist secret (SAMPLE)


@dataclass
class ChatClient:
    """A fake provider client for Test connection: answers, or fails when told to."""

    fail: bool = False
    calls: int = 0

    def complete(self, *args: object, **kwargs: object) -> ProviderResult:
        raise NotImplementedError

    def chat(
        self, connector: Connector, system: str, messages: list[dict[str, str]], timeout_s: int
    ) -> ProviderResult:
        self.calls += 1
        if self.fail:
            raise ConnectionError("SAMPLE refused")
        return _ok("OK")


def _logged(row: AiConnector) -> int:
    return ChangeLog.objects.filter(record_type="ai.AiConnector", record_id=str(row.pk)).count()


def _action(row: AiConnector) -> str:
    event = AuditEvent.objects.filter(detail__connector=row.pk).order_by("-event_id").first()
    assert event is not None
    return str(event.detail.get("action", ""))


@pytest.fixture
def key_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = tmp_path / "ai-key"
    secret.write_bytes(Fernet.generate_key())
    monkeypatch.setenv(keys.KEY_FILE_ENV, str(secret))


def test_b27b_connector_changes_logged(team: Team, key_file: None) -> None:
    """Every connector change leaves change-log rows (with the Administrator) and an audit
    event naming the action; only an Administrator changes connectors."""
    with pytest.raises(NotPermitted):
        registry.add(
            team.estimator, name="SAMPLE", service=Service.OLLAMA, model="sample-model",
            data_location=DataLocation.ON_PREMISES, base_url="http://sample:11434/v1",
        )  # fmt: skip
    with pytest.raises(registry.RegistryRefused, match="needs a key"):
        registry.add(
            team.admin, name="SAMPLE cloud", service=Service.OPENAI, model="sample-model",
            data_location=DataLocation.CLOUD,
        )  # fmt: skip
    local = registry.add(
        team.admin, name="SAMPLE local", service=Service.OLLAMA, model="sample-model",
        data_location=DataLocation.ON_PREMISES, base_url="http://sample:11434/v1",
    )  # fmt: skip
    cloud = registry.add(
        team.admin, name="SAMPLE cloud", service=Service.GEMINI, model="sample-model",
        data_location=DataLocation.CLOUD, key=KEY,
    )  # fmt: skip
    assert (cloud.output_mode, cloud.enabled, cloud.is_default) == (OutputMode.JSON, False, False)
    assert keys.last_four(cloud) == "ABCD" and keys.DbKeyStore().reveal(str(cloud.pk)) == KEY
    rows = ChangeLog.objects.filter(record_type="ai.AiConnector", record_id=str(cloud.pk))
    assert rows.exists() and all(r.person == str(team.admin.pk) for r in rows)
    assert _action(cloud) == "added"

    clients = {Service.GEMINI: ChatClient(), Service.OLLAMA: ChatClient(fail=True)}
    steps: list[tuple[Callable[[], object], str]] = [
        (lambda: registry.test_connection(team.admin, cloud, clients, 30), "Test connection"),
        (lambda: registry.enable(team.admin, cloud), "enabled"),
        (lambda: registry.make_default(team.admin, cloud), "made the default"),
        (lambda: registry.enable(team.admin, local), "enabled"),
        (lambda: registry.make_default(team.admin, local), "made the default"),
        (lambda: registry.disable(team.admin, local), "disabled"),
        (lambda: registry.rotate_key(team.admin, cloud, NEW_KEY, clients, 30), "key rotated"),
        (lambda: registry.remove(team.admin, cloud), "removed"),
    ]
    for step, action in steps:
        before = _logged(cloud) + _logged(local)
        step()
        assert _logged(cloud) + _logged(local) > before, action
    cloud.refresh_from_db()
    local.refresh_from_db()
    assert cloud.last_test_ok is True and cloud.removed_at is not None and not cloud.enabled
    assert not local.is_default and not local.enabled
    assert keys.DbKeyStore().reveal(str(cloud.pk)) == NEW_KEY
    assert all(
        NEW_KEY not in (r.new or "") and KEY not in (r.new or "")
        for r in ChangeLog.objects.filter(record_type="ai.AiConnector")
    )
    assert not registry.test_connection(team.admin, local, clients, 30)
    local.refresh_from_db()
    assert local.last_test_ok is False
    with pytest.raises(registry.RegistryRefused, match="removed"):
        registry.enable(team.admin, cloud)
    with pytest.raises(registry.RegistryRefused, match="enabled"):
        registry.make_default(team.admin, local)
    with pytest.raises(NotPermitted):
        registry.disable(team.estimator, local)


def test_b27b_cui_itar_mark(team: Team) -> None:
    """The mark exists on the Enclave profile only; it needs a written basis and a Compliance
    Officer's confirmation; entering and removing it are logged."""
    row = registry.add(
        team.admin, name="SAMPLE enclave", service=Service.LM_STUDIO, model="sample-model",
        data_location=DataLocation.ON_PREMISES, base_url="http://sample:1234/v1",
    )  # fmt: skip
    with pytest.raises(registry.RegistryRefused, match="Enclave"):
        registry.set_mark_basis(team.admin, row, "SAMPLE basis")
    with override_settings(BIDSUITE_SIGNIN=replace(policy(), profile=SecurityProfile.ENCLAVE)):
        with pytest.raises(registry.RegistryRefused, match="written basis"):
            registry.set_mark_basis(team.admin, row, " ")
        with pytest.raises(registry.RegistryRefused, match="basis before"):
            registry.confirm_mark(team.compliance, row)
        registry.set_mark_basis(team.admin, row, "SAMPLE: local server inside the boundary")
        assert not row.cui_itar_mark
        with pytest.raises(NotPermitted):
            registry.confirm_mark(team.estimator, row)
        before = _logged(row)
        registry.confirm_mark(team.compliance, row)
        row.refresh_from_db()
        assert row.cui_itar_mark and row.cui_confirmed_by == team.compliance
        assert row.as_connector().cui_itar_mark and _logged(row) > before
        assert _action(row) == "CUI/ITAR mark confirmed"
        registry.remove_mark(team.admin, row, "SAMPLE basis withdrawn")
        row.refresh_from_db()
        assert not row.cui_itar_mark and _action(row) == "CUI/ITAR mark removed"
        removed = ChangeLog.objects.filter(record_id=str(row.pk), field="cui_itar_mark")
        assert removed.latest("change_id").reason == "SAMPLE basis withdrawn"
