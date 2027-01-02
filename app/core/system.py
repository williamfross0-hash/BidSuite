"""Administration -> System and Backups: what the running app can confirm (design 4.3, 4.4,
4B, Appendix B PD-01; B15d1).

The web container cannot run host commands and sees neither the signed release manifest
(deploy/ is not in the image), /etc/bidsuite nor /srv/bidsuite/backups (only the worker mounts
it). Every value it cannot confirm itself is shown as Unknown, with the host command that
shows it (B06a `bidsuite versions`, `status`, `backup`, `restore`).
"""

import platform
import socket
from dataclasses import dataclass
from importlib import metadata

from django.conf import settings
from django.db import connection

from app.config.signin import SignInPolicy, SsoSettings
from app.core import defaults, installsettings
from app.core.models import BackupSchedule
from app.core.scan import ScanUnavailable, scan_address

UNKNOWN = "Unknown"
VERSIONS_CMD = "sudo bidsuite versions"
# TODO(design): 4.3 "newest available, support end date and whether an update is waiting":
# the app has no copy of the release manifest and no designed way to ask for the newest
# release; a host-written status file mounted into web is a compose/installer change.
NOT_IN_APP = f"Not visible to the app: run {VERSIONS_CMD} on the host"
HOST_NOTE = (
    "Kept on the host in /etc/bidsuite and read by the app when it starts. The installer "
    "block adds the logged command that changes them (4B, B15 Q2); a change applies after "
    "the stack restarts."
)
CLAMD_TIMEOUT_SECONDS = 3.0


@dataclass(frozen=True)
class ComponentRow:
    """One System page row (4.3 "Admin view")."""

    component: str
    running: str
    how: str  # where the running version came from, or why it is Unknown
    newest: str = UNKNOWN
    support_end: str = UNKNOWN
    update_waiting: str = UNKNOWN


@dataclass(frozen=True)
class HostAnswer:
    answer: str
    value: str


def _package(name: str) -> ComponentRow:
    try:
        return ComponentRow(name, metadata.version(name), "Installed in the running app image")
    except metadata.PackageNotFoundError:
        return ComponentRow(name, UNKNOWN, "Not installed in the running app image")


def postgres_version() -> ComponentRow:
    """PostgreSQL's server version, read over the app's database connection."""
    if connection.vendor != "postgresql":
        return ComponentRow("PostgreSQL", UNKNOWN, f"The app is using {connection.vendor}")
    connection.ensure_connection()
    number = int(connection.pg_version or 0)  # type: ignore[attr-defined]
    major, minor = divmod(number, 10000)
    return ComponentRow("PostgreSQL", f"{major}.{minor}", "Reported by the database server")


def clamav_version() -> ComponentRow:
    """ClamAV's version, asked of the scan container's clamd (VERSION command)."""
    try:
        host, port = scan_address()
        with socket.create_connection((host, port), timeout=CLAMD_TIMEOUT_SECONDS) as sock:
            sock.sendall(b"zVERSION\0")
            answer = b""
            while not answer.endswith(b"\0") and len(answer) < 1024:
                chunk = sock.recv(256)
                if not chunk:
                    break
                answer += chunk
    except OSError, ScanUnavailable:
        return ComponentRow("ClamAV", UNKNOWN, "The scan container did not answer")
    text = answer.rstrip(b"\0").decode("ascii", "replace").strip()
    # clamd answers "ClamAV <version>/<signature db>/<db date>".
    if not text.startswith("ClamAV "):
        return ComponentRow("ClamAV", UNKNOWN, "The scan container's answer was not understood")
    return ComponentRow("ClamAV", text.removeprefix("ClamAV ").split("/")[0], "Reported by clamd")


def component_versions() -> list[ComponentRow]:
    """The components the release manifest lists (deploy/components.json), in its order."""
    return [
        ComponentRow("BidSuite release (bidsuite-app image)", UNKNOWN, NOT_IN_APP),
        ComponentRow("Python", platform.python_version(), "The running app process"),
        _package("Django"),
        _package("gunicorn"),
        _package("psycopg"),
        # TODO(design): 4.3 Caddy's running version: its admin API listens only inside the
        # proxy container.
        ComponentRow("Caddy", UNKNOWN, NOT_IN_APP),
        postgres_version(),
        clamav_version(),
    ]


def _minutes(value: int) -> str:
    return f"{value} minutes"


def host_answers() -> list[HostAnswer]:
    """The host-level 4B answers, read-only. Secrets are never listed."""
    policy: SignInPolicy = settings.BIDSUITE_SIGNIN
    sso: SsoSettings | None = settings.BIDSUITE_SSO
    forward = getattr(settings, "BIDSUITE_LOG_FORWARD_TARGET", None)
    hosts = list(settings.ALLOWED_HOSTS)
    rows = [
        HostAnswer("Site address", hosts[0] if hosts else UNKNOWN),
        # TODO(design): 4B "Self-signed, flagged on the admin dashboard": only the proxy
        # receives BIDSUITE_TLS_MODE, so the app cannot flag a self-signed certificate.
        HostAnswer("TLS mode", f"{UNKNOWN} (only the proxy receives it)"),
        HostAnswer("Security profile", str(policy.profile)),
        HostAnswer("Sign-in mode", str(policy.mode)),
        HostAnswer("Session idle limit", _minutes(policy.idle_minutes)),
        HostAnswer("Session end", _minutes(policy.session_end_minutes)),
        HostAnswer("Lockout after failed sign-ins", str(policy.lockout_failures)),
        HostAnswer(
            "Log forwarding",
            f"{forward.protocol.upper()} syslog to {forward.host}:{forward.port}"
            if forward
            else "Off (audit lines go to the container's standard output only)",
        ),
    ]
    if sso is None:
        rows.append(HostAnswer("Single sign-on", "Not used (local accounts only)"))
        return rows
    rows += [
        HostAnswer("SSO provider", str(sso.provider_type)),
        HostAnswer("SSO issuer", sso.issuer),
        HostAnswer("SSO client ID", sso.client_id),
        HostAnswer("SSO groups claim", sso.groups_claim),
        HostAnswer("SSO Administrators group", sso.admin_group),
    ]
    rows += [
        HostAnswer(f"SSO group for {dept.value}", group)
        for dept, group in sso.department_groups.items()
    ]
    rows.append(HostAnswer("SSO MFA claim", sso.mfa_claim or "None (the provider sends none)"))
    return rows


@dataclass(frozen=True)
class BackupFacts:
    targets: str  # Appendix B PD-01 value in force
    targets_kind: str
    targets_from: str
    schedule: str  # B15d2 install setting
    second_location: str  # B15d2 install setting, in words


def backup_facts() -> BackupFacts:
    """PD-01 as the Defaults page holds it now (Setting, 11.6), and the stored schedule and
    second location (B15d2 install settings)."""
    row = defaults.current("PD-01")
    stored = installsettings.backup_settings()
    return BackupFacts(
        row.value,
        defaults.lookup("PD-01").kind,
        f"{row.effective_from:%Y-%m-%d}",
        stored.schedule
        if stored.schedule == BackupSchedule.OFF
        else f"{stored.schedule} at {stored.at} ({settings.TIME_ZONE})",
        stored.describe_location(),
    )
