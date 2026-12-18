#!/usr/bin/env python3
"""BidSuite installer steps 5 and 6 (design 4.2, 4B, 11.1): install answers and secrets.

Run by installer/install.sh with python3 -I (standard library only: python3-minimal has
no YAML reader, so the answers file is flat `key: value` lines, decided 2026-11-27, B05 Q7).

  answers.py check   --answers FILE --out FILE         check an unattended answers file
  answers.py wizard  --out FILE --private-dir DIR      ask the questions on /dev/tty
  answers.py env     --answers FILE --compose-env FILE --app-env FILE --tls-dir DIR
                     --secrets-dir DIR [--image KEY=REF ...]
  answers.py secrets --answers FILE --dir DIR --app-uid N --db-uid N
  answers.py get     --answers FILE KEY                print one value of a checked file
  answers.py password --out FILE [--length N]          new password, root-only 0400 file

The production settings check the same values again at start (app/config/signin.py,
logforward.py); these checks only stop a bad install before anything starts.
Asked: only the 4B install rows that something already built reads (B05 Q6). Secrets and
passwords are never printed and never written to the answers or settings files.
"""

import argparse
import base64
import os
import re
import secrets
import shutil
import sys
import termios
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

PROFILES = {"enclave": "Enclave", "standard": "Standard"}
MODES = ("sso", "local", "both")
TLS_MODES = ("self-signed", "public", "internal-ca", "uploaded")
PROVIDERS = ("entra-gcc-high", "entra-commercial", "other")
# design 11.1 department groups and 4A designations (spelled as app.config.signin and
# app.core.contracts; tests/test_b05a_wizard.py checks they match).
DEPARTMENTS = ("Estimating", "Purchasing", "Quality", "Project Management", "Officers")
DESIGNATIONS = (
    "Bid Manager",
    "Pricing Approver",
    "Second Reviewer",
    "Authorized Official",
    "Contracts Lead",
    "Ethics Reviewer",
    "Compliance Officer",
    "Quality Reviewer",
)
PASSWORD_FLOOR = 16  # design 11.1 (decided 2026-11-26)
HOST_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*$"
)
FORWARD_RE = re.compile(r"^syslog(\+tcp)?://[A-Za-z0-9.-]+:([1-9][0-9]{0,4})$")
USERNAME_RE = re.compile(r"^[\w.@+-]{1,150}$")
IMAGE_KEYS = (
    "BIDSUITE_IMAGE_APP",
    "BIDSUITE_IMAGE_PROXY",
    "BIDSUITE_IMAGE_DB",
    "BIDSUITE_IMAGE_SCAN",
)
IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}$")


def dept_key(dept: str) -> str:
    return dept.lower().replace(" ", "_")


SSO_KEYS = (
    [
        "sso_provider",
        "sso_issuer",
        "sso_client_id",
        "sso_client_secret_file",
        "sso_groups_claim",
        "sso_admin_group",
        "sso_mfa_claim",
        "sso_mfa_value",
    ]
    + [f"sso_group_{dept_key(d)}" for d in DEPARTMENTS]
    + [f"sso_designations_{dept_key(d)}" for d in DEPARTMENTS]
)
ADMIN_KEYS = [
    "first_admin_username",
    "first_admin_name",
    "first_admin_email",
    "first_admin_password_file",
]
KEYS = frozenset(
    [
        "site_address",
        "tls_mode",
        "tls_acme_url",
        "tls_ca_root_file",
        "tls_cert_file",
        "tls_key_file",
        "security_profile",
        "signin_mode",
        "ssp_local_accounts_confirmed",
        "password_min_length",
        "lockout_failures",
        "session_idle_minutes",
        "session_end_minutes",
        "example_pack",
        "work_types",  # B115 (4B: install, or later by an Administrator)
        "business_units",  # B115 (4B: install)
        "log_forward",
        *SSO_KEYS,
        *ADMIN_KEYS,
    ]
)


WORK_TYPES = ("both", "construction", "service")  # B115; 4B proposed default: both on
UNIT_CODE_RE = re.compile(r"[A-Z0-9-]{1,16}\Z")  # the app's rule (core.companysettings)
UNIT_PREFIX_RE = re.compile(r"[A-Z0-9]{1,8}\Z")


def business_units(text: str) -> tuple[list[tuple[str, str, str, str]], list[str]]:
    """B115: `CODE | Name | Location | Item ID prefix` entries separated by `;`. Location and
    prefix may be left out; the prefix defaults to SVC (4B). Returns (units, problems).
    The app's company_setup command reads the same text with the same rules."""
    units: list[tuple[str, str, str, str]] = []
    problems: list[str] = []
    seen: set[str] = set()
    for entry in (e.strip() for e in text.split(";")):
        if not entry:
            continue
        parts = [part.strip() for part in entry.split("|")]
        if not 2 <= len(parts) <= 4:
            problems.append(f"business_units entry {entry!r}: use CODE | Name | Location | Prefix")
            continue
        code, name, location, prefix = (parts + ["", ""])[:4]
        prefix = prefix.removesuffix("-") or "SVC"
        if not UNIT_CODE_RE.match(code):
            problems.append(f"business unit code {code!r}: 1 to 16 capital letters, digits or -")
        if not name:
            problems.append(f"business unit {code}: enter its name")
        if not UNIT_PREFIX_RE.match(prefix):
            problems.append(
                f"business unit {code}: the Item ID prefix is 1 to 8 capital letters or digits"
            )
        if code in seen:
            problems.append(f"business unit {code} is listed twice")
        seen.add(code)
        units.append((code, name, location, prefix))
    return units, problems


class Stop(Exception):
    """One or more problems; the installer stops and changes nothing further."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


# ---- Answers file -----------------------------------------------------------------------
def parse(text: str) -> dict[str, str]:
    """Flat `key: value` lines; blank lines and lines starting with # are skipped; a value
    may be wrapped in single or double quotes. Unknown or repeated keys are refused."""
    values: dict[str, str] = {}
    problems: list[str] = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or not re.fullmatch(r"[a-z_]+", key):
            problems.append(f"line {n}: expected 'key: value'")
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key not in KEYS:
            problems.append(f"line {n}: unknown key {key}")
        elif key in values:
            problems.append(f"line {n}: {key} given twice")
        else:
            values[key] = value
    if problems:
        raise Stop(problems)
    return values


def password_problems(password: str, minimum: int) -> list[str]:
    """design 11.1 password rule, as app.core.signin.PasswordRuleValidator applies it."""
    missing = [
        label
        for label, ok in (
            (f"at least {minimum} characters", len(password) >= minimum),
            ("an upper-case letter", any(c.isupper() for c in password)),
            ("a lower-case letter", any(c.islower() for c in password)),
            ("a number", any(c.isdigit() for c in password)),
            ("a special character", not all(c.isalnum() for c in password)),
        )
        if not ok
    ]
    return (
        [f"the first Administrator's password needs {', '.join(missing)} (design 11.1)"]
        if missing
        else []
    )


def _read_file(path: str, label: str, problems: list[str]) -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        problems.append(f"{label} cannot be read: {path}")
        return ""


def check(values: dict[str, str]) -> dict[str, str]:
    """Check the answers and return them normalized, or raise Stop listing every problem."""
    v = {k: s.strip() for k, s in values.items() if s.strip()}
    p: list[str] = []
    for key, value in v.items():
        if "'" in value or any(ord(c) < 32 for c in value):
            p.append(f"{key} may not contain a single quote or control characters")

    def need(key: str, why: str = "") -> str:
        if key not in v:
            p.append(f"{key} is required{why}")
        return v.get(key, "")

    def choice(key: str, options: tuple[str, ...], default: str | None = None) -> str:
        value = v.get(key, default or "").lower()
        if key not in v and default is None:
            p.append(f"{key} is required ({' or '.join(options)})")
        elif value not in options:
            p.append(f"{key} must be {' or '.join(options)}")
        v[key] = value
        return value

    def positive(key: str, why: str) -> None:
        value = need(key, why)
        if value and (not value.isdigit() or int(value) < 1):
            p.append(f"{key} must be a whole number above 0")

    host = need("site_address")
    if host and not HOST_RE.match(host):
        p.append("site_address must be a host name such as bidsuite.example.com (no https://)")
    tls = choice("tls_mode", TLS_MODES, "self-signed")  # 4B default if skipped: self-signed
    tls_keys = {
        "internal-ca": ("tls_acme_url", "tls_ca_root_file"),
        "uploaded": ("tls_cert_file", "tls_key_file"),
    }
    for mode, keys in tls_keys.items():
        for key in keys:
            if mode == tls:
                need(key, f" when tls_mode is {tls}")
            elif key in v:
                p.append(f"{key} is used only when tls_mode is {mode}")
    if (
        tls == "internal-ca"
        and v.get("tls_acme_url")
        and not v["tls_acme_url"].startswith("https://")
    ):
        p.append("tls_acme_url must be an https:// address")
    for key in ("tls_ca_root_file", "tls_cert_file", "tls_key_file"):
        if key in v and not Path(v[key]).is_file():
            p.append(f"{key} is not a file: {v[key]}")

    profile = PROFILES.get(need("security_profile", " (Enclave or Standard)").lower(), "")
    if "security_profile" in v and not profile:
        p.append("security_profile must be Enclave or Standard")
    v["security_profile"] = profile
    enclave = profile == "Enclave"
    controls = " (design 11.1 account controls, Enclave profile)" if enclave else " (design 11.1)"
    # 4B: Standard defaults to local accounts only; Enclave to SSO only.
    mode = choice("signin_mode", MODES, "sso" if enclave else "local")
    confirmed = choice("ssp_local_accounts_confirmed", ("yes", "no"), "no")
    if enclave and mode in ("local", "both") and confirmed != "yes":
        p.append(
            "the Enclave profile allows local or both sign-in only after the SSP covers local "
            "accounts: set ssp_local_accounts_confirmed: yes (design 4B, 11.5 item 21)"
        )
    v.setdefault("password_min_length", str(PASSWORD_FLOOR))
    if not v["password_min_length"].isdigit() or int(v["password_min_length"]) < PASSWORD_FLOOR:
        p.append(f"password_min_length must be {PASSWORD_FLOOR} or more (design 11.1)")
    for key in ("lockout_failures", "session_idle_minutes", "session_end_minutes"):
        positive(key, controls)

    sso = mode in ("sso", "both")
    for key in SSO_KEYS if not sso else ():
        if key in v:
            p.append(f"{key} is used only in sso or both sign-in mode")
    if sso:
        choice("sso_provider", PROVIDERS)
        if need("sso_issuer") and not v["sso_issuer"].startswith("https://"):
            p.append("sso_issuer must be an https:// address")
        for key in ("sso_client_id", "sso_groups_claim", "sso_admin_group"):
            need(key)
        if need("sso_client_secret_file") and not _read_file(
            v["sso_client_secret_file"], "sso_client_secret_file", p
        ):
            p.append("sso_client_secret_file is empty")
        groups = [v.get("sso_admin_group", "")]
        for dept in DEPARTMENTS:
            group, names = (
                v.get(f"sso_group_{dept_key(dept)}", ""),
                v.get(f"sso_designations_{dept_key(dept)}", ""),
            )
            chosen = [n.strip() for n in names.split(",") if n.strip()]
            if chosen and not group:
                p.append(f"sso_designations_{dept_key(dept)} needs sso_group_{dept_key(dept)}")
            if any(n not in DESIGNATIONS for n in chosen):
                p.append(
                    f"sso_designations_{dept_key(dept)} names an unknown designation "
                    f"(one of: {', '.join(DESIGNATIONS)})"
                )
            if chosen:
                v[f"sso_designations_{dept_key(dept)}"] = ",".join(chosen)
            if group in groups:
                p.append(f"sso_group_{dept_key(dept)} repeats another group")
            elif group:
                groups.append(group)
        claim = need("sso_mfa_claim", " (the token's MFA claim name, or none)")
        if claim.lower() == "none":
            v["sso_mfa_claim"] = "none"
            if "sso_mfa_value" in v:
                p.append("sso_mfa_value is used only with an MFA claim")
        elif claim:
            need("sso_mfa_value", " with an MFA claim")

    # Q9: no local first Administrator in sso mode (Administrators come from the SSO
    # Administrator group; on Enclave the two break-glass accounts are the local ones).
    if mode == "sso":
        p.extend(
            f"{key} is not used in sso mode: Administrators come from the SSO Administrator group"
            for key in ADMIN_KEYS
            if key in v
        )
    else:
        if need("first_admin_username") and not USERNAME_RE.match(v["first_admin_username"]):
            p.append("first_admin_username may hold only letters, digits and . @ + - _")
        need("first_admin_name")
        if need("first_admin_email") and not re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+", v["first_admin_email"]
        ):
            p.append("first_admin_email is not an email address")
        if need(
            "first_admin_password_file",
            " (a root-only file holding the password, never the password itself)",
        ):
            password = _read_file(v["first_admin_password_file"], "first_admin_password_file", p)
            minimum = (
                int(v["password_min_length"])
                if v["password_min_length"].isdigit()
                else PASSWORD_FLOOR
            )
            if password:
                p.extend(password_problems(password, max(minimum, PASSWORD_FLOOR)))
    choice("example_pack", ("yes", "no"), "no")  # 4B proposed default: pack skipped
    choice("work_types", WORK_TYPES, "both")  # B115
    if "business_units" in v:
        p.extend(business_units(v["business_units"])[1])
    if "log_forward" in v and not FORWARD_RE.match(v["log_forward"]):
        p.append("log_forward must be syslog://host:port (UDP) or syslog+tcp://host:port (TCP)")
    if p:
        raise Stop(p)
    return dict(sorted(v.items()))


def dump(values: dict[str, str]) -> str:
    lines = ["# BidSuite install answers, checked by answers.py (design 4.2 step 5, 4B)."]
    return "\n".join(lines + [f"{k}: '{s}'" for k, s in sorted(values.items())]) + "\n"


def write_private(path: Path, text: str, owner: int | None = None, mode: int = 0o600) -> None:
    """Write text to path through a temporary file, owned by owner (root if None)."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
        if owner is not None:
            os.fchown(fh.fileno(), owner, owner)
        os.fchmod(fh.fileno(), mode)
    os.replace(tmp, path)


def make_password(length: int) -> str:
    """Step 7 (B05b): a break-glass password from the OS random source that meets the
    11.1 rule. Length: 24 or the install's minimum if longer (B05b plan Q2, build choice)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789-_.!@#%+="
    while True:
        password = "".join(secrets.choice(alphabet) for _ in range(length))
        if not password_problems(password, length):
            return password


# ---- Interactive wizard (reads /dev/tty: under curl | sudo bash, stdin is the script) ---
def _ask(tin: TextIO, tout: TextIO, prompt: str, default: str = "", hidden: bool = False) -> str:
    tout.write(f"{prompt}{f' [{default}]' if default else ''}: ")
    tout.flush()
    if hidden and tin.isatty():
        fd = tin.fileno()
        old = termios.tcgetattr(fd)
        new = termios.tcgetattr(fd)
        new[3] &= ~termios.ECHO
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, new)
            answer = tin.readline()
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            tout.write("\n")
    else:
        answer = tin.readline()
    if not answer:
        raise Stop(
            ["the wizard reached the end of its input; use --answers FILE for unattended installs"]
        )
    return answer.strip() or default


def wizard(tin: TextIO, tout: TextIO, private_dir: Path) -> dict[str, str]:
    """Ask the B05 install questions (4B); secrets go to root-only files in private_dir."""
    v: dict[str, str] = {}
    a: Callable[..., str] = lambda *args, **kw: _ask(tin, tout, *args, **kw)  # noqa: E731

    def secret(name: str, prompt: str, twice: bool) -> str:
        first = a(prompt, hidden=True)
        if twice and a("Type it again", hidden=True) != first:
            raise Stop([f"the two entries for {name} differ"])
        path = private_dir / name
        write_private(path, first + "\n", mode=0o400)
        return str(path)

    v["site_address"] = a("Site address (host name people type, for example bidsuite.example.com)")
    v["tls_mode"] = a("TLS mode: self-signed, public, internal-ca or uploaded", "self-signed")
    if v["tls_mode"] == "internal-ca":
        v["tls_acme_url"] = a("Company CA ACME directory address (https://...)")
        v["tls_ca_root_file"] = a("File holding the company CA root certificate")
    elif v["tls_mode"] == "uploaded":
        v["tls_cert_file"] = a("Certificate file (PEM, full chain)")
        v["tls_key_file"] = a("Private key file (PEM)")
    v["security_profile"] = a("Security profile: Enclave (CUI and FCI allowed) or Standard")
    enclave = v["security_profile"].lower() == "enclave"
    v["signin_mode"] = a("Sign-in mode: sso, local or both", "sso" if enclave else "local").lower()
    if enclave and v["signin_mode"] != "sso":
        v["ssp_local_accounts_confirmed"] = a(
            "Does the SSP cover local accounts (11.5 item 21)? yes or no", "no"
        )
    v["password_min_length"] = a("Minimum local password length (16 or more)", "16")
    v["lockout_failures"] = a("Failed sign-ins before an account locks (from the SSP)")
    v["session_idle_minutes"] = a("Idle minutes before a session ends (from the SSP)")
    v["session_end_minutes"] = a("Minutes before any session ends (from the SSP)")
    if v["signin_mode"] in ("sso", "both"):
        v["sso_provider"] = a("SSO provider: entra-gcc-high, entra-commercial or other")
        v["sso_issuer"] = a("Issuer address (https://...)")
        v["sso_client_id"] = a("Client ID")
        v["sso_client_secret_file"] = secret("sso_client_secret.entered", "Client secret", False)
        v["sso_groups_claim"] = a("Token claim that lists groups", "groups")
        v["sso_admin_group"] = a("Group whose members are BidSuite Administrators")
        for dept in DEPARTMENTS:
            if group := a(f"{dept} department group (blank: none)"):
                v[f"sso_group_{dept_key(dept)}"] = group
                v[f"sso_designations_{dept_key(dept)}"] = a(
                    f"Designations for {dept} (comma list, blank: none)"
                )
        v["sso_mfa_claim"] = a("Token claim that proves MFA (or none)")
        if v["sso_mfa_claim"].lower() != "none":
            v["sso_mfa_value"] = a("Value of that claim that proves MFA")
    if v["signin_mode"] != "sso":
        v["first_admin_username"] = a("First Administrator: user name for signing in")
        v["first_admin_name"] = a("First Administrator: full name")
        v["first_admin_email"] = a("First Administrator: email")
        v["first_admin_password_file"] = secret(
            "first_admin_password", "First Administrator: password", True
        )
    v["example_pack"] = a("Load the labelled EXAMPLE content pack? yes or no", "no")
    v["work_types"] = a("Work types: both, construction or service", "both")
    v["business_units"] = a(
        "Business units as CODE | Name | Location | Item ID prefix, several separated by ;"
        " (blank: enter them later on Administration > Business units)"
    )
    v["log_forward"] = a(
        "Forward the audit log to syslog://host:port or syslog+tcp://host:port (blank: none)"
    )
    return check(v)


# ---- Settings files (step 5) and secrets (step 6) ---------------------------------------
def env_files(
    v: dict[str, str], tls_dir: Path, secrets_dir: Path, images: dict[str, str], app_env: Path
) -> tuple[str, str]:
    """Return (compose env, app env) text. Values are single-quoted (literal in Compose)."""
    compose = {
        "BIDSUITE_HOSTNAME": v["site_address"],
        "BIDSUITE_SECRETS_DIR": str(secrets_dir),
        "BIDSUITE_APP_ENV_FILE": str(app_env),
        "BIDSUITE_TLS_MODE": v["tls_mode"],
        "BIDSUITE_TLS_DIR": str(tls_dir),
        **images,
    }
    if v["tls_mode"] == "internal-ca":
        compose["BIDSUITE_TLS_ACME_URL"] = v["tls_acme_url"]
    app = {
        "BIDSUITE_SECURITY_PROFILE": v["security_profile"],
        "BIDSUITE_SIGNIN_MODE": v["signin_mode"],
        "BIDSUITE_SSP_LOCAL_ACCOUNTS_CONFIRMED": v["ssp_local_accounts_confirmed"],
        "BIDSUITE_PASSWORD_MIN_LENGTH": v["password_min_length"],
        "BIDSUITE_LOCKOUT_FAILURES": v["lockout_failures"],
        "BIDSUITE_SESSION_IDLE_MINUTES": v["session_idle_minutes"],
        "BIDSUITE_SESSION_END_MINUTES": v["session_end_minutes"],
    }
    if v["signin_mode"] != "local":
        compose["BIDSUITE_SSO_SECRET_SOURCE"] = str(secrets_dir / "sso_client_secret")
        for key in SSO_KEYS:  # BIDSUITE_SSO_CLIENT_SECRET_FILE is set by compose.yaml
            if key in v and key != "sso_client_secret_file":
                app[f"BIDSUITE_{key.upper()}"] = v[key]
    if "log_forward" in v:
        app["BIDSUITE_LOG_FORWARD"] = v["log_forward"]
    head = "# Written by the BidSuite installer (design 4.2 step 5). No secrets here.\n"
    return tuple(head + "".join(f"{k}='{s}'\n" for k, s in d.items()) for d in (compose, app))  # type: ignore[return-value]


def make_ai_key(folder: Path, app_uid: int) -> str:
    """B87: the AI connector key file (design 10.1 "Key storage"): a Fernet key (32 random
    bytes, URL-safe base64) that encrypts each AI connector's key in the database. Kept when
    it exists, because the stored connector keys were encrypted with it."""
    target = folder / "ai_key"
    if target.exists():
        if not target.read_text(encoding="utf-8").strip():
            raise Stop([f"{target} is empty; restore it from your safe copy or delete it"])
        os.chown(target, app_uid, app_uid)
        target.chmod(0o400)
        return "Kept the existing ai_key"
    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    write_private(target, key, app_uid, 0o400)
    return f"Created ai_key (owner {app_uid}, mode 0400)"


def make_secrets(v: dict[str, str], folder: Path, app_uid: int, db_uid: int) -> list[str]:
    """Step 6: secrets from the OS random source (secrets module = os.urandom) into a
    root-only folder. Each file is 0400 and owned by the container user that reads it,
    because Compose bind-mounts file secrets with their host owner and mode (B05 Q4).
    Existing generated secrets are kept (the database was created with them)."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chown(folder, 0, 0)
    folder.chmod(0o700)
    report: list[str] = []
    db_password = folder / "postgres_password"
    if not (folder / "django_secret_key").exists():
        write_private(folder / "django_secret_key", secrets.token_urlsafe(64), app_uid, 0o400)
        report.append(f"Created django_secret_key (owner {app_uid}, mode 0400)")
    else:
        report.append("Kept the existing django_secret_key")
    if not db_password.exists():
        password = secrets.token_urlsafe(32)
        write_private(db_password, password, app_uid, 0o400)
        write_private(folder / "db_postgres_password", password, db_uid, 0o400)
        report.append(
            f"Created postgres_password (owner {app_uid}) and "
            f"db_postgres_password (owner {db_uid}), mode 0400"
        )
    else:
        report.append("Kept the existing database password")
    report.append(make_ai_key(folder, app_uid))
    if v["signin_mode"] != "local":
        write_private(
            folder / "sso_client_secret",
            Path(v["sso_client_secret_file"]).read_text(encoding="utf-8").strip(),
            app_uid,
            0o400,
        )
        report.append(f"Stored sso_client_secret (owner {app_uid}, mode 0400)")
    if v["signin_mode"] != "sso":
        source, target = Path(v["first_admin_password_file"]), folder / "first_admin_password"
        if source.resolve() != target.resolve():
            shutil.copyfile(source, target)
        os.chown(target, 0, 0)
        target.chmod(0o400)
        report.append("Stored first_admin_password (root only, mode 0400; used once in step 7)")
    return report


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="answers.py")
    commands = ("check", "wizard", "env", "secrets", "get", "password", "ai-key")
    ap.add_argument("command", choices=commands)
    ap.add_argument("key", nargs="?")
    ap.add_argument("--length", type=int, default=24)
    for opt in (
        "--answers",
        "--out",
        "--private-dir",
        "--compose-env",
        "--app-env",
        "--tls-dir",
        "--secrets-dir",
        "--dir",
    ):
        ap.add_argument(opt)
    ap.add_argument("--image", action="append", default=[])
    ap.add_argument("--app-uid", type=int)
    ap.add_argument("--db-uid", type=int)
    # Intermixed parsing: "get --answers FILE key" puts the key after an option, which
    # Python 3.12's argparse (Ubuntu 24.04) refuses with plain parse_args (B47b1).
    a = ap.parse_intermixed_args(argv)
    try:
        if a.command == "check":
            values = check(parse(Path(a.answers).read_text(encoding="utf-8")))
            write_private(Path(a.out), dump(values))
        elif a.command == "wizard":
            with (
                open("/dev/tty", encoding="utf-8") as tin,
                open("/dev/tty", "w", encoding="utf-8") as tout,
            ):
                values = wizard(tin, tout, Path(a.private_dir))
            write_private(Path(a.out), dump(values))
        elif a.command == "env":
            values = check(parse(Path(a.answers).read_text(encoding="utf-8")))
            images = dict(i.split("=", 1) for i in a.image)
            bad = [k for k, r in images.items() if k not in IMAGE_KEYS or not IMAGE_RE.match(r)]
            if bad:
                raise Stop([f"bad image reference for {k}" for k in bad])
            tls = Path(a.tls_dir)
            tls.mkdir(mode=0o700, parents=True, exist_ok=True)
            copies = {
                "tls_ca_root_file": "ca_root.pem",
                "tls_cert_file": "cert.pem",
                "tls_key_file": "key.pem",
            }
            for key, name in copies.items():
                if key in values:
                    write_private(
                        tls / name, Path(values[key]).read_text(encoding="utf-8"), mode=0o400
                    )
            compose, app = env_files(values, tls, Path(a.secrets_dir), images, Path(a.app_env))
            write_private(Path(a.compose_env), compose)
            write_private(Path(a.app_env), app)
        elif a.command == "get":  # the file was checked in step 5; read it as written
            print(parse(Path(a.answers).read_text(encoding="utf-8")).get(a.key, ""))
        elif a.command == "password":
            out = Path(a.out)
            if out.exists():
                raise Stop([f"{out} exists; it is kept (seal and delete it once recorded)"])
            write_private(out, make_password(max(a.length, PASSWORD_FLOOR)) + "\n", mode=0o400)
        elif a.command == "ai-key":  # B87: an update from a release without the AI key file
            if a.dir is None or a.app_uid is None:
                raise Stop(["ai-key needs --dir and --app-uid"])
            print(make_ai_key(Path(a.dir), a.app_uid))
        else:
            values = check(parse(Path(a.answers).read_text(encoding="utf-8")))
            print("\n".join(make_secrets(values, Path(a.dir), a.app_uid, a.db_uid)))
    except Stop as stop:
        print(
            "The install answers have problems:",
            *(f"  - {s}" for s in stop.problems),
            sep="\n",
            file=sys.stderr,
        )
        return 1
    except OSError as exc:
        print(f"answers.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
