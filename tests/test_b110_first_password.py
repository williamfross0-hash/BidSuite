"""B110: a password set by an Administrator or the installer is changed at first sign-in.

Bill's decision (2026-12-18): "New accounts must change passwords". All accounts and
passwords are SAMPLE values invented for these tests.
"""

import io
import sys
import time
from typing import Any

import pytest
from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from app.core import accounts
from app.core.contracts import Role
from app.core.models import AccountKind, AuditEvent, AuditKind, User

ADMIN_PW = "Sample-Admin-Passw0rd-B110!"  # noqa: S105  # pragma: allowlist secret (SAMPLE)
GIVEN_PW = "Sample-Given-Passw0rd-B110!"  # noqa: S105  # pragma: allowlist secret (SAMPLE)
OWN_PW = "Sample-Own-Choice-Passw0rd-B110?"  # noqa: S105  # pragma: allowlist secret (SAMPLE)

pytestmark = pytest.mark.django_db


def _admin() -> User:
    return User.objects.create_user(
        username="sample-b110-admin", password=ADMIN_PW, role=Role.ADMINISTRATOR.value
    )


def _signed_in(user: User) -> Client:
    """A client signed in as the user with an authenticator already enrolled."""
    TOTP.activate(user, generate_totp_secret())
    client = Client()
    client.force_login(user)
    session = client.session
    session["bidsuite_signed_in_at"] = session["bidsuite_last_seen"] = int(time.time())
    session.save()
    return client


def _change(client: Client, old: str, new: str) -> Any:
    return client.post(
        reverse("account_change_password"),
        {"oldpassword": old, "password1": new, "password2": new},
    )


def test_b110_new_local_account_must_change_password() -> None:
    cache.clear()
    person = accounts.create_local(
        _admin(), username="sample-b110-new", name="Sample Person", email="",
        role=Role.USER.value, password=GIVEN_PW,
    )  # fmt: skip
    assert person.must_change_password
    client = _signed_in(person)
    for url in ("/", "/administration/", reverse("mfa_index")):
        response = client.get(url)
        assert response.status_code == 302
        assert response["Location"] == reverse("account_change_password")
    page = client.get(reverse("account_change_password"))
    assert page.status_code == 200
    assert b"Choose your own password" in page.content
    assert b"Forgot" not in page.content  # no e-mail reset link (4A)
    # The same password again is refused; a weak one is refused by the 11.1 rule.
    assert _change(client, GIVEN_PW, GIVEN_PW).status_code == 200
    assert _change(client, GIVEN_PW, "short").status_code == 200
    person.refresh_from_db()
    assert person.must_change_password
    done = _change(client, GIVEN_PW, OWN_PW)
    assert done.status_code == 302
    assert done["Location"] == reverse("home")
    person.refresh_from_db()
    assert not person.must_change_password
    assert person.check_password(OWN_PW)
    assert client.get("/").status_code == 200  # this session stays signed in
    event = AuditEvent.objects.filter(kind=AuditKind.ACCOUNT_CHANGE).order_by("-at").first()
    assert event is not None and event.detail["change"] == "password changed"
    assert event.detail["first sign-in change"] == "yes"
    assert OWN_PW not in str(event.detail) and GIVEN_PW not in str(event.detail)


def test_b110_reset_password_forces_a_change_and_enrolment_comes_first() -> None:
    admin = _admin()
    person = User.objects.create_user(username="sample-b110-reset", password=OWN_PW)
    accounts.reset_password(admin, person, GIVEN_PW, "SAMPLE: forgot it")
    person.refresh_from_db()
    assert person.must_change_password
    client = Client()
    client.force_login(person)  # no authenticator yet: enrolment comes first
    assert client.get("/")["Location"] == reverse("mfa_activate_totp")


def _create(*args: str) -> None:
    old = sys.stdin
    sys.stdin = io.StringIO(GIVEN_PW + "\n")
    try:
        call_command("create_administrator", *args, "--password-stdin", stdout=io.StringIO())
    finally:
        sys.stdin = old


def test_b110_installer_accounts() -> None:
    _create("--username", "sample-b110-first")
    assert User.objects.get(username="sample-b110-first").must_change_password
    _create("--username", "sample-b110-glass", "--break-glass")
    # A break-glass password is recorded sealed (11.1), so it is not forced to change.
    assert not User.objects.get(username="sample-b110-glass").must_change_password


def test_b110_sso_account_has_no_change_password_page() -> None:
    person = User.objects.create_user(
        username="sso-sample-b110", account_kind=AccountKind.SSO, role=Role.USER.value
    )
    client = Client()
    client.force_login(person)
    assert client.get(reverse("account_change_password")).status_code == 404


def test_b110_own_change_without_the_flag() -> None:
    person = User.objects.create_user(username="sample-b110-self", password=GIVEN_PW)
    client = _signed_in(person)
    assert client.get(reverse("account_change_password")).status_code == 200
    assert _change(client, GIVEN_PW, OWN_PW).status_code == 302
    event = AuditEvent.objects.filter(kind=AuditKind.ACCOUNT_CHANGE).order_by("-at").first()
    assert event is not None and event.detail["first sign-in change"] == "no"


def test_b110_break_glass_password_stays_sealed() -> None:
    glass = User.objects.create_user(
        username="sample-b110-bg", password=GIVEN_PW, role=Role.ADMINISTRATOR.value,
        break_glass=True,
    )  # fmt: skip
    client = _signed_in(glass)
    assert client.get(reverse("account_change_password")).status_code == 404


def test_b110_wrong_current_password_counts_toward_lockout() -> None:
    person = User.objects.create_user(username="sample-b110-guess", password=GIVEN_PW)
    client = _signed_in(person)
    for _ in range(3):  # test settings: lockout after 3
        assert _change(client, "Wrong-Sample-Passw0rd!!", OWN_PW).status_code == 200
    person.refresh_from_db()
    assert person.failed_sign_ins == 3 and person.locked_at is not None
