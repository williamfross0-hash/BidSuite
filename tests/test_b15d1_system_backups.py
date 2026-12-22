"""B15d1: Administration -> System and Backups, host-level 4B answers shown read-only
(design 4.3, 4.4, 4A, 4B, Appendix B PD-01).

SAMPLE accounts, SAMPLE SSO values and a SAMPLE clamd on 127.0.0.1 only.
"""

import dataclasses
import platform
import socket
import threading
from collections.abc import Iterator
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
import test_b11b_sso as b11b
from django.test import Client
from django.urls import reverse
from test_b11a_signin import _account, _full_sign_in

from app.config.logforward import ForwardTarget
from app.config.signin import SignInMode, load_sso
from app.core import defaults, system
from app.core.contracts import Role
from app.core.models import User

pytestmark = pytest.mark.django_db


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _cells(rows: list[system.ComponentRow]) -> dict[str, system.ComponentRow]:
    return {row.component: row for row in rows}


@pytest.fixture
def clamd() -> Iterator[str]:
    """A SAMPLE clamd that answers the VERSION command once per connection."""
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]

    def serve() -> None:
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                if conn.recv(64) == b"zVERSION\0":
                    conn.sendall(b"ClamAV 9.9.9/12345/Sun Nov 29 00:00:00 2026\0")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield f"127.0.0.1:{port}"
    server.close()


def test_system_page_shows_versions_with_unknown_for_what_the_app_cannot_confirm(
    settings: Any, clamd: str
) -> None:
    settings.BIDSUITE_SCAN_ADDRESS = clamd
    _, admin = _signed_in("admin", Role.ADMINISTRATOR)
    page = admin.get(reverse("system"))
    assert page.status_code == 200
    rows = _cells(page.context["components"])
    # The components the release manifest lists (deploy/components.json), in its order.
    assert list(rows) == [
        "BidSuite release (bidsuite-app image)",
        "Python",
        "Django",
        "gunicorn",
        "psycopg",
        "Caddy",
        "PostgreSQL",
        "ClamAV",
    ]
    assert rows["Python"].running == platform.python_version()
    for name in ("Django", "gunicorn", "psycopg"):
        assert rows[name].running == metadata.version(name)
    assert rows["ClamAV"].running == "9.9.9"
    # Tests run on SQLite: the PostgreSQL version cannot be confirmed.
    assert rows["PostgreSQL"].running == "Unknown"
    for name in ("BidSuite release (bidsuite-app image)", "Caddy"):
        assert rows[name].running == "Unknown"
        assert system.VERSIONS_CMD in rows[name].how
    # 4.3 newest available, support end and update waiting: never guessed.
    for row in rows.values():
        assert (row.newest, row.support_end, row.update_waiting) == ("Unknown",) * 3
    assert system.VERSIONS_CMD in page.content.decode()


def test_clamav_reads_unknown_when_the_scan_container_does_not_answer(settings: Any) -> None:
    unused = socket.create_server(("127.0.0.1", 0))
    port = unused.getsockname()[1]
    unused.close()
    settings.BIDSUITE_SCAN_ADDRESS = f"127.0.0.1:{port}"
    assert system.clamav_version().running == "Unknown"
    settings.BIDSUITE_SCAN_ADDRESS = "not-an-address"
    assert system.clamav_version().running == "Unknown"


def test_host_answers_listed_read_only_without_secrets(settings: Any, tmp_path: Path) -> None:
    env = b11b._env(tmp_path)
    secret = Path(env["BIDSUITE_SSO_CLIENT_SECRET_FILE"]).read_text(encoding="utf-8")
    settings.BIDSUITE_SIGNIN = dataclasses.replace(settings.BIDSUITE_SIGNIN, mode=SignInMode.BOTH)
    settings.BIDSUITE_SSO = load_sso(env, SignInMode.BOTH)
    settings.BIDSUITE_LOG_FORWARD_TARGET = ForwardTarget("syslog.sample.invalid", 514, "tcp")
    _, admin = _signed_in("admin", Role.ADMINISTRATOR)
    page = admin.get(reverse("system"))
    answers = {h.answer: h.value for h in page.context["host"]}
    policy = settings.BIDSUITE_SIGNIN
    assert answers["Site address"] == settings.ALLOWED_HOSTS[0]
    assert answers["TLS mode"].startswith("Unknown")
    assert answers["Security profile"] == str(policy.profile)
    assert answers["Sign-in mode"] == "both"
    assert answers["Session idle limit"] == f"{policy.idle_minutes} minutes"
    assert answers["Session end"] == f"{policy.session_end_minutes} minutes"
    assert answers["Lockout after failed sign-ins"] == str(policy.lockout_failures)
    assert answers["Log forwarding"] == "TCP syslog to syslog.sample.invalid:514"
    assert answers["SSO issuer"] == b11b.ISSUER
    assert answers["SSO client ID"] == b11b.CLIENT_ID
    assert answers["SSO Administrators group"] == b11b.G_ADMIN
    assert answers["SSO group for Estimating"] == b11b.G_EST
    body = page.content.decode()
    assert secret not in body
    assert "installer block adds the logged command" in body
    # Read-only: the page offers no form and refuses a POST.
    assert "<form" not in body.split("<main", 1)[1]
    assert admin.post(reverse("system"), {}).status_code == 405


def test_local_only_install_lists_no_sso_and_forwarding_off() -> None:
    answers = {h.answer: h.value for h in system.host_answers()}
    assert answers["Single sign-on"] == "Not used (local accounts only)"
    assert answers["Log forwarding"].startswith("Off")


def test_backups_page_shows_4_4_and_pd01_in_force() -> None:
    admin_user, admin = _signed_in("admin", Role.ADMINISTRATOR)
    page = admin.get(reverse("backups"))
    assert page.status_code == 200
    body = page.content.decode()
    assert defaults.value("PD-01") in body
    assert "(Appendix B PD-01, Setting)" in body
    for text in (
        "/srv/bidsuite/backups",
        "encrypted",
        "sudo bidsuite backup",
        "sudo bidsuite restore FILE",
        "sudo bidsuite status",
    ):
        assert text in body
    assert "<form" not in body.split("<main", 1)[1]
    # PD-01 is a Setting: a change on the Defaults page shows here at once.
    defaults.change(admin_user, "PD-01", "SAMPLE: lose at most 12 hours", "SAMPLE reason")
    assert "SAMPLE: lose at most 12 hours" in admin.get(reverse("backups")).content.decode()


@pytest.mark.parametrize("name", ["system", "backups"])
def test_only_administrators_open_the_pages(name: str) -> None:
    url = reverse(name)
    signed_out = Client().get(url)
    assert signed_out.status_code == 302 and "login" in signed_out["Location"]
    _, user = _signed_in("sample-user")
    assert user.get(url).status_code == 403
    _, admin = _signed_in("admin", Role.ADMINISTRATOR)
    assert admin.get(url).status_code == 200
    assert url in admin.get(reverse("administration")).content.decode()
