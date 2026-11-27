"""B11b: SSO sign-in through OpenID Connect, group mapping, SSO account lifecycle, MFA claim.

Design 1A, 4A sign-in security, 4B sign-in row, 11.1 Sign-in and account controls,
AT-G5. The OpenID Connect provider is a SAMPLE fake: its discovery document and token
answers are built in memory, and its ID tokens are signed with a key generated for the
test run (allauth does not check the signature of an ID token it fetched directly from
the token endpoint). No real tenant, issuer, group or secret is used.
"""

import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone
from test_b11a_signin import _account, _code, _full_sign_in, _password_step, _policy, _signed_in

from app.config.signin import (
    SSO_PROVIDER_ID,
    Department,
    SecurityProfile,
    SignInMode,
    SignInPolicy,
    SsoSettings,
    load_sso,
    provider_settings,
)
from app.core.access import DbRoleTable, grant_designation, person_id, revoke_designation
from app.core.contracts import Designation, NotPermitted, Role
from app.core.models import AccountKind, DesignationGrant, GrantSource, User
from app.core.sso import SocialAccountAdapter, access_from_groups, sso_username

ISSUER = "https://sso.sample.invalid/sample-tenant"
CLIENT_ID = "sample-client-id"
G_ADMIN = "sample-group-admins"
G_EST = "sample-group-estimating"
G_PUR = "sample-group-purchasing"
G_QUA = "sample-group-quality"
G_OFF = "sample-group-officers"


def _env(tmp_path: Path, **changes: str) -> dict[str, str]:
    secret_file = tmp_path / "sso_client_secret"
    secret_file.write_text(secrets.token_urlsafe(24), encoding="utf-8")  # SAMPLE, never stored
    env = {
        "BIDSUITE_SSO_PROVIDER": "other",
        "BIDSUITE_SSO_ISSUER": ISSUER,
        "BIDSUITE_SSO_CLIENT_ID": CLIENT_ID,
        "BIDSUITE_SSO_CLIENT_SECRET_FILE": str(secret_file),
        "BIDSUITE_SSO_GROUPS_CLAIM": "groups",
        "BIDSUITE_SSO_ADMIN_GROUP": G_ADMIN,
        "BIDSUITE_SSO_GROUP_ESTIMATING": G_EST,
        "BIDSUITE_SSO_DESIGNATIONS_ESTIMATING": "Bid Manager, Pricing Approver",
        "BIDSUITE_SSO_GROUP_PURCHASING": G_PUR,
        "BIDSUITE_SSO_GROUP_QUALITY": G_QUA,
        "BIDSUITE_SSO_DESIGNATIONS_QUALITY": "Quality Reviewer",
        "BIDSUITE_SSO_GROUP_OFFICERS": G_OFF,
        "BIDSUITE_SSO_DESIGNATIONS_OFFICERS": "Authorized Official",
        "BIDSUITE_SSO_MFA_CLAIM": "none",
    }
    env.update(changes)
    return env


@pytest.fixture
def sso(tmp_path: Path) -> SsoSettings:
    loaded = load_sso(_env(tmp_path), SignInMode.SSO)
    assert loaded is not None
    return loaded


class _Response:
    def __init__(self, body: dict[str, Any]) -> None:
        self.status_code = 200
        self.headers = {"content-type": "application/json"}
        self._body = body
        self.text = ""
        self.content = b""

    def json(self) -> dict[str, Any]:
        return self._body

    def raise_for_status(self) -> None:
        return None


class FakeProvider:
    """SAMPLE OpenID Connect provider: discovery and token endpoints, in memory."""

    def __init__(self, issuer: str = ISSUER) -> None:
        self.issuer = issuer
        self.key = secrets.token_hex(32)
        self.claims: dict[str, Any] = {"sub": "sample-subject-1", "groups": [G_EST]}
        self.token_requests = 0

    def id_token(self) -> str:
        now = int(time.time())
        claims = {"iss": self.issuer, "aud": CLIENT_ID, "iat": now, "exp": now + 300}
        claims.update(self.claims)
        claims.setdefault("name", "Sample Person")
        return jwt.encode(claims, self.key, algorithm="HS256")

    def __enter__(self) -> FakeProvider:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def get(self, url: str, **kwargs: Any) -> _Response:
        assert url == ISSUER + "/.well-known/openid-configuration"
        return _Response(
            {
                "issuer": self.issuer,
                "authorization_endpoint": ISSUER + "/authorize",
                "token_endpoint": ISSUER + "/token",
                "userinfo_endpoint": ISSUER + "/userinfo",
                "jwks_uri": ISSUER + "/keys",
                "token_endpoint_auth_methods_supported": ["client_secret_post"],
            }
        )

    def request(self, method: str, url: str, **kwargs: Any) -> _Response:
        assert (method, url) == ("POST", ISSUER + "/token")
        assert kwargs["data"]["client_id"] == CLIENT_ID
        self.token_requests += 1
        return _Response(
            {"access_token": "sample-access", "token_type": "Bearer", "id_token": self.id_token()}
        )


@contextmanager
def _install(
    rules: SignInPolicy, sso: SsoSettings | None, provider: FakeProvider
) -> Iterator[None]:
    with (
        override_settings(
            BIDSUITE_SIGNIN=rules, BIDSUITE_SSO=sso, SOCIALACCOUNT_PROVIDERS=provider_settings(sso)
        ),
        mock.patch.object(SocialAccountAdapter, "get_requests_session", lambda self: provider),
    ):
        yield


def _sso_sign_in(client: Client) -> bool:
    """Press "Sign in with single sign-on", then return from the SAMPLE provider."""
    start = client.post(reverse("openid_connect_login", kwargs={"provider_id": SSO_PROVIDER_ID}))
    if start.status_code != 302:
        return False
    state = parse_qs(urlparse(start["Location"]).query)["state"][0]
    client.get(
        reverse("openid_connect_callback", kwargs={"provider_id": SSO_PROVIDER_ID}),
        {"code": "sample-code", "state": state},
    )
    return _signed_in(client)


def _session_user(client: Client) -> User:
    return User.objects.get(pk=client.session["_auth_user_id"])


def _sso_rules(mode: SignInMode = SignInMode.SSO, **changes: Any) -> SignInPolicy:
    return _policy(mode=mode, local_accounts_confirmed=True, **changes)


# --- install values (4B sign-in row) ------------------------------------------


def test_sso_install_values_load(tmp_path: Path, sso: SsoSettings) -> None:
    assert load_sso(_env(tmp_path), SignInMode.LOCAL) is None
    assert sso.issuer == ISSUER and sso.groups_claim == "groups"
    assert sso.department_groups[Department.QUALITY] == G_QUA
    assert sso.department_designations[Department.PURCHASING] == frozenset()
    assert Department.PROJECT_MANAGEMENT not in sso.department_groups  # may be left out
    assert sso.mfa_claim is None
    assert sso.client_secret not in repr(sso)
    app = provider_settings(sso)["openid_connect"]["APPS"][0]
    assert app["settings"] == {"server_url": ISSUER, "fetch_userinfo": False}
    with_mfa = load_sso(
        _env(tmp_path, BIDSUITE_SSO_MFA_CLAIM="amr", BIDSUITE_SSO_MFA_VALUE="mfa"), SignInMode.BOTH
    )
    assert with_mfa is not None and (with_mfa.mfa_claim, with_mfa.mfa_value) == ("amr", "mfa")


@pytest.mark.parametrize(
    "changes",
    [
        {"BIDSUITE_SSO_PROVIDER": "sample-unknown"},
        {"BIDSUITE_SSO_ISSUER": ""},
        {"BIDSUITE_SSO_ISSUER": "http://sso.sample.invalid"},
        {"BIDSUITE_SSO_CLIENT_ID": ""},
        {"BIDSUITE_SSO_CLIENT_SECRET_FILE": "/nonexistent/sample-secret"},
        {"BIDSUITE_SSO_GROUPS_CLAIM": ""},
        {"BIDSUITE_SSO_ADMIN_GROUP": ""},
        {"BIDSUITE_SSO_DESIGNATIONS_ESTIMATING": "Sample Unknown Designation"},
        {"BIDSUITE_SSO_DESIGNATIONS_PROJECT_MANAGEMENT": "Bid Manager"},  # no group
        {"BIDSUITE_SSO_GROUP_PURCHASING": G_ADMIN},  # repeats the Administrators group
        {"BIDSUITE_SSO_MFA_CLAIM": ""},
        {"BIDSUITE_SSO_MFA_CLAIM": "amr"},  # no value
    ],
)
def test_sso_install_values_refused(tmp_path: Path, changes: dict[str, str]) -> None:
    with pytest.raises(ImproperlyConfigured):
        load_sso(_env(tmp_path, **changes), SignInMode.SSO)


def test_sso_empty_secret_file_refused(tmp_path: Path) -> None:
    env = _env(tmp_path)
    Path(env["BIDSUITE_SSO_CLIENT_SECRET_FILE"]).write_text("\n", encoding="utf-8")
    with pytest.raises(ImproperlyConfigured, match="empty"):
        load_sso(env, SignInMode.BOTH)


# --- group mapping (4A, 11.1) --------------------------------------------------


def test_group_mapping(sso: SsoSettings) -> None:
    admin = access_from_groups(sso, [G_ADMIN, "sample-other"])
    assert (admin.role, admin.designations) == (Role.ADMINISTRATOR, frozenset())
    user = access_from_groups(sso, [G_EST, G_QUA])
    assert user.role is Role.USER
    assert user.designations == {
        Designation.BID_MANAGER,
        Designation.PRICING_APPROVER,
        Designation.QUALITY_REVIEWER,
    }
    assert access_from_groups(sso, [G_PUR]).designations == frozenset()
    assert access_from_groups(sso, [G_ADMIN, G_OFF]).role is None
    assert access_from_groups(sso, ["sample-other"]).role is None


# --- SSO account lifecycle (11.1) ----------------------------------------------


@pytest.mark.django_db
def test_first_sso_sign_in_creates_account_from_groups(sso: SsoSettings) -> None:
    provider = FakeProvider()
    provider.claims["groups"] = [G_EST, G_OFF]
    with _install(_sso_rules(), sso, provider):
        client = Client()
        assert _sso_sign_in(client)
    user = _session_user(client)
    assert (user.account_kind, user.role, user.email) == (AccountKind.SSO, Role.USER, "")
    assert user.username == sso_username("sample-subject-1")
    assert not user.has_usable_password()
    grants = DesignationGrant.objects.filter(user=user)
    assert {g.source for g in grants} == {GrantSource.SSO_GROUPS}
    assert all(g.granted_by is None for g in grants)
    table = DbRoleTable()
    assert table.designations_of(person_id(user)) == {
        Designation.BID_MANAGER,
        Designation.PRICING_APPROVER,
        Designation.AUTHORIZED_OFFICIAL,
    }
    assert provider.token_requests == 1


@pytest.mark.django_db
def test_group_changes_apply_at_next_sign_in(sso: SsoSettings) -> None:
    provider = FakeProvider()
    provider.claims["groups"] = [G_EST]
    with _install(_sso_rules(), sso, provider):
        assert _sso_sign_in(Client())
        user = User.objects.get(account_kind=AccountKind.SSO)
        provider.claims["groups"] = [G_QUA]
        assert _sso_sign_in(Client())
        assert DbRoleTable().designations_of(person_id(user)) == {Designation.QUALITY_REVIEWER}
        revoked = DesignationGrant.objects.filter(user=user, revoked_at__isnull=False)
        assert {g.designation for g in revoked} == {"Bid Manager", "Pricing Approver"}
        provider.claims["groups"] = [G_ADMIN]
        assert _sso_sign_in(Client())
    user.refresh_from_db()
    assert user.role == Role.ADMINISTRATOR
    assert DbRoleTable().designations_of(person_id(user)) == frozenset()
    assert DesignationGrant.objects.filter(user=user).count() == 3  # never deleted


@pytest.mark.django_db
def test_leaving_the_groups_disables_never_deletes(sso: SsoSettings) -> None:
    provider = FakeProvider()
    with _install(_sso_rules(), sso, provider):
        assert _sso_sign_in(Client())
        user = User.objects.get(account_kind=AccountKind.SSO)
        provider.claims["groups"] = ["sample-other"]
        assert not _sso_sign_in(Client())
        user.refresh_from_db()
        assert not user.is_active
        assert SocialAccount.objects.filter(user=user).exists()
        # Back in a group: stays disabled until an Administrator re-enables it (B11b Q5).
        provider.claims["groups"] = [G_EST]
        assert not _sso_sign_in(Client())
    assert User.objects.filter(account_kind=AccountKind.SSO).count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("groups", [["sample-other"], [G_ADMIN, G_EST], []])
def test_first_sign_in_refused_without_a_single_role(sso: SsoSettings, groups: list[str]) -> None:
    provider = FakeProvider()
    provider.claims["groups"] = groups
    with _install(_sso_rules(), sso, provider):
        client = Client()
        assert not _sso_sign_in(client)
        page = client.get(reverse("account_login")).content.decode()
    assert "Single sign-on was refused" in page
    assert not User.objects.exists()


@pytest.mark.django_db
def test_token_from_another_issuer_refused(
    sso: SsoSettings, caplog: pytest.LogCaptureFixture
) -> None:
    provider = FakeProvider(issuer="https://sso.sample.invalid/other-tenant")
    with _install(_sso_rules(), sso, provider):
        assert not _sso_sign_in(Client())
    assert not User.objects.exists()
    assert provider.token_requests == 1  # refused after the token, by allauth or BidSuite


# --- MFA claim (11.1 Enclave "checks the sign-in token for MFA") ---------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("claims", "signs_in"),
    [
        ({"amr": ["pwd", "mfa"]}, True),
        ({"amr": "mfa"}, True),
        ({"amr": ["pwd"]}, False),
        ({}, False),
    ],
)
def test_mfa_claim_checked_when_named(
    tmp_path: Path, claims: dict[str, Any], signs_in: bool, caplog: pytest.LogCaptureFixture
) -> None:
    sso = load_sso(
        _env(tmp_path, BIDSUITE_SSO_MFA_CLAIM="amr", BIDSUITE_SSO_MFA_VALUE="mfa"), SignInMode.SSO
    )
    provider = FakeProvider()
    provider.claims.update(claims)
    rules = _sso_rules(profile=SecurityProfile.ENCLAVE)
    with _install(rules, sso, provider):
        assert _sso_sign_in(Client()) is signs_in
    assert ("does not show multi-factor sign-in" in caplog.text) is not signs_in


# --- kinds kept apart (11.1, AT-G5 both mode) -----------------------------------


@pytest.mark.django_db
def test_local_account_cannot_sign_in_through_sso(
    sso: SsoSettings, caplog: pytest.LogCaptureFixture
) -> None:
    local, _ = _account("linked")
    SocialAccount.objects.create(user=local, provider=SSO_PROVIDER_ID, uid="sample-subject-1")
    with _install(_sso_rules(SignInMode.BOTH), sso, FakeProvider()):
        assert not _sso_sign_in(Client())
    assert "a local account cannot sign in through single sign-on" in caplog.text
    assert not User.objects.filter(account_kind=AccountKind.SSO).exists()


@pytest.mark.django_db
def test_matching_email_never_reaches_a_local_account(sso: SsoSettings) -> None:
    local, _ = _account("email")
    local.email = "sample.person@sample.invalid"
    local.save()
    provider = FakeProvider()
    provider.claims["email"] = local.email
    with _install(_sso_rules(SignInMode.BOTH), sso, provider):
        client = Client()
        assert _sso_sign_in(client)
    assert _session_user(client).pk != local.pk
    assert _session_user(client).account_kind == AccountKind.SSO


@pytest.mark.django_db
def test_sso_account_cannot_sign_in_with_a_password(sso: SsoSettings) -> None:
    with _install(_sso_rules(SignInMode.BOTH), sso, FakeProvider()):
        assert _sso_sign_in(Client())
        user = User.objects.get(account_kind=AccountKind.SSO)
        user.set_password("Sample-Passw0rd-B11a!")  # pragma: allowlist secret (SAMPLE)
        user.save()
        client = Client()
        _password_step(client, user)
        assert not _signed_in(client)


@pytest.mark.django_db
def test_sso_designations_only_from_groups(sso: SsoSettings) -> None:
    admin, _ = _account("admin", role=Role.ADMINISTRATOR)
    with _install(_sso_rules(), sso, FakeProvider()):
        assert _sso_sign_in(Client())
    user = User.objects.get(account_kind=AccountKind.SSO)
    with pytest.raises(NotPermitted):
        grant_designation(admin, user, Designation.ETHICS_REVIEWER)
    with pytest.raises(NotPermitted):
        revoke_designation(admin, DesignationGrant.objects.filter(user=user).earliest("pk"))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "fields",
    [
        {"source": GrantSource.ADMINISTRATOR, "granted_by": None},
        {"source": GrantSource.SSO_GROUPS, "granted_by": "admin"},
        {"source": GrantSource.SSO_GROUPS, "revoked_by": "admin"},
        {"source": GrantSource.ADMINISTRATOR, "granted_by": "admin", "revoked_by": None},
    ],
)
def test_grant_source_check_refuses_bad_rows(fields: dict[str, Any]) -> None:
    admin, _ = _account("chk-admin", role=Role.ADMINISTRATOR)
    user, _ = _account("chk-user")
    row: dict[str, Any] = {"revoked_at": timezone.now()} if "revoked_by" in fields else {}
    for key, value in fields.items():
        row[key] = admin if value == "admin" else value
    with pytest.raises(IntegrityError), transaction.atomic():
        DesignationGrant.objects.create(
            user=user, designation="Bid Manager", granted_at=timezone.now(), **row
        )


# --- pages per mode -------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("profile", "mode", "button", "form"),
    [
        (SecurityProfile.STANDARD, SignInMode.LOCAL, False, True),
        (SecurityProfile.STANDARD, SignInMode.SSO, True, False),
        (SecurityProfile.STANDARD, SignInMode.BOTH, True, True),
        (SecurityProfile.ENCLAVE, SignInMode.SSO, True, True),  # break-glass accounts
    ],
)
def test_sign_in_page_per_mode(
    sso: SsoSettings, profile: SecurityProfile, mode: SignInMode, button: bool, form: bool
) -> None:
    rules = _sso_rules(mode, profile=profile)
    with _install(rules, sso if mode is not SignInMode.LOCAL else None, FakeProvider()):
        page = Client().get(reverse("account_login")).content.decode()
    sso_url = reverse("openid_connect_login", kwargs={"provider_id": SSO_PROVIDER_ID})
    assert (sso_url in page) is button
    assert ('name="password"' in page) is form


@pytest.mark.django_db
def test_sso_pages_not_served_in_local_mode() -> None:
    callback = reverse("openid_connect_callback", kwargs={"provider_id": SSO_PROVIDER_ID})
    assert Client().get(callback).status_code == 404
    assert Client().get(reverse("socialaccount_connections")).status_code == 404
    assert Client().get(reverse("socialaccount_signup")).status_code == 404


# --- AT-G5 ----------------------------------------------------------------------------


@pytest.mark.django_db
def test_at_g5_sign_in_modes(sso: SsoSettings) -> None:
    """AT-G5 Sign-in modes: on each profile, sign-in works in each mode (SSO only, local
    only, both); a local account cannot sign in without its authenticator-app MFA; a short
    or weak local password is refused; in the both mode an SSO account cannot sign in with
    a local password and a local account cannot sign in through SSO; a disabled local
    account cannot sign in."""
    local, secret = _account("g5-local")
    assert secret is not None
    disabled, _ = _account("g5-disabled", active=False)
    for profile in SecurityProfile:
        for mode in SignInMode:
            rules = replace(_sso_rules(mode), profile=profile)
            provider = FakeProvider()
            provider.claims["sub"] = f"sample-g5-{profile}-{mode}"
            with _install(rules, sso if mode is not SignInMode.LOCAL else None, provider):
                # SSO sign-in works exactly in the sso and both modes.
                assert _sso_sign_in(Client()) is (mode is not SignInMode.LOCAL), (profile, mode)
                # Local sign-in works exactly in the local and both modes, and only with
                # the authenticator code.
                client = Client()
                _password_step(client, local)
                assert not _signed_in(client)
                client.post(reverse("mfa_authenticate"), {"code": _code(secret)})
                assert _signed_in(client) is (mode is not SignInMode.SSO), (profile, mode)
                assert not _full_sign_in(Client(), disabled, None)
                if mode is SignInMode.BOTH:
                    sso_user = User.objects.get(username=sso_username(provider.claims["sub"]))
                    sso_user.set_password("Sample-Passw0rd-B11a!")  # pragma: allowlist secret
                    sso_user.save()
                    attempt = Client()
                    _password_step(attempt, sso_user)
                    assert not _signed_in(attempt)
                    SocialAccount.objects.create(
                        user=local, provider=SSO_PROVIDER_ID, uid="sample-g5-linked"
                    )
                    provider.claims["sub"] = "sample-g5-linked"
                    assert not _sso_sign_in(Client())
                    SocialAccount.objects.filter(uid="sample-g5-linked").delete()
    for weak in (
        "Short-Pw0rd!",
        "nouppercase-passw0rd!",
        "NOLOWERCASE-PASSW0RD!",
        "NoSpecialCharacters123",
        "No-Number-Password!",
    ):
        with pytest.raises(ValidationError):
            validate_password(weak)
