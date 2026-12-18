"""B113: first authenticator enrolment right after a password sign-in asks for no second
password entry (issue 5 from the v1.0.0 Google Cloud test). All accounts, passwords and
authenticator secrets are SAMPLE values invented for these tests."""

import time

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import SECRET_SESSION_KEY, format_hotp_value, hotp_value
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse

from app.core.contracts import Role
from app.core.models import AccountKind, User

PASSWORD = "Sample-Passw0rd-B113!"  # noqa: S105  # pragma: allowlist secret (SAMPLE test password)


def _new_account(name: str) -> User:
    return User.objects.create_user(
        username=f"sample-{name}",
        password=PASSWORD,
        role=Role.ADMINISTRATOR.value,
        account_kind=AccountKind.LOCAL,
    )


def _sign_in(client: Client, user: User) -> None:
    response = client.post(reverse("account_login"), {"login": user.username, "password": PASSWORD})
    assert response.status_code == 302


def _code(secret: str) -> str:
    cache.clear()
    if 30 - time.time() % 30 < 5:
        time.sleep(30 - time.time() % 30 + 0.1)
    return str(format_hotp_value(hotp_value(secret, int(time.time()) // 30)))


@pytest.mark.django_db
def test_b113_enrolment_right_after_sign_in_needs_no_second_password() -> None:
    user = _new_account("b113-new")
    client = Client()
    _sign_in(client, user)
    page = client.get(reverse("mfa_activate_totp"))
    assert page.status_code == 200  # the form itself, not Re-enter password
    secret = client.session[SECRET_SESSION_KEY]
    done = client.post(reverse("mfa_activate_totp"), {"code": _code(secret)})
    assert done.status_code == 302
    assert not done["Location"].startswith(reverse("account_reauthenticate"))
    assert Authenticator.objects.filter(user=user, type=Authenticator.Type.TOTP).exists()


@pytest.mark.django_db
@override_settings(ACCOUNT_REAUTHENTICATION_TIMEOUT=0)
def test_b113_old_sign_in_still_asks_for_the_password() -> None:
    user = _new_account("b113-old")
    client = Client()
    _sign_in(client, user)
    page = client.get(reverse("mfa_activate_totp"))
    assert page.status_code == 302
    assert page["Location"].startswith(reverse("account_reauthenticate"))


@pytest.mark.django_db
def test_b113_session_without_password_sign_in_still_asks() -> None:
    user = _new_account("b113-forced")
    client = Client()
    client.force_login(user)  # no password sign-in recorded in this session
    page = client.get(reverse("mfa_activate_totp"))
    assert page.status_code == 302
    assert page["Location"].startswith(reverse("account_reauthenticate"))
