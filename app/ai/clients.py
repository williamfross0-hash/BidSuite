"""Provider clients for the ten connector services (design 10.0 Services table, 10.1; B65).

Each client satisfies app.ai.contracts.ProviderClient. Only the gateway and the registry's
Test connection call them; no other module imports a provider library (CLAUDE.md 5).
Keys are read only through a KeyStore (DbKeyStore by default), at call time, and never
logged or put in an exception. Usage is the service's report, else None counts (the
gateway then counts its pre-run estimate, 10.5). No client retries (10.1).

Every request shape here comes from the 10.0 table and is Not verified until a real Test
connection succeeds on site.
"""

import base64
import ipaddress
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx2
import openai

from app.ai.contracts import (
    BASE_URL_REQUIRED,
    Connector,
    KeyStore,
    OutputMode,
    ProviderClient,
    ProviderResult,
    Service,
    Usage,
)
from app.ai.keys import DbKeyStore
from app.ai.transport import HttpResponse, ProviderError, RequestsTransport, Transport

# 10.0 Services table, default base URLs (Not verified). OpenAI uses the library's default.
# Azure OpenAI, LM Studio, Ollama and Other have none: the connector's base URL is used.
# TODO(design): Gemini uses the OpenAI-compatible base 10.0 states; the native
# generateContent path (x-goog-api-key, responseMimeType) is not built.
DEFAULT_BASE_URL: Mapping[Service, str] = {
    Service.ANTHROPIC: "https://api.anthropic.com/v1",
    Service.GEMINI: "https://generativelanguage.googleapis.com/v1beta/openai",
    Service.GROQ: "https://api.groq.com/openai/v1",
    Service.META: "https://api.meta.ai/v1",
    Service.HUGGING_FACE: "https://router.huggingface.co/v1",
}
# TODO(design): 10.0 names the anthropic-version header but not its value (B65 Q1): the value
# Anthropic documents, Not verified.
ANTHROPIC_VERSION = "2023-06-01"
# TODO(design): the Anthropic Messages API needs max_tokens; the design gives none (B65 Q2).
ANTHROPIC_MAX_TOKENS = 4096
GROQ_MAX_IMAGES = 5  # 10.0 "Vision models only; up to 5 images per request"
LOCALHOST_EXPLANATION = (
    "The base URL names localhost. The worker container calls the server over the network, "
    "and inside the container localhost is the container itself: name the computer that runs "
    "the server (10.0 Local servers)."
)


class BaseUrlRefused(ValueError):
    """A connector's base URL cannot be used; the message explains why."""


def check_base_url(service: Service, base_url: str) -> None:
    """Refuse a missing required base URL, a scheme other than http(s), and localhost."""
    if not base_url:
        if service in BASE_URL_REQUIRED:
            raise BaseUrlRefused(f"{service.value} needs a base URL (10.0).")
        return
    parts = urlsplit(base_url)
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not host:
        raise BaseUrlRefused("The base URL must be an http:// or https:// address (10.0).")
    if host == "localhost" or host.endswith(".localhost"):
        raise BaseUrlRefused(LOCALHOST_EXPLANATION)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return
    if address.is_loopback or address.is_unspecified:
        raise BaseUrlRefused(LOCALHOST_EXPLANATION)


def _base(connector: Connector) -> str:
    check_base_url(connector.service, connector.base_url)
    return (connector.base_url or DEFAULT_BASE_URL.get(connector.service, "")).rstrip("/")


def _media_type(image: bytes) -> str:
    for magic, kind in (
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"GIF8", "image/gif"),
    ):
        if image.startswith(magic):
            return kind
    if image[:4] == b"RIFF" and image[8:12] == b"WEBP":
        return "image/webp"
    # TODO(design): 10.0 names no image formats; PNG, JPEG, GIF and WebP are sent (B65 Q7).
    raise ValueError("Unrecognised image type: send PNG, JPEG, GIF or WebP page images.")


def _data_url(image: bytes) -> str:
    return f"data:{_media_type(image)};base64,{base64.b64encode(image).decode()}"


def _schema_text(system: str, schema: Mapping[str, object]) -> str:
    """Prompt (and json) mode: the schema in the prompt only (10.0)."""
    return f"{system}\n\nAnswer with one JSON object that matches this JSON schema:\n" + (
        json.dumps(schema, sort_keys=True)
    )


EMPTY_HINT = 'Use "" when there is none.'


def strict_schema(schema: Mapping[str, object]) -> dict[str, object]:
    """The task schema in the form OpenAI's strict mode accepts (10.0 "strict JSON schema";
    B142, BS-047): every object lists all its fields as required and allows no others, no
    defaults, and nothing beside a $ref. A field that may be left empty is still answered: null
    where the schema allows null, else "" where that is its default. The gateway checks every
    answer against the task's own schema, which this does not change."""

    def node(value: Mapping[str, object]) -> dict[str, object]:
        if "$ref" in value and "$defs" not in value:
            return {"$ref": value["$ref"]}
        out: dict[str, object] = {k: v for k, v in value.items() if k != "default"}
        if value.get("default") == "":
            out["description"] = f"{value.get('description', '')} {EMPTY_HINT}".strip()
        for group in ("properties", "$defs"):
            members = value.get(group)
            if isinstance(members, Mapping):
                out[group] = {k: node(v) for k, v in members.items()}
        items, choices = value.get("items"), value.get("anyOf")
        if isinstance(items, Mapping):
            out["items"] = node(items)
        if isinstance(choices, list):
            out["anyOf"] = [node(c) for c in choices]
        if value.get("type") == "object":
            fields = out.setdefault("properties", {})
            out["required"] = list(fields) if isinstance(fields, dict) else []
            out["additionalProperties"] = False
        return out

    return node(schema)


def _count(report: object, name: str) -> int | None:
    value = report.get(name) if isinstance(report, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _body(service: Service, answer: HttpResponse) -> dict[str, object]:
    if not 200 <= answer.status < 300:
        raise ProviderError(service.value, answer.status, "the service refused the request")
    if not isinstance(answer.body, dict):
        raise ProviderError(service.value, answer.status, "the answer was not JSON")
    return answer.body


@dataclass
class _RequestsClient:
    service: Service
    transport: Transport = field(default_factory=RequestsTransport)
    keys: KeyStore = field(default_factory=DbKeyStore)

    def _auth(self, connector: Connector) -> dict[str, str]:
        key = self.keys.reveal(connector.connector_id)
        if not key:
            return {}  # 10.0: a local server may have no key
        if connector.key_header:
            return {connector.key_header: key}
        return {"Authorization": f"Bearer {key}"}


@dataclass
class CompatibleClient(_RequestsClient):
    """OpenAI-compatible POST {base}/chat/completions: Groq, Meta, Hugging Face, LM Studio,
    Ollama, Other, Gemini (its OpenAI-compatible base) and Azure OpenAI.
    TODO(design): 10.0 leaves Azure's path "Not verified until build": the Other
    OpenAI-compatible path with the deployment's URL and key header api-key (B65 Q5)."""

    def _send(
        self, connector: Connector, messages: list[dict[str, object]], extra: dict[str, object],
        timeout_s: int,
    ) -> ProviderResult:  # fmt: skip
        url = _base(connector) + "/chat/completions"
        body: dict[str, object] = {"model": connector.model, "messages": messages, **extra}
        data = _body(self.service, self.transport.post(url, self._auth(connector), body, timeout_s))
        choices = data.get("choices")
        try:
            text = choices[0]["message"]["content"] if isinstance(choices, list) else None
        except KeyError, IndexError, TypeError:
            text = None
        if text is None:
            raise ProviderError(self.service.value, 200, "the answer had no message")
        report = data.get("usage")
        usage = Usage(_count(report, "prompt_tokens"), _count(report, "completion_tokens"))
        model = data.get("model")
        return ProviderResult(
            str(text or ""),
            usage,
            model if isinstance(model, str) and model else connector.model,
            str(data["id"]) if data.get("id") else None,
        )

    def complete(
        self, connector: Connector, system: str, user_text: str, images: list[bytes],
        schema_name: str, schema: dict[str, object], timeout_s: int,
    ) -> ProviderResult:  # fmt: skip
        if self.service is Service.GROQ and len(images) > GROQ_MAX_IMAGES:
            raise ValueError(f"Groq takes up to {GROQ_MAX_IMAGES} images per request (10.0).")
        content: object = user_text
        if images:
            content = [{"type": "text", "text": user_text}] + [
                {"type": "image_url", "image_url": {"url": _data_url(i)}} for i in images
            ]
        extra: dict[str, object] = {}
        if connector.output_mode is OutputMode.SCHEMA:
            spec = {"name": schema_name, "schema": strict_schema(schema), "strict": True}
            extra["response_format"] = {"type": "json_schema", "json_schema": spec}
        else:
            system = _schema_text(system, schema)
            if connector.output_mode is OutputMode.JSON:
                extra["response_format"] = {"type": "json_object"}
        messages: list[dict[str, object]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": content},
        ]
        return self._send(connector, messages, extra, timeout_s)

    def chat(
        self, connector: Connector, system: str, messages: list[dict[str, str]], timeout_s: int
    ) -> ProviderResult:
        sent: list[dict[str, object]] = [{"role": "system", "content": system}]
        sent += [dict(m) for m in messages]
        return self._send(connector, sent, {}, timeout_s)


@dataclass
class AnthropicClient(_RequestsClient):
    """POST {base}/messages with x-api-key and anthropic-version (10.0).
    TODO(design): 10.0 "which one is chosen at build": schema mode is one forced tool whose
    input schema is the task schema (B65 Q3)."""

    service: Service = Service.ANTHROPIC

    def _send(
        self, connector: Connector, body: dict[str, object], timeout_s: int
    ) -> ProviderResult:
        key = self.keys.reveal(connector.connector_id) or ""
        headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
        body = {"model": connector.model, "max_tokens": ANTHROPIC_MAX_TOKENS, **body}
        answer = self.transport.post(_base(connector) + "/messages", headers, body, timeout_s)
        data = _body(self.service, answer)
        blocks = data.get("content")
        if not isinstance(blocks, list):
            raise ProviderError(self.service.value, 200, "the answer had no content")
        tool = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use"]
        if tool:
            text = json.dumps(tool[0].get("input"), sort_keys=True)
        else:
            text = "".join(
                str(b.get("text", "")) for b in blocks if isinstance(b, dict)
                and b.get("type") == "text"
            )  # fmt: skip
        report = data.get("usage")
        model = data.get("model")
        return ProviderResult(
            text,
            Usage(_count(report, "input_tokens"), _count(report, "output_tokens")),
            model if isinstance(model, str) and model else connector.model,
            str(data["id"]) if data.get("id") else None,
        )

    def complete(
        self, connector: Connector, system: str, user_text: str, images: list[bytes],
        schema_name: str, schema: dict[str, object], timeout_s: int,
    ) -> ProviderResult:  # fmt: skip
        content: list[dict[str, object]] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": _media_type(i),
                    "data": base64.b64encode(i).decode(),
                },
            }
            for i in images
        ]
        content.append({"type": "text", "text": user_text})
        body: dict[str, object] = {"messages": [{"role": "user", "content": content}]}
        if connector.output_mode is OutputMode.SCHEMA:
            body["system"] = system
            body["tools"] = [{"name": schema_name, "input_schema": schema}]
            body["tool_choice"] = {"type": "tool", "name": schema_name}
        else:
            body["system"] = _schema_text(system, schema)
        return self._send(connector, body, timeout_s)

    def chat(
        self, connector: Connector, system: str, messages: list[dict[str, str]], timeout_s: int
    ) -> ProviderResult:
        return self._send(connector, {"system": system, "messages": messages}, timeout_s)


@dataclass
class OpenAIClient:
    """OpenAI through the official openai library, Responses API (10.0), retries off (10.1).
    http_client: the library's HTTP client; tests pass one with a fake transport.
    TODO(design): the design does not say whether responses are stored by OpenAI (store);
    the library's default is sent (B65 Q6)."""

    keys: KeyStore = field(default_factory=DbKeyStore)
    http_client: httpx2.Client | None = None

    def _call(self, connector: Connector, timeout_s: int, **request: object) -> ProviderResult:
        check_base_url(connector.service, connector.base_url)
        key = self.keys.reveal(connector.connector_id) or ""
        headers = {connector.key_header: key} if connector.key_header else None
        client = openai.OpenAI(
            api_key=key, base_url=connector.base_url or None, max_retries=0,
            timeout=timeout_s, http_client=self.http_client, default_headers=headers,
        )  # fmt: skip
        try:
            answer = client.responses.create(model=connector.model, **request)  # type: ignore[call-overload]
        except openai.APIStatusError as error:
            raise ProviderError(Service.OPENAI.value, error.status_code, "refused") from None
        except openai.OpenAIError as error:
            raise ProviderError(Service.OPENAI.value, None, type(error).__name__) from None
        finally:
            if self.http_client is None:
                client.close()
        usage = answer.usage
        return ProviderResult(
            answer.output_text,
            Usage(usage.input_tokens, usage.output_tokens) if usage else Usage(None, None),
            answer.model or connector.model,
            answer.id or None,
        )

    def complete(
        self, connector: Connector, system: str, user_text: str, images: list[bytes],
        schema_name: str, schema: dict[str, object], timeout_s: int,
    ) -> ProviderResult:  # fmt: skip
        content: list[dict[str, object]] = [{"type": "input_text", "text": user_text}]
        content += [{"type": "input_image", "image_url": _data_url(i)} for i in images]
        request: dict[str, object] = {"input": [{"role": "user", "content": content}]}
        if connector.output_mode is OutputMode.SCHEMA:
            fmt = {
                "type": "json_schema", "name": schema_name, "schema": strict_schema(schema),
                "strict": True,
            }  # fmt: skip
            request["text"] = {"format": fmt}
        else:
            system = _schema_text(system, schema)
            if connector.output_mode is OutputMode.JSON:
                request["text"] = {"format": {"type": "json_object"}}
        return self._call(connector, timeout_s, instructions=system, **request)

    def chat(
        self, connector: Connector, system: str, messages: list[dict[str, str]], timeout_s: int
    ) -> ProviderResult:
        return self._call(connector, timeout_s, instructions=system, input=list(messages))


def provider_clients(
    transport: Transport | None = None,
    keys: KeyStore | None = None,
    openai_http: httpx2.Client | None = None,
) -> dict[Service, ProviderClient]:
    """The clients mapping for Gateway(clients=...) and registry.test_connection."""
    net = transport or RequestsTransport()
    store = keys or DbKeyStore()
    clients: dict[Service, ProviderClient] = {
        Service.OPENAI: OpenAIClient(store, openai_http),
        Service.ANTHROPIC: AnthropicClient(transport=net, keys=store),
    }
    for service in Service:
        clients.setdefault(service, CompatibleClient(service, net, store))
    return clients
