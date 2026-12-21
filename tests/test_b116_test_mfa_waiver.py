"""B116: Test-mode 2FA waiver (owner request 2026-12-21). Local accounts skip authenticator-app
enrolment only while the waiver is On and the instance mode is Test. All accounts and passwords
are SAMPLE values invented for these tests."""

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from app.core import installsettings as inst
from app.core.companysettings import SettingRefused
from app.core.contracts import Role
from app.core.models import (
    AccountKind,
    InstallSetting,
    InstallSettingKey,
    InstanceMode,
    InstanceModeKind,
    User,
)

PASSWORD = "Sample-Passw0rd-B116!"  # noqa: S105  # pragma: allowlist secret (SAMPLE test password)


def _account(name: str, role: Role = Role.USER) -> User:
    return User.objects.create_user(
        username=f"sample-{name}",
        password=PASSWORD,
        role=role.value,
        account_kind=AccountKind.LOCAL,
    )


def _admin() -> User:
    return _account("admin-b116", Role.ADMINISTRATOR)


def _to_production() -> None:
    old = InstanceMode.objects.order_by("-version").first()
    assert old is not None
    now = timezone.now()
    InstanceMode.objects.filter(pk=old.pk).update(superseded_at=now)
    InstanceMode.objects.create(
        version=old.version + 1,
        mode=InstanceModeKind.PRODUCTION,
        effective_from=now,
        changed_by="1",
        reason="SAMPLE switch to production",
    )


def _signed_in_client(user: User) -> Client:
    client = Client()
    response = client.post(reverse("account_login"), {"login": user.username, "password": PASSWORD})
    assert response.status_code == 302
    return client


@pytest.mark.django_db
def test_waiver_off_by_default_sends_to_enrolment() -> None:
    assert inst.mfa_waived() is False
    client = _signed_in_client(_account("tester-off"))
    response = client.get(reverse("administration"))
    assert response.status_code == 302
    assert response["Location"] == reverse("mfa_activate_totp")


@pytest.mark.django_db
def test_waiver_on_in_test_mode_skips_enrolment() -> None:
    inst.save_mfa_waiver(_admin(), True, "SAMPLE volunteer testing")
    assert inst.mfa_waived() is True
    assert InstallSetting.objects.filter(key=InstallSettingKey.TEST_MFA_WAIVER, value="On").exists()
    client = _signed_in_client(_account("tester-on"))
    response = client.get(reverse("administration"))
    assert response.headers.get("Location") != reverse("mfa_activate_totp")


@pytest.mark.django_db
def test_production_mode_ends_the_waiver() -> None:
    inst.save_mfa_waiver(_admin(), True, "SAMPLE volunteer testing")
    _to_production()
    assert inst.mfa_waived() is False
    client = _signed_in_client(_account("tester-prod"))
    response = client.get(reverse("administration"))
    assert response["Location"] == reverse("mfa_activate_totp")


@pytest.mark.django_db
def test_waiver_cannot_be_turned_on_in_production() -> None:
    admin = _admin()
    _to_production()
    with pytest.raises(SettingRefused):
        inst.save_mfa_waiver(admin, True, "SAMPLE")


@pytest.mark.django_db
def test_only_administrators_and_a_reason() -> None:
    with pytest.raises(SettingRefused):
        inst.save_mfa_waiver(_account("plain-user"), True, "SAMPLE")
    with pytest.raises(SettingRefused):
        inst.save_mfa_waiver(_admin(), True, "  ")
