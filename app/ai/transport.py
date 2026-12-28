"""The network seam of the provider clients (design 10.0, 10.1; B65).

The requests-based clients (Anthropic and every OpenAI-compatible service) send one JSON
POST through a Transport; tests replace it with a fake and never reach a real service.
Provider libraries never retry by themselves (10.1): the requests adapter has no retries.
A ProviderError names the service and the HTTP status only: never the key, the headers,
the request body or the service's error text (a service may echo part of the key).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

import requests
from requests.adapters import HTTPAdapter

# BS-089: what each refusal usually means, so a person knows what to fix.
MEANING = {
    400: "the service did not accept the request; check the model name and the output setting",
    401: "the key was not accepted; replace the key",
    402: "the account has no credit left; check billing with the service",
    403: "this key may not use this model; check the key's permissions",
    404: "the model or the address was not found; check the model name and the base URL",
    408: "the service took too long",
    413: "the drawing or document was too large for this service",
    429: "the account's limit or credit is used up; wait, or check billing with the service",
}


def meaning(status: int | None, reason: str) -> str:
    """Plain words for a ProviderError; empty when the status says nothing useful."""
    if status is None:
        slow = "Timeout" in reason and "Connect" not in reason
        return (
            "the service took too long to answer" if slow
            else "the service could not be reached; check the base URL and the network"
        )  # fmt: skip
    return MEANING.get(
        status, "the service has a problem; try again later" if status >= 500 else ""
    )


class ProviderError(Exception):
    """The service refused or could not be reached; the message names no secret."""

    def __init__(self, service: str, status: int | None, reason: str) -> None:
        self.service = service
        self.status = status
        where = f"HTTP {status}" if status is not None else "no response"
        self.meaning = meaning(status, reason)
        plain = f": {self.meaning}" if self.meaning else ""
        super().__init__(f"{service}: {where} ({reason}){plain}")


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: object  # the parsed JSON body, None when it was not JSON


class Transport(Protocol):
    def post(
        self, url: str, headers: Mapping[str, str], body: Mapping[str, object], timeout_s: int
    ) -> HttpResponse: ...


class RequestsTransport:
    """The real network: requests with no retries and no redirects."""

    def __init__(self) -> None:
        self.session = requests.Session()
        for prefix in ("http://", "https://"):
            self.session.mount(prefix, HTTPAdapter(max_retries=0))

    def post(
        self, url: str, headers: Mapping[str, str], body: Mapping[str, object], timeout_s: int
    ) -> HttpResponse:
        try:
            answer = self.session.post(
                url, headers=dict(headers), json=dict(body), timeout=timeout_s,
                allow_redirects=False,
            )  # fmt: skip
        except requests.RequestException as error:
            # from None: the chained exception would carry the prepared request's headers.
            raise ProviderError(url.split("/")[2], None, type(error).__name__) from None
        try:
            parsed: object = answer.json()
        except ValueError:
            parsed = None
        return HttpResponse(answer.status_code, parsed)
