"""B15d2: Administration -> Install settings, the 4B answers kept in the app (design 4B, 4.4,
4A, 7.9c, 11.1). SAMPLE accounts and SAMPLE host names only (example.test).

11.3 tests passed in part: AT-E36, its "without SMTP, Send is disabled" part on the setting
side (email_settings().enabled); sending is the 7.9c block's.
"""

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from test_b11a_signin import _account, _full_sign_in

from app.core import installsettings as inst
from app.core.companysettings import SettingRefused
from app.core.contracts import Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    ChangeLog,
    CompanySettingChangeRefused,
    InstallSetting,
    InstallSettingKey,
    User,
)

pytestmark = pytest.mark.django_db
K = InstallSettingKey


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def test_4b_defaults_seeded() -> None:
    assert inst.erp_format() == "Generic CSV"
    email = inst.email_settings()
    assert not email.enabled and email.describe() == "No email"  # AT-E36 part: Send disabled
    backup = inst.backup_settings()
    assert backup.schedule == "Nightly" and backup.location == ""
    seeds = InstallSetting.objects.filter(changed_by="")
    assert {s.key for s in seeds} == {
        K.ERP_FORMAT,
        K.SMTP_SERVER,
        K.BACKUP_SCHEDULE,
        K.BACKUP_LOCATION,
    }


def test_all_4b_install_settings_editable_and_logged() -> None:
    """B15 Done when, for every 4B answer kept in the app: an Administrator changes it with a
    reason, it applies when saved, and each change is logged with person and reason (B12a)."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    posts = [
        {"section": "erp", "erp": "Generic accounting export", "reason": "SAMPLE: ERP change"},
        {
            "section": "email",
            "server": "smtp.example.test",
            "port": "587",
            "address": "bids@example.test",
            "reason": "SAMPLE: email on",
        },
        {
            "section": "backup",
            "schedule": "Nightly",
            "location": "/mnt/sample-second",
            "reason": "SAMPLE: second location",
        },
    ]
    for post in posts:
        response = client.post(reverse("install_settings"), post)
        assert response.status_code == 302, response.content.decode()
    assert inst.erp_format() == "Generic accounting export"
    email = inst.email_settings()
    assert email.enabled and (email.server, email.port) == ("smtp.example.test", 587)
    assert email.outbound_address == "bids@example.test"
    assert inst.backup_settings().location == "/mnt/sample-second"
    for key, value, reason in (
        (K.ERP_FORMAT, "Generic accounting export", "SAMPLE: ERP change"),
        (K.SMTP_SERVER, "smtp.example.test", "SAMPLE: email on"),
        (K.SMTP_PORT, "587", "SAMPLE: email on"),
        (K.OUTBOUND_ADDRESS, "bids@example.test", "SAMPLE: email on"),
        (K.BACKUP_LOCATION, "/mnt/sample-second", "SAMPLE: second location"),
    ):
        row = inst.version(key)
        assert row is not None and row.value == value and row.changed_by == str(admin.pk)
        log = ChangeLog.objects.get(
            record_type="core.InstallSetting", record_id=str(row.pk), field="value"
        )
        assert (log.new, log.person, log.reason) == (value, str(admin.pk), reason)
    events = AuditEvent.objects.filter(kind=AuditKind.ADMIN_ACTION, person=str(admin.pk))
    actions = {e.detail["action"] for e in events}
    assert {"ERP export format saved", "email settings saved", "backup settings saved"} <= actions
    # The schedule did not change, so no new schedule version was written.
    assert len(inst.history(K.BACKUP_SCHEDULE)) == 1
    page = client.get(reverse("install_settings")).content.decode()
    assert "template not uploaded yet" in page and "smtp.example.test:587" in page


def test_only_administrators_change_install_settings() -> None:
    url = reverse("install_settings")
    signed_out = Client().get(url)
    assert signed_out.status_code == 302 and "login" in signed_out["Location"]
    user, client = _signed_in("user")
    for role_user in (user,):
        assert client.get(url).status_code == 403
        post = {"section": "erp", "erp": "Generic accounting export", "reason": "SAMPLE"}
        assert client.post(url, post).status_code == 403
        with pytest.raises(SettingRefused) as refused:
            inst.save_erp(role_user, "Generic accounting export", "SAMPLE")
        assert refused.value.status == 403
    assert inst.erp_format() == "Generic CSV"
    _, admin = _signed_in("admin", Role.ADMINISTRATOR)
    assert url in admin.get(reverse("administration")).content.decode()


def test_earlier_versions_kept_and_listed() -> None:
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    inst.save_email(admin, "smtp.example.test", "25", "bids@example.test", "SAMPLE: on")
    inst.save_email(admin, "", "", "", "SAMPLE: back to No email")
    assert not inst.email_settings().enabled
    servers = inst.history(K.SMTP_SERVER)
    assert [v.value for v in servers] == ["", "smtp.example.test", ""]
    assert [v.reason for v in servers][:2] == ["SAMPLE: back to No email", "SAMPLE: on"]
    page = client.get(reverse("install_settings")).content.decode()
    assert "SAMPLE: on" in page and "SAMPLE: back to No email" in page and "Seeded" in page
    row = servers[1]
    row.value = "smtp.other.test"
    with pytest.raises(CompanySettingChangeRefused):
        row.save()
    with pytest.raises(CompanySettingChangeRefused):
        row.delete()


@pytest.mark.parametrize(
    ("server", "port", "address", "message"),
    [
        ("smtp.example.test", "", "bids@example.test", "SMTP port"),
        ("smtp.example.test", "70000", "bids@example.test", "SMTP port"),
        ("smtp.example.test", "0", "bids@example.test", "SMTP port"),
        ("smtp.example.test", "587", "not-an-address", "outbound address"),
        ("bad host!", "587", "bids@example.test", "host name"),
    ],
)
def test_email_settings_refused(server: str, port: str, address: str, message: str) -> None:
    admin, _ = _account("admin", role=Role.ADMINISTRATOR)
    with pytest.raises(SettingRefused, match=message):
        inst.save_email(admin, server, port, address, "SAMPLE")
    assert not inst.email_settings().enabled


def test_reason_required_and_unchanged_values_refused() -> None:
    admin, _ = _account("admin", role=Role.ADMINISTRATOR)
    with pytest.raises(SettingRefused, match="reason"):
        inst.save_erp(admin, "Generic accounting export", "  ")
    with pytest.raises(SettingRefused, match="nothing changed"):
        inst.save_erp(admin, "Generic CSV", "SAMPLE")
    with pytest.raises(SettingRefused, match="Generic CSV or Generic accounting export"):
        inst.save_erp(admin, "Spreadsheet", "SAMPLE")
    with pytest.raises(SettingRefused, match="Nightly"):
        inst.save_backup(admin, "Hourly", "", "SAMPLE")


def test_second_location_never_holds_credentials() -> None:
    """11.1: secrets stay out of the database and so out of every backup."""
    admin, _ = _account("admin", role=Role.ADMINISTRATOR)
    sample = "smb://sample:secret@nas.example.test/b"  # pragma: allowlist secret (SAMPLE)
    with pytest.raises(SettingRefused, match="user name and password"):
        inst.save_backup(admin, "Nightly", sample, "SAMPLE")
    with pytest.raises(SettingRefused, match="255"):
        inst.save_backup(admin, "Nightly", "/x" * 200, "SAMPLE")
    assert inst.backup_settings().location == ""


def test_database_refuses_bad_rows() -> None:
    for bad in (
        {"key": K.ERP_FORMAT, "value": "Spreadsheet", "reason": "SAMPLE"},
        {"key": K.BACKUP_SCHEDULE, "value": "Hourly", "reason": "SAMPLE"},
        {"key": K.SMTP_SERVER, "value": "smtp.example.test", "reason": ""},
        {"key": "Unknown key", "value": "", "reason": "SAMPLE"},
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            InstallSetting.objects.create(effective_from="2026-11-29", **bad)


def test_backups_page_shows_stored_location_and_schedule() -> None:
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    body = client.get(reverse("backups")).content.decode()
    assert "None (backups stay in /srv/bidsuite/backups on the host)" in body
    # B89: scheduled backups run from the host's timer at the stored time.
    assert "Schedule: <strong>Nightly at 02:00 (UTC)</strong>" in body
    assert "No scheduled backup has run yet." in body
    inst.save_backup(admin, "Nightly", "/mnt/sample-second", "SAMPLE")
    body = client.get(reverse("backups")).content.decode()
    assert "<strong>/mnt/sample-second</strong>" in body
