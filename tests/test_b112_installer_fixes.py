"""B112: installer fixes found by installing v1.0.0 on SAMPLE test hosts (Killercoda, Google Cloud).

Text checks only; the container tests in test_b04_install and test_b05a_wizard run the files.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team  # noqa: F401 (fixture)

REPO = Path(__file__).resolve().parents[1]
CADDYFILE = (REPO / "deploy" / "Caddyfile").read_text(encoding="utf-8")
INSTALL = (REPO / "installer" / "install.sh").read_text(encoding="utf-8")


def test_caddyfile_answers_clients_without_a_server_name() -> None:
    # An IP-address site gets no SNI from the browser; without default_sni Caddy had no certificate.
    head = CADDYFILE.split("(tls-self-signed)")[0]
    assert "default_sni {$BIDSUITE_HOSTNAME}" in head


def test_docker_socket_is_reset_and_started_before_the_service() -> None:
    reset = INSTALL.index("systemctl reset-failed docker.socket docker.service")
    socket = INSTALL.index("systemctl enable --now docker.socket")
    service = INSTALL.index("systemctl enable --now docker\n")
    assert reset < socket < service


def test_low_memory_is_a_warning_not_a_refusal() -> None:
    line = next(x for x in INSTALL.splitlines() if "less than 4 GiB of memory" in x)
    assert 'say "WARNING:' in line and "problems+=" not in line


@pytest.mark.django_db
def test_usability_page_hides_walkthroughs_from_administrators(team: Team) -> None:
    # Found by the Google Cloud crawl: the questionnaire still linked an Administrator to a 403.
    walk = f'href="{reverse("walkthroughs")}"'
    admin = _client(team.admin, team.admin_secret)
    assert walk not in admin.get(reverse("usability")).content.decode()
    user = _client(team.estimator, team.estimator_secret)
    assert walk in user.get(reverse("usability")).content.decode()
