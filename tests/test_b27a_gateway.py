"""B27a: AI gateway, connector record, key storage, call log (design 10.0, 10.1, 10.2a,
10.4, 10.5, 4D.5 G-9). Every value is SAMPLE; the provider client is a fake."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.utils import timezone
from pydantic import BaseModel
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)

from app.ai import keys
from app.ai.contracts import (
    UNKNOWN_SLOT,
    AiInput,
    AiTask,
    Connector,
    DataGateError,
    MissingGateInputs,
    ProviderResult,
    RedactionAuthorization,
    RenderedPrompt,
    Service,
    SlotSpec,
    TaskFailed,
    Usage,
)
from app.ai.gateway import Gateway, tokens_used
from app.ai.models import AiCallLog, AiConnector, CallOutcome
from app.core.access import DbRoleTable
from app.core.models import ChangeLog
from app.estimating.models import Bid
from app.rules.categories import ComplianceStatement, InformationCategory
from app.rules.datagate import BidDataState, DataApprovalRecord, InstallAiPolicy

pytestmark = pytest.mark.django_db

ALL = frozenset(InformationCategory)
TICKS = frozenset(ComplianceStatement)


class Answer(BaseModel):
    """SAMPLE task schema."""

    quantity: str
    missing_inputs: list[str] = []


TASK = AiTask("EST-99", "TPL-SAMPLE", "SP-SAMPLE", Answer, False, InformationCategory.FCI)
CHAT = AiTask("CHAT-02", "TPL-SAMPLE", "SP-SAMPLE", Answer, False, None, needs_bid=False)


@dataclass
class Template:
    template_id: str = "TPL-SAMPLE"
    version: str = "1.0"
    slots: tuple[SlotSpec, ...] = (
        SlotSpec("scope", "SAMPLE scope", "bid record"),
        SlotSpec("sheet", "SAMPLE sheet", "T2"),
    )
    gate_slots: frozenset[str] = frozenset()
    rules: tuple[str, ...] = ("SAMPLE rule",)
    seen: list[Mapping[str, str]] = field(default_factory=list)

    def render(self, filled: Mapping[str, str]) -> RenderedPrompt:
        self.seen.append(dict(filled))
        return RenderedPrompt("SAMPLE system", json.dumps(dict(filled), sort_keys=True))


@dataclass
class FakeClient:
    """Returns the queued answers in order; an Exception in the queue is raised."""

    answers: list[ProviderResult | Exception]
    calls: int = 0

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
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def chat(
        self, connector: Connector, system: str, messages: list[dict[str, str]], timeout_s: int
    ) -> ProviderResult:
        raise NotImplementedError


def _ok(text: str = '{"quantity": "12"}', usage: Usage | None = None) -> ProviderResult:
    return ProviderResult(text, usage or Usage(100, 20), "sample-model-reported", "resp-1")


@dataclass
class Gate:
    """SAMPLE 5.5 inputs: an approved state, or none."""

    categories: frozenset[InformationCategory]
    approver: str
    connector: Connector
    approved: bool = True

    def policy(self) -> InstallAiPolicy:
        return InstallAiPolicy(ALL)

    def state(self, bid: Bid) -> BidDataState:
        return BidDataState(self.categories, TICKS, self.connector)

    def record(self, bid: Bid) -> DataApprovalRecord | None:
        if not self.approved:
            return None
        return DataApprovalRecord.approve(
            self.state(bid), ticked_by=self.approver, approver=self.approver, on=date.today()
        )


@dataclass
class Redaction:
    auth: RedactionAuthorization | None

    def authorization(self, bid: Bid) -> RedactionAuthorization | None:
        return self.auth


def _connector(name: str = "SAMPLE connector", **kw: object) -> AiConnector:
    values: dict[str, object] = {
        "service": Service.OLLAMA.value,
        "model": "sample-model",
        "base_url": "http://sample:11434/v1",
        "output_mode": "schema",
        "image_input": False,
        "data_location": "On premises",
        "enabled": True,
        "is_default": True,
    }
    values.update(kw)
    return AiConnector.objects.create(name=name, **values)


def _gateway(
    team: Team,
    client: FakeClient,
    connector: Connector,
    *,
    categories: frozenset[InformationCategory] = frozenset(),
    approved: bool = True,
    redaction: RedactionAuthorization | None = None,
    template: Template | None = None,
) -> Gateway:
    return Gateway(
        clients={Service.OLLAMA: client},
        templates={"TPL-SAMPLE": template or Template()},
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(categories, str(team.compliance.pk), connector, approved),
        redaction=Redaction(redaction),
        require_start=False,  # B28b: tests of the gateway itself
    )


def test_at_c9_redaction_needs_authorization(team: Team) -> None:
    """AT-C9: a redacted upload without authorization is refused by the AI gateway."""
    bid, row = _bid(team, "SAMPLE-B27-C9"), _connector()
    conn = row.as_connector()
    redacted = AiInput(slots={"scope": "SAMPLE"}, file_ids=("7",), redacted_file_ids=("7",))
    for auth in (None, RedactionAuthorization(False, str(team.manager.pk), "SAMPLE scope")):
        client = FakeClient([_ok()])
        with pytest.raises(DataGateError, match="G-9"):
            _gateway(team, client, conn, redaction=auth).run(TASK, bid, redacted, team.estimator)
        assert client.calls == 0
    assert not AiCallLog.objects.exists()
    auth = RedactionAuthorization(True, str(team.manager.pk), "SAMPLE scope")
    client = FakeClient([_ok()])
    proposal = _gateway(team, client, conn, redaction=auth).run(TASK, bid, redacted, team.estimator)
    assert proposal.payload == Answer(quantity="12") and client.calls == 1


def test_at_ai3_validation_and_retries(team: Team) -> None:
    """AT-AI3: an answer in code fences is parsed; an answer that fails the schema is
    retried once, then the task fails with nothing written; no other retries."""
    bid, conn = _bid(team, "SAMPLE-B27-AI3"), _connector().as_connector()
    fenced = _ok('Here it is:\n```json\n{"quantity": "4"}\n```\nThanks.')
    client = FakeClient([fenced])
    proposal = _gateway(team, client, conn).run(TASK, bid, AiInput(), team.estimator)
    assert proposal.payload == Answer(quantity="4") and proposal.marker == "Not verified"

    client = FakeClient([_ok('{"qty": 1}'), _ok('{"quantity": "5"}')])
    proposal = _gateway(team, client, conn).run(TASK, bid, AiInput(), team.estimator)
    assert client.calls == 2 and proposal.payload == Answer(quantity="5")

    before = AiCallLog.objects.filter(outcome=CallOutcome.OK).count()
    client = FakeClient([_ok("no json at all"), _ok('{"qty": 1}'), _ok()])
    with pytest.raises(TaskFailed):
        _gateway(team, client, conn).run(TASK, bid, AiInput(), team.estimator)
    assert client.calls == 2  # one retry only
    assert AiCallLog.objects.filter(outcome=CallOutcome.OK).count() == before

    client = FakeClient([TimeoutError("SAMPLE timeout"), _ok()])
    with pytest.raises(TimeoutError):
        _gateway(team, client, conn).run(TASK, bid, AiInput(), team.estimator)
    assert client.calls == 1  # a service failure is never retried
    assert AiCallLog.objects.filter(outcome=CallOutcome.PROVIDER_ERROR).count() == 1


def test_at_ai8_usage_counted(team: Team) -> None:
    """AT-AI8: reported usage is counted; with none the pre-run estimate is counted and
    marked estimated; a call with no bid counts for the month and the connector."""
    bid, row = _bid(team, "SAMPLE-B27-AI8"), _connector()
    conn = row.as_connector()
    start = timezone.now() - timedelta(minutes=1)
    reported = _gateway(team, FakeClient([_ok()]), conn).run(TASK, bid, AiInput(), team.estimator)
    assert reported.usage == Usage(100, 20) and not reported.usage.estimated

    silent = _ok(usage=Usage(None, None))
    estimated = _gateway(team, FakeClient([silent]), conn).run(
        TASK, bid, AiInput(slots={"scope": "SAMPLE"}), team.estimator
    )
    assert estimated.usage.estimated and (estimated.usage.input_tokens or 0) > 0
    log = AiCallLog.objects.get(pk=estimated.call_log_id)
    assert log.estimated and log.input_tokens == estimated.usage.input_tokens

    chat = _gateway(team, FakeClient([_ok(usage=Usage(7, 3))]), conn).run(
        CHAT, None, AiInput(), team.estimator
    )
    assert AiCallLog.objects.get(pk=chat.call_log_id).bid is None
    end = timezone.now() + timedelta(minutes=1)
    bid_tokens = 120 + (estimated.usage.input_tokens or 0)
    assert tokens_used(start, end) == bid_tokens + 10
    assert tokens_used(start, end, connector_id=conn.connector_id) == bid_tokens + 10
    assert tokens_used(start, end, project_id=bid.project_id) == bid_tokens


def test_b27a_gate_and_logging(team: Team) -> None:
    """The gate refuses before any call; the log holds the template, slot hashes and usage."""
    bid, conn = _bid(team, "SAMPLE-B27-GATE"), _connector().as_connector()
    client = FakeClient([])
    with pytest.raises(DataGateError, match="needs a bid"):
        _gateway(team, client, conn).run(TASK, None, AiInput(), team.estimator)
    with pytest.raises(DataGateError, match="data-approval"):
        _gateway(team, client, conn, approved=False).run(TASK, bid, AiInput(), team.estimator)
    cui = frozenset({InformationCategory.CUI})
    with pytest.raises(DataGateError, match="CUI/ITAR"):
        _gateway(team, client, conn, categories=cui).run(TASK, bid, AiInput(), team.estimator)
    with pytest.raises(DataGateError, match="may not receive"):
        _gateway(team, client, conn, categories=cui).run(
            TASK, bid, AiInput(categories=cui), team.estimator
        )
    with pytest.raises(DataGateError, match="image input"):
        _gateway(team, client, conn).run(TASK, bid, AiInput(images=(b"SAMPLE",)), team.estimator)
    with pytest.raises(DataGateError, match="supplier"):
        _gateway(team, client, conn).run(
            TASK, bid, AiInput(supplier="SAMPLE A", quote_suppliers=("SAMPLE B",)), team.estimator
        )
    gated = Template(gate_slots=frozenset({"sheet"}))
    with pytest.raises(MissingGateInputs) as missing:
        _gateway(team, client, conn, template=gated).run(TASK, bid, AiInput(), team.estimator)
    assert missing.value.slots == ("sheet",)
    disabled = AiConnector.objects.get(pk=conn.connector_id)
    disabled.is_default, disabled.enabled = False, False
    disabled.save()
    with pytest.raises(DataGateError, match="No enabled"):
        _gateway(team, client, conn).run(TASK, bid, AiInput(), team.estimator)
    assert client.calls == 0 and not AiCallLog.objects.exists()

    template = Template()
    proposal = _gateway(team, FakeClient([_ok()]), conn, template=template).run(
        TASK, bid, AiInput(slots={"scope": "SAMPLE scope"}), team.estimator, connector=conn
    )
    assert template.seen[0]["sheet"] == json.dumps(UNKNOWN_SLOT, sort_keys=True)
    log = AiCallLog.objects.get(pk=proposal.call_log_id)
    assert (log.task_id, log.template_id, log.template_version, log.prompt_version) == (
        "EST-99",
        "TPL-SAMPLE",
        "1.0",
        "SP-SAMPLE",
    )
    assert set(log.input_hashes) == {"scope", "sheet"} and log.bid_id == bid.bid_id
    assert (log.model, log.service, log.request_hash) == (
        "sample-model-reported",
        "Ollama",
        proposal.request_hash,
    )


def test_b27a_key_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """10.1: the key is stored encrypted, read back only through the key store, and only
    its last four characters are shown; no host secret = nothing stored."""
    row = _connector(service=Service.OPENAI.value, base_url="", data_location="Cloud")
    key = "SAMPLE-not-a-real-key-1234"  # pragma: allowlist secret (SAMPLE)
    monkeypatch.delenv(keys.KEY_FILE_ENV, raising=False)
    with pytest.raises(keys.KeyFileMissing):
        keys.store_key(row, key)
    secret = tmp_path / "ai-key"
    secret.write_bytes(Fernet.generate_key())
    monkeypatch.setenv(keys.KEY_FILE_ENV, str(secret))
    keys.store_key(row, key)
    row.refresh_from_db()
    assert key not in row.key_ciphertext and keys.last_four(row) == "1234"
    assert keys.DbKeyStore().reveal(str(row.pk)) == key
    logged = ChangeLog.objects.filter(field="key_ciphertext").values_list("new", flat=True)
    assert all(key not in (value or "") for value in logged)
    secret.write_bytes(Fernet.generate_key())
    with pytest.raises(keys.KeyUnreadable):
        keys.DbKeyStore().reveal(str(row.pk))
    keys.store_key(row, "")
    assert keys.DbKeyStore().reveal(str(row.pk)) is None and keys.last_four(row) == ""
