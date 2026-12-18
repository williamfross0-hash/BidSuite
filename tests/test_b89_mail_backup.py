"""B89: mail server settings kept after install (security, user name, sealed password, test
email) and the backup schedule run by the host's timer (design 4B, 4.4, 7.9c, 11.1).
SAMPLE accounts, host names (example.test) and passwords only.
"""

import subprocess
from collections.abc import Iterator
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any, cast

import pytest
from cryptography.fernet import Fernet
from django.core import mail
from django.core.mail.backends.smtp import EmailBackend as SmtpBackend
from django.core.management import call_command
from django.test import Client, override_settings
from django.urls import reverse
from test_b11a_signin import _account, _full_sign_in

from app.core import backupschedule
from app.core import installsettings as inst
from app.core.companysettings import SettingRefused
from app.core.contracts import Role
from app.core.models import AuditEvent, AuditKind, ChangeLog, InstallSettingKey, User
from app.core.secretbox import KEY_FILE_ENV

pytestmark = pytest.mark.django_db
K = InstallSettingKey
ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PASSWORD = "SAMPLE-smtp-pass-1"  # noqa: S105 (made up for this test)  # pragma: allowlist secret
SMTP = "django.core.mail.backends.smtp.EmailBackend"


@pytest.fixture
def key_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    path = tmp_path / "ai_key"
    path.write_bytes(Fernet.generate_key())
    monkeypatch.setenv(KEY_FILE_ENV, str(path))
    yield path


def _admin() -> tuple[User, Client]:
    user, secret = _account("admin", role=Role.ADMINISTRATOR)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _save_on(admin: User, **extra: Any) -> None:
    inst.save_email(admin, "smtp.example.test", "587", "bids@example.test", "SAMPLE: on", **extra)


def test_password_is_sealed_and_never_shown(key_file: Path) -> None:
    admin, client = _admin()
    post = {
        "section": "email",
        "server": "smtp.example.test",
        "port": "587",
        "security": "STARTTLS",
        "username": "sample-sender",
        "password": SAMPLE_PASSWORD,
        "address": "bids@example.test",
        "reason": "SAMPLE: email on",
    }
    assert client.post(reverse("install_settings"), post).status_code == 302
    smtp = inst.email_settings()
    assert (smtp.security, smtp.username, smtp.password_set) == ("STARTTLS", "sample-sender", True)
    assert SAMPLE_PASSWORD not in smtp.password_sealed
    page = client.get(reverse("install_settings")).content.decode()
    assert SAMPLE_PASSWORD not in page and smtp.password_sealed not in page
    assert "set (hidden)" in page and "a password is stored" in page
    events = AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION, detail__action="email settings saved"
    )
    assert events.get().detail["changed"][K.SMTP_PASSWORD] == "(set)"
    assert not ChangeLog.objects.filter(new__contains=SAMPLE_PASSWORD).exists()
    with override_settings(EMAIL_BACKEND=SMTP):
        backend = cast(SmtpBackend, inst.mail_backend("sample"))
    assert (backend.host, backend.port, backend.use_tls, backend.use_ssl) == (
        "smtp.example.test", 587, True, False
    )  # fmt: skip
    assert (backend.username, backend.password) == ("sample-sender", SAMPLE_PASSWORD)
    # A blank password keeps the stored one; Remove clears it; no user name clears it too.
    _save_on(admin, security="SSL/TLS", username="sample-sender")
    assert inst.email_settings().password_sealed == smtp.password_sealed
    _save_on(admin, security="SSL/TLS", username="sample-sender", clear_password=True)
    assert not inst.email_settings().password_set
    _save_on(admin, security="SSL/TLS", username="sample-sender", password=SAMPLE_PASSWORD)
    _save_on(admin, security="SSL/TLS")
    assert not inst.email_settings().password_set and inst.email_settings().username == ""
    # No server clears every email answer.
    _save_on(admin, security="SSL/TLS", username="sample-sender", password=SAMPLE_PASSWORD)
    inst.save_email(admin, "", "", "", "SAMPLE: off")
    off = inst.email_settings()
    assert (off.enabled, off.security, off.username, off.password_set) == (False, "", "", False)


def test_email_refusals(key_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin, client = _admin()
    with pytest.raises(SettingRefused, match="user name that goes with"):
        _save_on(admin, password=SAMPLE_PASSWORD)
    with pytest.raises(SettingRefused, match="SMTP security"):
        _save_on(admin, security="Telnet")
    response = client.post(
        reverse("install_settings"),
        {"section": "email", "server": "smtp.example.test", "port": "587", "security": "None",
         "username": "u", "password": SAMPLE_PASSWORD, "address": "bad", "reason": "SAMPLE"},
    )  # fmt: skip
    assert response.status_code == 400 and SAMPLE_PASSWORD not in response.content.decode()
    monkeypatch.delenv(KEY_FILE_ENV)
    with pytest.raises(SettingRefused, match="secret key file is missing"):
        _save_on(admin, username="u", password=SAMPLE_PASSWORD)


def test_send_test_email(key_file: Path) -> None:
    admin, client = _admin()
    url = reverse("install_settings")
    page = client.get(url).content.decode()
    assert "Send test email" in page
    refused = client.post(url, {"section": "test", "to": "admin@example.test"})
    assert refused.status_code == 400 and "save an SMTP server first" in refused.content.decode()
    _save_on(admin)
    response = client.post(url, {"section": "test", "to": "admin@example.test"})
    assert response.status_code == 200
    assert "Test email: sent to admin@example.test" in response.content.decode()
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["admin@example.test"]
    assert mail.outbox[0].from_email == "bids@example.test"
    event = AuditEvent.objects.get(detail__action="test email")
    assert event.detail["result"] == "sent to admin@example.test"
    user, secret = _account("plain")
    other = Client()
    assert _full_sign_in(other, user, secret)
    assert other.post(url, {"section": "test", "to": "a@example.test"}).status_code == 403


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def test_backup_schedule_decides_when_due() -> None:
    admin, _ = _account("admin", role=Role.ADMINISTRATOR)
    decide = backupschedule.decide
    # Nightly at 02:00 (the default time), company time zone UTC.
    assert decide(_at("2026-12-17T03:00"), None).due
    assert not decide(_at("2026-12-17T03:00"), _at("2026-12-17T02:30")).due
    assert decide(_at("2026-12-17T03:00"), _at("2026-12-16T02:10")).due
    assert not decide(_at("2026-12-17T01:00"), _at("2026-12-16T02:10")).due
    inst.save_backup(admin, "Weekly (Sunday)", "/mnt/sample-second", "SAMPLE", at="23:30")
    # 2026-12-13 is a Sunday.
    assert backupschedule.last_slot(_at("2026-12-17T03:00")) == _at("2026-12-13T23:30")
    assert not decide(_at("2026-12-17T03:00"), _at("2026-12-14T00:00")).due
    assert decide(_at("2026-12-20T23:31"), _at("2026-12-14T00:00")).due
    assert decide(_at("2026-12-17T03:00"), None).location == "/mnt/sample-second"
    off = "Off (backups only when an Administrator runs one)"
    inst.save_backup(admin, off, "", "SAMPLE: off")
    assert not decide(_at("2026-12-17T03:00"), None).due
    with pytest.raises(SettingRefused, match="HH:MM"):
        inst.save_backup(admin, "Nightly", "", "SAMPLE", at="25:00")


def test_backup_due_command_and_record() -> None:
    _, client = _admin()
    out = StringIO()
    call_command("backup_due", "--newest", "none", stdout=out)
    assert out.getvalue().splitlines()[0] == "due" and out.getvalue().endswith("location=\n")
    out = StringIO()
    call_command("backup_due", "--newest", str(datetime.now(UTC).timestamp()), stdout=out)
    assert out.getvalue().splitlines()[0] == "not due"
    call_command("backup_due", "--record", "ok: bidsuite-SAMPLE.tar.age", stdout=StringIO())
    body = client.get(reverse("backups")).content.decode()
    assert "ok: bidsuite-SAMPLE.tar.age" in body


def test_host_runs_the_schedule() -> None:
    script = (ROOT / "installer" / "bidsuite.sh").read_text(encoding="utf-8")
    install = (ROOT / "installer" / "install.sh").read_text(encoding="utf-8")
    assert "scheduled-backup) cmd_scheduled_backup ;;" in script
    assert "manage.py backup_due --newest" in script and "backup_due --record" in script
    timer = install.split("<<TIMER", 1)[1].split("\nTIMER\n", 1)[0]
    assert "OnCalendar=*:0/15" in timer and "Persistent=true" in timer
    assert "systemctl enable --now bidsuite-backup.timer" in install
    usage = subprocess.run(  # noqa: S603
        ["bash", str(ROOT / "installer" / "bidsuite.sh")],  # noqa: S607
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert usage.returncode == 2 and "bidsuite scheduled-backup" in usage.stderr


def test_configuration_review_page() -> None:
    _, client = _admin()
    url = reverse("config_review")
    body = client.get(url).content.decode()
    for text in (
        "Values you can review and change",
        "Shipped as Not verified",
        "Fixed when BidSuite is built (read-only)",
        "needs a new BidSuite release",
        reverse("install_settings"),
        reverse("ai_connectors"),
        reverse("thresholds"),
    ):
        assert text in body
    assert "Approval threshold tiers" in body or "threshold" in body  # a missing input
    assert url in client.get(reverse("administration")).content.decode()
    user, secret = _account("plain")
    other = Client()
    assert _full_sign_in(other, user, secret)
    assert other.get(url).status_code == 403


def test_failed_backup_waits_an_hour() -> None:
    call_command("backup_due", "--record", "failed: SAMPLE disk full", stdout=StringIO())
    now = datetime.now(UTC)
    assert not backupschedule.decide(now, None).due
    assert backupschedule.decide(now + backupschedule.RETRY_AFTER, None).due


def test_host_guards_the_second_copy(tmp_path: Path) -> None:
    script = (ROOT / "installer" / "bidsuite.sh").read_text(encoding="utf-8")
    assert "flock -n 9" in script and "export BIDSUITE_LOCKED=1" in script
    install = (ROOT / "installer" / "install.sh").read_text(encoding="utf-8")
    assert "Requisite=bidsuite.service" in install and "TimeoutStartSec=3h" in install
    backup = tmp_path / "bidsuite-SAMPLE.tar.age"
    backup.write_bytes(b"SAMPLE")
    for location, words in (
        ("relative/folder", "not a folder path"),
        (str(tmp_path / "missing"), "is not a folder on this host"),
        (str(tmp_path), "is not allowed as a second location"),
    ):
        done = subprocess.run(  # noqa: S603
            [  # noqa: S607
                "bash", "-c", '. "$0"; second_copy "$1" "$2"',
                str(ROOT / "installer" / "bidsuite.sh"), str(backup), location,
            ],
            capture_output=True, text=True, check=False, env={"BIDSUITE_CMD_SOURCED": "1",
                                                              "PATH": "/usr/bin:/bin"},
        )  # fmt: skip
        assert done.returncode == 1 and words in done.stdout, done.stdout + done.stderr
