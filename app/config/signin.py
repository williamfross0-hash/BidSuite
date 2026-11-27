"""Install-time sign-in values (design 4B sign-in row, 11.1 Sessions, 1A security profile).

B11b adds the SSO (OpenID Connect) values: SsoSettings, load_sso(), provider_settings().

The installer writes these as environment values (a later installer block does
that). Production refuses to start when one is missing or invalid; there are no
built-in defaults except the 16-character password minimum, which is the
design's floor (design owner, 2026-11-27: "use your proposals", B11 question 2).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from django.core.exceptions import ImproperlyConfigured

from app.core.contracts import Designation

PASSWORD_FLOOR = 16  # 11.1: "an install may set a longer minimum ..., never a shorter one"


class SecurityProfile(StrEnum):
    ENCLAVE = "Enclave"
    STANDARD = "Standard"


class SignInMode(StrEnum):
    SSO = "sso"
    LOCAL = "local"
    BOTH = "both"


@dataclass(frozen=True)
class SignInPolicy:
    profile: SecurityProfile
    mode: SignInMode
    password_min_length: int
    lockout_failures: int  # failed sign-ins before the account locks
    idle_minutes: int  # idle session lock (treated as session end, TODO(design) below)
    session_end_minutes: int  # session end, counted from sign-in
    local_accounts_confirmed: bool  # 4B: "until 11.5 item 21 is confirmed" (Enclave only)

    @property
    def local_password_sign_in(self) -> bool:
        """Whether ordinary local accounts may sign in (break-glass accounts aside)."""
        return self.mode in (SignInMode.LOCAL, SignInMode.BOTH)

    @property
    def sso_sign_in(self) -> bool:
        """Whether SSO accounts may sign in (B11b)."""
        return self.mode in (SignInMode.SSO, SignInMode.BOTH)

    @property
    def password_form_shown(self) -> bool:
        """Whether the sign-in page shows the password form (break-glass on Enclave SSO)."""
        return self.local_password_sign_in or self.profile is SecurityProfile.ENCLAVE


def _positive_int(env: Mapping[str, str], name: str, problems: list[str]) -> int:
    raw = env.get(name, "").strip()
    if not raw.isdigit() or int(raw) < 1:
        problems.append(f"{name} must be a whole number of 1 or more")
        return 0
    return int(raw)


def load_policy(env: Mapping[str, str]) -> SignInPolicy:
    """Read the sign-in values from env, or raise ImproperlyConfigured naming every problem.

    BIDSUITE_SECURITY_PROFILE  Enclave | Standard
    BIDSUITE_SIGNIN_MODE       sso | local | both
    BIDSUITE_PASSWORD_MIN_LENGTH  16 or more (default 16)
    BIDSUITE_LOCKOUT_FAILURES, BIDSUITE_SESSION_IDLE_MINUTES, BIDSUITE_SESSION_END_MINUTES
    BIDSUITE_SSP_LOCAL_ACCOUNTS_CONFIRMED  yes | no (default no)
    """
    problems: list[str] = []
    try:
        profile = SecurityProfile(env.get("BIDSUITE_SECURITY_PROFILE", "").strip())
    except ValueError:
        problems.append("BIDSUITE_SECURITY_PROFILE must be Enclave or Standard")
        profile = SecurityProfile.STANDARD
    try:
        mode = SignInMode(env.get("BIDSUITE_SIGNIN_MODE", "").strip())
    except ValueError:
        problems.append("BIDSUITE_SIGNIN_MODE must be sso, local or both")
        mode = SignInMode.LOCAL
    min_raw = env.get("BIDSUITE_PASSWORD_MIN_LENGTH", "").strip() or str(PASSWORD_FLOOR)
    min_length = int(min_raw) if min_raw.isdigit() else 0
    if min_length < PASSWORD_FLOOR:
        problems.append(f"BIDSUITE_PASSWORD_MIN_LENGTH must be {PASSWORD_FLOOR} or more")
    lockout = _positive_int(env, "BIDSUITE_LOCKOUT_FAILURES", problems)
    idle = _positive_int(env, "BIDSUITE_SESSION_IDLE_MINUTES", problems)
    end = _positive_int(env, "BIDSUITE_SESSION_END_MINUTES", problems)
    confirmed_raw = env.get("BIDSUITE_SSP_LOCAL_ACCOUNTS_CONFIRMED", "no").strip().lower()
    if confirmed_raw not in ("yes", "no"):
        problems.append("BIDSUITE_SSP_LOCAL_ACCOUNTS_CONFIRMED must be yes or no")
    confirmed = confirmed_raw == "yes"
    # 4B: Enclave profile is "SSO only, break-glass accounts aside, until 11.5 item 21 is
    # confirmed".
    if profile is SecurityProfile.ENCLAVE and mode is not SignInMode.SSO and not confirmed:
        problems.append(
            "Enclave profile allows local or both sign-in only when "
            "BIDSUITE_SSP_LOCAL_ACCOUNTS_CONFIRMED=yes (design 4B, 11.5 item 21)"
        )
    if problems:
        raise ImproperlyConfigured("Sign-in settings: " + "; ".join(problems))
    return SignInPolicy(profile, mode, min_length, lockout, idle, end, confirmed)


# --- SSO through OpenID Connect (B11b; 11.1 Sign-in, 4B sign-in row, 4A) -----------------

SSO_PROVIDER_ID = "sso"  # allauth provider_id: URLs /accounts/oidc/sso/login/ and .../callback/


class ProviderType(StrEnum):
    """4B: "Entra ID in GCC High or commercial, or another provider". Recorded only:
    every endpoint comes from the issuer's discovery document (accepted proposal, B11b Q1);
    the GCC High endpoints are Not verified (11.1)."""

    ENTRA_GCC_HIGH = "entra-gcc-high"
    ENTRA_COMMERCIAL = "entra-commercial"
    OTHER = "other"


class Department(StrEnum):
    """The five department security groups of 4A and 11.1."""

    ESTIMATING = "Estimating"
    PURCHASING = "Purchasing"
    QUALITY = "Quality"
    PROJECT_MANAGEMENT = "Project Management"
    OFFICERS = "Officers"

    @property
    def env_suffix(self) -> str:
        return self.value.upper().replace(" ", "_")


@dataclass(frozen=True)
class SsoSettings:
    provider_type: ProviderType
    issuer: str  # exact issuer; the ID token's "iss" must equal it
    client_id: str
    client_secret: str = field(repr=False)  # read from the install's secret file
    groups_claim: str  # ID token claim that lists the person's groups
    admin_group: str  # the separate, named BidSuite Administrators group
    # Department -> group value as the token carries it; a department may be left out.
    department_groups: Mapping[Department, str]
    # Department -> designations its members get (accepted proposal B11b Q2: no default).
    department_designations: Mapping[Department, frozenset[Designation]]
    mfa_claim: str | None  # None: the tenant supplies no MFA claim (11.1 "where ...")
    mfa_value: str | None


def _required(env: Mapping[str, str], name: str, problems: list[str]) -> str:
    value = env.get(name, "").strip()
    if not value:
        problems.append(f"{name} is required")
    return value


def load_sso(env: Mapping[str, str], mode: SignInMode) -> SsoSettings | None:
    """Read the SSO values when the mode is sso or both (None for local), or raise
    ImproperlyConfigured naming every problem.

    BIDSUITE_SSO_PROVIDER   entra-gcc-high | entra-commercial | other
    BIDSUITE_SSO_ISSUER     https issuer URL (discovery: <issuer>/.well-known/openid-configuration)
    BIDSUITE_SSO_CLIENT_ID, BIDSUITE_SSO_CLIENT_SECRET_FILE (path of a file holding the secret)
    BIDSUITE_SSO_GROUPS_CLAIM, BIDSUITE_SSO_ADMIN_GROUP
    BIDSUITE_SSO_GROUP_<DEPT>         optional, DEPT = ESTIMATING, PURCHASING, QUALITY,
                                      PROJECT_MANAGEMENT, OFFICERS
    BIDSUITE_SSO_DESIGNATIONS_<DEPT>  optional, comma-separated 4A designation names
    BIDSUITE_SSO_MFA_CLAIM  claim name or "none"; BIDSUITE_SSO_MFA_VALUE when not "none"
    """
    if mode is SignInMode.LOCAL:
        return None
    problems: list[str] = []
    try:
        provider_type = ProviderType(env.get("BIDSUITE_SSO_PROVIDER", "").strip())
    except ValueError:
        problems.append("BIDSUITE_SSO_PROVIDER must be entra-gcc-high, entra-commercial or other")
        provider_type = ProviderType.OTHER
    issuer = _required(env, "BIDSUITE_SSO_ISSUER", problems)
    if issuer and not issuer.startswith("https://"):
        problems.append("BIDSUITE_SSO_ISSUER must be an https:// URL")
    client_id = _required(env, "BIDSUITE_SSO_CLIENT_ID", problems)
    secret = ""
    secret_path = _required(env, "BIDSUITE_SSO_CLIENT_SECRET_FILE", problems)
    if secret_path:
        try:
            secret = Path(secret_path).read_text(encoding="utf-8").strip()
            if not secret:
                problems.append("BIDSUITE_SSO_CLIENT_SECRET_FILE is empty")
        except OSError:
            problems.append("BIDSUITE_SSO_CLIENT_SECRET_FILE cannot be read")
    groups_claim = _required(env, "BIDSUITE_SSO_GROUPS_CLAIM", problems)
    admin_group = _required(env, "BIDSUITE_SSO_ADMIN_GROUP", problems)
    groups: dict[Department, str] = {}
    designations: dict[Department, frozenset[Designation]] = {}
    for dept in Department:
        group = env.get(f"BIDSUITE_SSO_GROUP_{dept.env_suffix}", "").strip()
        names = [
            n.strip()
            for n in env.get(f"BIDSUITE_SSO_DESIGNATIONS_{dept.env_suffix}", "").split(",")
            if n.strip()
        ]
        if names and not group:
            problems.append(
                f"BIDSUITE_SSO_DESIGNATIONS_{dept.env_suffix} needs "
                f"BIDSUITE_SSO_GROUP_{dept.env_suffix}"
            )
        try:
            chosen = frozenset(Designation(n) for n in names)
        except ValueError:
            problems.append(
                f"BIDSUITE_SSO_DESIGNATIONS_{dept.env_suffix} names an unknown designation"
            )
            chosen = frozenset()
        if group:
            if group == admin_group or group in groups.values():
                problems.append(f"BIDSUITE_SSO_GROUP_{dept.env_suffix} repeats another group")
            groups[dept] = group
            designations[dept] = chosen
    mfa_claim = _required(env, "BIDSUITE_SSO_MFA_CLAIM", problems)
    mfa_value: str | None = None
    if mfa_claim.lower() == "none":
        mfa_claim = ""
    elif mfa_claim:
        mfa_value = _required(env, "BIDSUITE_SSO_MFA_VALUE", problems)
    if problems:
        raise ImproperlyConfigured("SSO settings: " + "; ".join(problems))
    return SsoSettings(
        provider_type,
        issuer,
        client_id,
        secret,
        groups_claim,
        admin_group,
        groups,
        designations,
        mfa_claim or None,
        mfa_value,
    )


def provider_settings(sso: SsoSettings | None) -> dict[str, Any]:
    """SOCIALACCOUNT_PROVIDERS for allauth's openid_connect provider (no database row).

    Claims are read from the ID token only (fetch_userinfo off; build choice).
    """
    if sso is None:
        return {}
    return {
        "openid_connect": {
            "OAUTH_PKCE_ENABLED": True,
            "APPS": [
                {
                    "provider_id": SSO_PROVIDER_ID,
                    "name": "Single sign-on",
                    "client_id": sso.client_id,
                    "secret": sso.client_secret,
                    "settings": {"server_url": sso.issuer, "fetch_userinfo": False},
                }
            ],
        }
    }
