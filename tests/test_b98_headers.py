"""B98: security headers, the Content Security Policy and the scanner's size limit (11.1, 4C).

SAMPLE data only. The CSP is Django's built-in one (SECURE_CSP); inline scripts and styles
carry the request's nonce. clamd's "INSTREAM size limit exceeded" answer refuses the
upload with 413 and a message to split the file, not 503 "scanner unavailable".
"""

import re
import socket
import struct
import threading
from pathlib import Path

import pytest
from django.test import Client
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b13a_upload import (  # noqa: F401  (fixtures used by name)
    URL,
    _client,
    _post,
    _refusals,
    bid,
    clamd,
)

from app.core.models import BidFile, User
from app.core.scan import ScanTooLarge, ScanUnavailable, parse_answer, scan_stream

pytestmark = pytest.mark.django_db
ROOT = Path(__file__).resolve().parent.parent


def _policy(response: object) -> str:
    return str(response["Content-Security-Policy"])  # type: ignore[index]


def test_sign_in_page_carries_the_policy_and_headers() -> None:
    response = Client().get("/accounts/login/")
    policy = _policy(response)
    for part in ("default-src 'self'", "object-src 'none'", "frame-ancestors 'none'",
                 "base-uri 'self'", "connect-src 'self'"):  # fmt: skip
        assert part in policy
    assert "unsafe-inline" not in policy
    assert response["X-Frame-Options"] == "DENY"
    assert response["X-Content-Type-Options"] == "nosniff"


def test_search_box_script_carries_the_header_nonce(bid: User) -> None:  # noqa: F811
    response = _client(bid).get(URL)
    assert response.status_code == 200
    found = re.search(r"'nonce-([^']+)'", _policy(response))
    assert found, "the policy names the nonce once a page uses it"
    body = response.content.decode()
    assert f'<script nonce="{found.group(1)}">' in body
    assert "<script>" not in body  # no inline script without the nonce


def test_size_limit_answer_is_too_large_not_unavailable() -> None:
    with pytest.raises(ScanTooLarge) as caught:
        parse_answer("INSTREAM size limit exceeded. ERROR")
    assert isinstance(caught.value, ScanUnavailable)  # still fail closed
    assert "split it" in str(caught.value)


class _LimitedClamd:
    """Reads one chunk, answers the size-limit error and closes, as clamd does."""

    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        conn, _ = self.sock.accept()
        with conn:
            conn.recv(10)
            (size,) = struct.unpack(">I", conn.recv(4))
            got = 0
            while got < size:
                got += len(conn.recv(size - got))
            conn.sendall(b"INSTREAM size limit exceeded. ERROR\0")


def test_scanner_closing_on_the_size_limit_raises_too_large(settings: SettingsWrapper) -> None:
    fake = _LimitedClamd()
    settings.BIDSUITE_SCAN_ADDRESS = f"127.0.0.1:{fake.port}"
    with pytest.raises(ScanTooLarge):
        scan_stream(b"SAMPLE" * 40000 for _ in range(40))


def test_too_large_upload_is_refused_with_413(
    bid: User,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def too_large(chunks: object) -> object:
        raise ScanTooLarge()

    monkeypatch.setattr("app.core.files.scan_stream", too_large)
    response = _post(_client(bid), "SAMPLE-big-set.pdf", b"SAMPLE")
    assert response.status_code == 413
    assert not BidFile.objects.exists()
    assert "split it" in _refusals()[0].detail["reason"]


def test_caddy_sends_hsts_and_limits_request_bodies() -> None:
    caddyfile = (ROOT / "deploy" / "Caddyfile").read_text()
    assert 'Strict-Transport-Security "max-age=31536000"' in caddyfile
    assert re.search(r"request_body\s*\{\s*max_size 250MB", caddyfile)
