"""Install-time sign-in values (design 4B sign-in row, 11.1 Sessions, 1A security profile).

The installer writes these as environment values (a later installer block does
that). Production refuses to start when one is missing or invalid; there are no
built-in defaults except the 16-character password minimum, which is the
design's floor (design owner, 2026-11-27: "use your proposals", B11 question 2).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from django.core.exceptions import ImproperlyConfigured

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
