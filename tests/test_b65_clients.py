"""B65: provider clients (design 10.0 Services table, 10.1). AT-AI1 request shapes and AT-AI4
local connectors. The network is always a fake: FakeNet for the requests-based clients and
an httpx2.MockTransport for the openai library. Every value is SAMPLE."""

import base64
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field

import httpx2
import pytest
import requests
from test_b18a_steps import Team
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27b_registry import key_file as key_file  # noqa: F401 (fixture)

from app.ai import registry
from app.ai.clients import (
    ANTHROPIC_VERSION,
    LOCALHOST_EXPLANATION,
    AnthropicClient,
    CompatibleClient,
    OpenAIClient,
    provider_clients,
)
from app.ai.contracts import Connector, DataLocation, Service, Usage
from app.ai.models import AiConnector
from app.ai.transport import HttpResponse, ProviderError, RequestsTransport

pytestmark = pytest.mark.django_db
KEY = "SAMPLE-key-never-logged-Q7Z9"  # pragma: allowlist secret (SAMPLE)
PNG = b"\x89PNG\r\n\x1a\n" + b"SAMPLE image"
PNG_URL = "data:image/png;base64," + base64.b64encode(PNG).decode()
SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}
CHAT_ANSWER = {
    "id": "chatcmpl-SAMPLE",
    "model": "sample-model-reported",
    "choices": [{"message": {"role": "assistant", "content": '{"ok": true}'}}],
    "usage": {"prompt_tokens": 11, "completion_tokens": 3},
}
ANTHROPIC_ANSWER = {
    "id": "msg_SAMPLE",
    "model": "sample-model-reported",
    "content": [{"type": "tool_use", "id": "t1", "name": "Answer", "input": {"ok": True}}],
    "usage": {"input_tokens": 11, "output_tokens": 3},
}
RESPONSES_ANSWER = {
    "id": "resp_SAMPLE",
    "object": "response",
    "created_at": 0,
    "status": "completed",
    "model": "sample-model-reported",
    "output": [
        {
            "type": "message",
            "id": "msg_SAMPLE",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": '{"ok": true}', "annotations": []}],
        }
    ],
    "parallel_tool_calls": False,
    "tool_choice": "auto",
    "tools": [],
    "usage": {
        "input_tokens": 11,
        "output_tokens": 3,
        "total_tokens": 14,
        "input_tokens_details": {"cached_tokens": 0},
        "output_tokens_details": {"reasoning_tokens": 0},
    },
}


@dataclass
class Sent:
    url: str
    headers: dict[str, str]
    body: dict[str, object]


@dataclass
class FakeNet:
    """A fake Transport: records every request and answers with the queued responses, else
    a SAMPLE OpenAI-compatible answer carrying content (or the SAMPLE Anthropic answer)."""

    answers: list[HttpResponse] = field(default_factory=list)
    sent: list[Sent] = field(default_factory=list)
    content: str = '{"ok": true}'

    def post(
        self, url: str, headers: Mapping[str, str], body: Mapping[str, object], timeout_s: int
    ) -> HttpResponse:
        self.sent.append(Sent(url, dict(headers), json.loads(json.dumps(body))))
        if self.answers:
            return self.answers.pop(0)
        if "/messages" in url:
            return HttpResponse(200, ANTHROPIC_ANSWER)
        message = {"role": "assistant", "content": self.content}
        return HttpResponse(200, {**CHAT_ANSWER, "choices": [{"message": message}]})


@dataclass
class FakeOpenAI:
    """An httpx2 client whose transport records the openai library's requests."""

    status: int = 200
    sent: list[httpx2.Request] = field(default_factory=list)

    def client(self) -> httpx2.Client:
        def handle(request: httpx2.Request) -> httpx2.Response:
            self.sent.append(request)
            body = RESPONSES_ANSWER if self.status == 200 else {"error": {"message": KEY}}
            return httpx2.Response(self.status, json=body)

        return httpx2.Client(transport=httpx2.MockTransport(handle))


# service → (base URL, key header, expected URL)
SHAPES: dict[Service, tuple[str, str, str]] = {
    Service.AZURE_OPENAI: (
        "https://sample-azure.example/openai/deployments/sample", "api-key",
        "https://sample-azure.example/openai/deployments/sample/chat/completions",
    ),
    Service.GEMINI: (
        "", "", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    ),
    Service.GROQ: ("", "", "https://api.groq.com/openai/v1/chat/completions"),
    Service.META: ("", "", "https://api.meta.ai/v1/chat/completions"),
    Service.HUGGING_FACE: ("", "", "https://router.huggingface.co/v1/chat/completions"),
    Service.LM_STUDIO: ("http://sample-gpu:1234/v1", "", "http://sample-gpu:1234/v1/chat/completions"),
    Service.OLLAMA: ("http://sample-gpu:11434/v1", "", "http://sample-gpu:11434/v1/chat/completions"),
    Service.OTHER: ("https://sample-other.example/v1", "", "https://sample-other.example/v1/chat/completions"),
}  # fmt: skip
# 10.0 "Structured output (default mode)": the field each service's request carries.
RESPONSE_FORMAT: dict[Service, str | None] = {
    Service.AZURE_OPENAI: "json_schema",
    Service.GEMINI: "json_object",
    Service.GROQ: "json_object",
    Service.META: None,
    Service.HUGGING_FACE: None,
    Service.LM_STUDIO: "json_schema",
    Service.OLLAMA: "json_schema",
    Service.OTHER: None,
}


def _add(team: Team, service: Service, base_url: str = "", key_header: str = "") -> Connector:
    count = AiConnector.objects.count()
    row = registry.add(
        team.admin, name=f"SAMPLE {service.value} {count}", service=service, model="sample-model",
        data_location=DataLocation.CLOUD, base_url=base_url, key=KEY, key_header=key_header,
        image_input=True,
    )  # fmt: skip
    return row.as_connector()


def _complete(client: object, connector: Connector) -> tuple[str, Usage]:
    result = client.complete(  # type: ignore[attr-defined]
        connector, "SAMPLE system", "SAMPLE text", [PNG], "Answer", SCHEMA, 30
    )
    return result.text, result.usage


def test_at_ai1_provider_request_shapes(
    team: Team, key_file: None, caplog: pytest.LogCaptureFixture
) -> None:
    """AT-AI1: with the network replaced, each service sends the documented request (URL,
    authentication header, image part and structured-output field) and the key never appears
    in a log."""
    caplog.set_level(logging.DEBUG)
    net = FakeNet()
    for service, (base, header, url) in SHAPES.items():
        connector = _add(team, service, base, header)
        text, usage = _complete(CompatibleClient(service, net), connector)
        assert (text, usage) == ('{"ok": true}', Usage(11, 3))
        sent = net.sent[-1]
        assert sent.url == url, service
        auth = {header: KEY} if header else {"Authorization": f"Bearer {KEY}"}
        assert sent.headers == auth, service
        messages = sent.body["messages"]
        assert isinstance(messages, list)
        assert messages[1]["content"][1] == {"type": "image_url", "image_url": {"url": PNG_URL}}
        kind = RESPONSE_FORMAT[service]
        response_format = sent.body.get("response_format")
        if kind is None:
            assert response_format is None and '"required": ["ok"]' in messages[0]["content"]
        else:
            assert isinstance(response_format, dict) and response_format["type"] == kind
        if kind == "json_schema":
            assert response_format["json_schema"] == {  # type: ignore[index]
                "name": "Answer", "schema": SCHEMA, "strict": True,
            }  # fmt: skip
    with pytest.raises(ValueError, match="up to 5 images"):
        CompatibleClient(Service.GROQ, net).complete(
            _add(team, Service.GROQ), "s", "t", [PNG] * 6, "Answer", SCHEMA, 30
        )

    # Anthropic: x-api-key and anthropic-version, base64 image block, one forced tool.
    connector = _add(team, Service.ANTHROPIC)
    assert _complete(AnthropicClient(transport=net), connector) == ('{"ok": true}', Usage(11, 3))
    sent = net.sent[-1]
    assert sent.url == "https://api.anthropic.com/v1/messages"
    assert sent.headers == {"x-api-key": KEY, "anthropic-version": ANTHROPIC_VERSION}
    content = sent.body["messages"][0]["content"]  # type: ignore[index]
    assert content[0] == {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": PNG_URL.split(",")[1]},
    }
    assert sent.body["tool_choice"] == {"type": "tool", "name": "Answer"}
    assert sent.body["tools"] == [{"name": "Answer", "input_schema": SCHEMA}]

    # OpenAI: the official library, Responses API, strict JSON schema, input_image, no retry.
    fake = FakeOpenAI()
    connector = _add(team, Service.OPENAI)
    assert _complete(OpenAIClient(http_client=fake.client()), connector) == (
        '{"ok": true}', Usage(11, 3),
    )  # fmt: skip
    request = fake.sent[-1]
    assert str(request.url) == "https://api.openai.com/v1/responses"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    assert body["input"][0]["content"][1] == {"type": "input_image", "image_url": PNG_URL}
    assert body["text"]["format"] == {
        "type": "json_schema", "name": "Answer", "schema": SCHEMA, "strict": True,
    }  # fmt: skip
    refusing = FakeOpenAI(status=500)
    with pytest.raises(ProviderError) as failed:
        _complete(OpenAIClient(http_client=refusing.client()), connector)
    assert len(refusing.sent) == 1  # the library made no retry of its own (10.1)

    # A refusal whose body echoes the key, and a network failure, name no key.
    echo = FakeNet([HttpResponse(401, {"error": {"message": f"bad key {KEY}"}})])
    with pytest.raises(ProviderError) as refused:
        _complete(CompatibleClient(Service.GROQ, echo), _add(team, Service.GROQ))
    transport = RequestsTransport()

    def down(*args: object, **kwargs: object) -> None:
        raise requests.ConnectionError(f"SAMPLE refused {kwargs.get('headers')}")

    transport.session.post = down  # type: ignore[method-assign,assignment]
    with pytest.raises(ProviderError) as unreachable:
        _complete(CompatibleClient(Service.META, transport), _add(team, Service.META))
    for error in (failed.value, refused.value, unreachable.value):
        assert KEY not in str(error) and error.__cause__ is None
        assert error.__context__ is None or error.__suppress_context__
    assert "HTTP 401" in str(refused.value)
    assert KEY not in caplog.text
    assert not any(KEY in str(r.args) or KEY in r.getMessage() for r in caplog.records)
    assert {s.value for s in provider_clients()} == {s.value for s in Service}


def test_at_ai4_local_connector(team: Team) -> None:
    """AT-AI4: an LM Studio or Ollama connector with a host base URL and no key passes Test
    connection with a fake server; a base URL of localhost is refused with an explanation."""
    for service, base in (
        (Service.LM_STUDIO, "http://sample-gpu:1234/v1"),
        (Service.OLLAMA, "http://sample-gpu:11434/v1"),
    ):
        net = FakeNet()
        row = registry.add(
            team.admin, name=f"SAMPLE local {service.value}", service=service,
            model="sample-model", data_location=DataLocation.ON_PREMISES, base_url=base,
        )  # fmt: skip
        assert row.key_ciphertext == ""
        assert registry.test_connection(team.admin, row, provider_clients(net), 30)
        row.refresh_from_db()
        assert row.last_test_ok is True
        assert net.sent[0].url == base + "/chat/completions"
        assert net.sent[0].headers == {}  # no key, no authentication header
        assert net.sent[0].body["messages"][0]["role"] == "system"  # type: ignore[index]
        for local in ("localhost", "127.0.0.1", "[::1]", "0.0.0.0", "gpu.localhost"):  # noqa: S104
            with pytest.raises(registry.RegistryRefused) as refused:
                registry.add(
                    team.admin, name="SAMPLE refused", service=service, model="sample-model",
                    data_location=DataLocation.ON_PREMISES,
                    base_url=base.replace("sample-gpu", local),
                )  # fmt: skip
            assert str(refused.value) == LOCALHOST_EXPLANATION
            assert "localhost is the container itself" in str(refused.value)
    # A row that already names localhost fails Test connection without reaching the network.
    net = FakeNet()
    row = AiConnector.objects.create(
        name="SAMPLE old local", service=Service.OLLAMA.value, model="sample-model",
        base_url="http://localhost:11434/v1", output_mode="schema",
        image_input=False, data_location="On premises",
    )  # fmt: skip
    assert not registry.test_connection(team.admin, row, provider_clients(net), 30)
    assert net.sent == []
