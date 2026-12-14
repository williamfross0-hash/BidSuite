"""B11a: local accounts, authenticator-app MFA, sign-in mode, break-glass, sessions.

Design 1A, 4A sign-in security, 4B sign-in row, 11.1. All accounts, passwords and
authenticator secrets are SAMPLE values invented for these tests.
The SSO clauses of AT-G5 are B11b; test_at_g5_local_clauses covers the rest.
"""

import logging
import time
from dataclasses import replace
from typing import Any

import pytest
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, generate_totp_secret, hotp_value
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, override_settings
from django.urls import reverse

from app.config.signin import SecurityProfile, SignInMode, SignInPolicy, load_policy
from app.core.contracts import NotPermitted, Role
from app.core.models import AccountKind, User
from app.core.signin import unlock_account

PASSWORD = "Sample-Passw0rd-B11a!"  # noqa: S105  # pragma: allowlist secret (SAMPLE test password)
ADMIN_URL = "/administration/"


def _policy(**changes: Any) -> SignInPolicy:
    base: SignInPolicy = settings.BIDSUITE_SIGNIN
    return replace(base, **changes)


def _account(
    name: str,
    *,
    role: Role = Role.USER,
    kind: str = AccountKind.LOCAL,
    break_glass: bool = False,
    active: bool = True,
    totp: bool = True,
) -> tuple[User, str | None]:
    user = User.objects.create_user(
        username=f"sample-{name}",
        password=PASSWORD,
        role=role.value,
        account_kind=kind,
        break_glass=break_glass,
        is_active=active,
    )
    secret = None
    if totp:
        secret = generate_totp_secret()
        TOTP.activate(user, secret)
    return user, secret


def _code(secret: str) -> str:
    """The current authenticator code. allauth refuses a code already used, so the
    used-code cache is cleared first (each test sign-in is a fresh SAMPLE sign-in).
    allauth accepts only the current 30-second period (TOTP_TOLERANCE 0), so a code made
    in the last seconds of a period can expire before the server checks it; CI saw this
    (AT-G5, 2026-12-12 and 2026-12-13). Near the end of a period, wait for the next one."""
    cache.clear()
    if 30 - time.time() % 30 < 5:
        time.sleep(30 - time.time() % 30 + 0.1)
    return str(format_hotp_value(hotp_value(secret, int(time.time()) // 30)))


def _wrong_code(secret: str) -> str:
    good = {format_hotp_value(hotp_value(secret, int(time.time()) // 30 + s)) for s in (0, 1)}
    return next(c for c in ("111111", "222222", "333333") if c not in good)


def _password_step(client: Client, user: User, password: str = PASSWORD) -> Any:
    return client.post(reverse("account_login"), {"login": user.username, "password": password})


def _signed_in(client: Client) -> bool:
    return "_auth_user_id" in client.session


def _full_sign_in(client: Client, user: User, secret: str | None) -> bool:
    response = _password_step(client, user)
    if response.status_code == 302 and response["Location"] == reverse("mfa_authenticate"):
        assert secret is not None
        client.post(reverse("mfa_authenticate"), {"code": _code(secret)})
    return _signed_in(client)


# --- password rule (11.1) -------------------------------------------------


@pytest.mark.parametrize(
    "password",
    [
        "Sample-Passw0rd",  # 15 characters
        "sample-passw0rd-long!",  # no upper-case letter
        "SAMPLE-PASSW0RD-LONG!",  # no lower-case letter
        "Sample-Password-Long!",  # no number
        "SamplePassw0rdLongEnough",  # no special character
    ],
)
def test_password_rule_refuses(password: str) -> None:
    with pytest.raises(ValidationError):
        validate_password(password)


def test_password_rule_accepts_and_install_minimum_applies() -> None:
    validate_password(PASSWORD)
    with override_settings(BIDSUITE_SIGNIN=_policy(password_min_length=24)):
        with pytest.raises(ValidationError):
            validate_password(PASSWORD)  # 21 characters


# --- install values (4B, 11.1) ---------------------------------------------

GOOD_ENV = {
    "BIDSUITE_SECURITY_PROFILE": "Standard",
    "BIDSUITE_SIGNIN_MODE": "local",
    "BIDSUITE_LOCKOUT_FAILURES": "5",
    "BIDSUITE_SESSION_IDLE_MINUTES": "15",
    "BIDSUITE_SESSION_END_MINUTES": "480",
}


def test_install_values_load() -> None:
    rules = load_policy(GOOD_ENV)
    assert rules.profile is SecurityProfile.STANDARD and rules.mode is SignInMode.LOCAL
    assert rules.password_min_length == 16


@pytest.mark.parametrize(
    "changes",
    [
        {"BIDSUITE_SECURITY_PROFILE": ""},
        {"BIDSUITE_SIGNIN_MODE": "password"},
        {"BIDSUITE_PASSWORD_MIN_LENGTH": "12"},
        {"BIDSUITE_LOCKOUT_FAILURES": ""},
        {"BIDSUITE_SESSION_IDLE_MINUTES": "0"},
        {"BIDSUITE_SESSION_END_MINUTES": "eight hours"},
        # 4B: Enclave is SSO only until 11.5 item 21 is confirmed.
        {"BIDSUITE_SECURITY_PROFILE": "Enclave", "BIDSUITE_SIGNIN_MODE": "both"},
    ],
)
def test_install_values_refused(changes: dict[str, str]) -> None:
    with pytest.raises(ImproperlyConfigured):
        load_policy(GOOD_ENV | changes)


def test_enclave_local_mode_after_confirmation() -> None:
    env = GOOD_ENV | {
        "BIDSUITE_SECURITY_PROFILE": "Enclave",
        "BIDSUITE_SSP_LOCAL_ACCOUNTS_CONFIRMED": "yes",
    }
    assert load_policy(env).local_accounts_confirmed


# --- local-account MFA ------------------------------------------------------


@pytest.mark.django_db
def test_local_account_needs_authenticator_code() -> None:
    user, secret = _account("estimator")
    assert secret is not None
    client = Client()
    response = _password_step(client, user)
    assert response["Location"] == reverse("mfa_authenticate")
    assert not _signed_in(client)
    client.post(reverse("mfa_authenticate"), {"code": _wrong_code(secret)})
    assert not _signed_in(client)
    client.post(reverse("mfa_authenticate"), {"code": _code(secret)})
    assert _signed_in(client)


@pytest.mark.django_db
def test_account_without_authenticator_reaches_only_enrolment() -> None:
    admin, _ = _account("new-admin", role=Role.ADMINISTRATOR, totp=False)
    client = Client()
    _password_step(client, admin)
    response = client.get(ADMIN_URL)
    assert response.status_code == 302
    assert response["Location"] == reverse("mfa_activate_totp")


# --- lockout ----------------------------------------------------------------


@pytest.mark.django_db
def test_lockout_after_failed_sign_ins_and_administrator_unlock() -> None:
    user, secret = _account("locked")
    admin, _ = _account("admin", role=Role.ADMINISTRATOR)
    client = Client()
    for _ in range(settings.BIDSUITE_SIGNIN.lockout_failures):
        _password_step(client, user, password="Wrong-Passw0rd-SAMPLE!")  # noqa: S106  # pragma: allowlist secret
    user.refresh_from_db()
    assert user.locked_at is not None
    assert not _full_sign_in(client, user, secret)

    with pytest.raises(NotPermitted):
        unlock_account(user, user)
    unlock_account(admin, user)
    assert _full_sign_in(Client(), user, secret)
    user.refresh_from_db()
    assert user.failed_sign_ins == 0


@pytest.mark.django_db
def test_wrong_authenticator_codes_count_toward_lockout() -> None:
    user, secret = _account("codes")
    assert secret is not None
    wrong = _wrong_code(secret)
    for _ in range(settings.BIDSUITE_SIGNIN.lockout_failures):
        client = Client()
        _password_step(client, user)
        client.post(reverse("mfa_authenticate"), {"code": wrong})
    user.refresh_from_db()
    assert user.locked_at is not None


# --- sign-in mode and account kind ------------------------------------------


@pytest.mark.django_db
def test_sign_in_mode_controls_local_password_sign_in() -> None:
    user, secret = _account("mode")
    sso_user, _ = _account("sso-person", kind=AccountKind.SSO, totp=False)
    for mode, allowed in (
        (SignInMode.LOCAL, True),
        (SignInMode.BOTH, True),
        (SignInMode.SSO, False),
    ):
        for profile in SecurityProfile:
            rules = _policy(mode=mode, profile=profile, local_accounts_confirmed=True)
            with override_settings(BIDSUITE_SIGNIN=rules):
                assert _full_sign_in(Client(), user, secret) is allowed
                # An SSO account never signs in with a local password, in any mode.
                assert not _full_sign_in(Client(), sso_user, None)
            User.objects.filter(pk=user.pk).update(failed_sign_ins=0, locked_at=None)


@pytest.mark.django_db
def test_disabled_local_account_cannot_sign_in() -> None:
    user, secret = _account("disabled", active=False)
    assert not _full_sign_in(Client(), user, secret)


# --- break-glass (11.1) -----------------------------------------------------


@pytest.mark.django_db
def test_break_glass_signs_in_on_enclave_sso_and_raises_alert(
    caplog: pytest.LogCaptureFixture,
) -> None:
    glass, glass_secret = _account("glass", role=Role.ADMINISTRATOR, break_glass=True)
    admin, admin_secret = _account("plain-admin", role=Role.ADMINISTRATOR)
    enclave_sso = _policy(profile=SecurityProfile.ENCLAVE, mode=SignInMode.SSO)
    with override_settings(BIDSUITE_SIGNIN=enclave_sso):
        with caplog.at_level(logging.WARNING, logger="bidsuite.security"):
            assert _full_sign_in(Client(), glass, glass_secret)
        assert any("BREAK-GLASS" in r.getMessage() for r in caplog.records)
        assert not _full_sign_in(Client(), admin, admin_secret)
        # Break-glass accounts need their authenticator code too.
        client = Client()
        _password_step(client, glass)
        assert not _signed_in(client)
    standard_sso = _policy(profile=SecurityProfile.STANDARD, mode=SignInMode.SSO)
    with override_settings(BIDSUITE_SIGNIN=standard_sso):
        assert not _full_sign_in(Client(), glass, glass_secret)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "fields",
    [
        {"role": Role.USER.value, "account_kind": AccountKind.LOCAL},
        {"role": Role.ADMINISTRATOR.value, "account_kind": AccountKind.SSO},
    ],
)
def test_break_glass_only_on_local_administrator(fields: dict[str, str]) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create(username="sample-bad-glass", break_glass=True, **fields)


# --- sessions (11.1) --------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("key", ["bidsuite_last_seen", "bidsuite_signed_in_at"])
def test_idle_and_session_end_sign_out(key: str) -> None:
    admin, secret = _account("session", role=Role.ADMINISTRATOR)
    client = Client()
    assert _full_sign_in(client, admin, secret)
    assert client.get(ADMIN_URL).status_code == 200
    rules = settings.BIDSUITE_SIGNIN
    limit = rules.idle_minutes if key == "bidsuite_last_seen" else rules.session_end_minutes
    session = client.session
    session[key] = int(time.time()) - limit * 60 - 5
    if key == "bidsuite_signed_in_at":
        session["bidsuite_last_seen"] = int(time.time())
    session.save()
    response = client.get(ADMIN_URL)
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("account_login"))
    assert not _signed_in(client)


# --- pages ------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["account_signup", "account_reset_password", "account_email"])
def test_unused_account_pages_are_not_served(name: str) -> None:
    assert Client().get(reverse(name)).status_code == 404


@pytest.mark.django_db
def test_sign_in_page_has_no_sign_up_or_reset_link() -> None:
    page = Client().get(reverse("account_login")).content.decode()
    assert "Sign in to BidSuite" in page
    assert reverse("account_signup") not in page
    assert reverse("account_reset_password") not in page


# --- AT-G5, local clauses (the SSO clauses are B11b) ---------------------------


@pytest.mark.django_db
def test_at_g5_local_clauses() -> None:
    """AT-G5 (local part): on each profile, local accounts sign in in local and both modes;
    no sign-in without the authenticator code; short or weak passwords refused; a disabled
    local account cannot sign in. Not covered here: SSO-only mode with SSO accounts and
    SSO sign-in of a local account (B11b)."""
    user, secret = _account("g5")
    assert secret is not None
    off, _ = _account("g5-off", active=False)
    for profile in SecurityProfile:
        for mode in (SignInMode.LOCAL, SignInMode.BOTH):
            rules = _policy(profile=profile, mode=mode, local_accounts_confirmed=True)
            with override_settings(BIDSUITE_SIGNIN=rules):
                client = Client()
                _password_step(client, user)
                assert not _signed_in(client)
                client.post(reverse("mfa_authenticate"), {"code": _code(secret)})
                assert _signed_in(client)
                client.post(reverse("account_logout"))
                assert not _full_sign_in(Client(), off, None)
    for weak in ("Short-Pw0rd!", "nouppercase-passw0rd!", "NoSpecialCharacters123"):
        with pytest.raises(ValidationError):
            validate_password(weak)
