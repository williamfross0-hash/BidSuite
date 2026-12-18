"""B05a: install.sh part 2a (design 4.2 steps 5-6, 4B install rows, 1A, 11.1).

Done when (B05a, design owner 2026-11-27, B05 plan Q1, Q12): test_at_g1_install_part, the
installer's share of AT-G1: an Enclave-profile install refuses to go on until the 11.1
account controls are set, and a Standard install writes the Standard profile the app
enforces. The full AT-G1 (no CUI/FCI tag on Standard, no CUI/ITAR connector) is written by
the blocks that build those refusals.

installer/answers.py is loaded from its file (it runs on the host with python3 -I, outside
the app). Container tests need a Docker daemon: steps 5-6 run as root in
python:3.14-slim-trixie; the barebones run reuses B04's SAMPLE release and registry.
All answers, passwords and secrets are SAMPLE values made per run.
"""

import importlib.util
import io
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import test_b04_install as b04

from app.config.logforward import load_forward
from app.config.signin import Department, ProviderType, SignInMode, load_policy, load_sso
from app.core.contracts import Designation

REPO = Path(__file__).resolve().parents[1]
ANSWERS_PY = REPO / "installer" / "answers.py"
COMPOSE = REPO / "deploy" / "compose.yaml"
CADDYFILE = REPO / "deploy" / "Caddyfile"
# SAMPLE password, made up for these tests only.
SAMPLE_PASSWORD = "Sample-Admin-Passw0rd!"  # noqa: S105  # pragma: allowlist secret
APP_DIGEST = "sha256:" + "a" * 64
DB_DIGEST = "sha256:" + "b" * 64

_spec = importlib.util.spec_from_file_location("b05a_answers", ANSWERS_PY)
assert _spec is not None and _spec.loader is not None
answers: Any = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(answers)

env = b04.env  # B04's SAMPLE release and registry (module fixture)
needs_docker = b04.needs_docker
needs_cli = pytest.mark.skipif(shutil.which("docker") is None, reason="docker CLI not found")


def _sample(tmp: Path, **over: str) -> dict[str, str]:
    """SAMPLE answers: Standard profile, local accounts, one Administrator."""
    password = tmp / "sample_admin_password"
    if not password.exists():
        password.write_text(SAMPLE_PASSWORD + "\n", encoding="utf-8")
    values = {
        "site_address": "bidsuite.sample.test",
        "security_profile": "Standard",
        "signin_mode": "local",
        "lockout_failures": "5",
        "session_idle_minutes": "15",
        "session_end_minutes": "480",
        "first_admin_username": "sample-admin",
        "first_admin_name": "SAMPLE Administrator",
        "first_admin_email": "admin@sample.test",
        "first_admin_password_file": str(password),
    }
    values.update(over)
    return {k: s for k, s in values.items() if s != "<drop>"}


def _sso(tmp: Path, **over: str) -> dict[str, str]:
    secret = tmp / "sample_sso_secret"
    secret.write_text("SAMPLE-client-secret\n", encoding="utf-8")  # pragma: allowlist secret
    values = {
        "sso_provider": "other",
        "sso_issuer": "https://idp.sample.test",
        "sso_client_id": "sample-client",
        "sso_client_secret_file": str(secret),
        "sso_groups_claim": "groups",
        "sso_admin_group": "SAMPLE BidSuite Administrators",
        "sso_group_estimating": "SAMPLE Estimating",
        "sso_designations_estimating": "Bid Manager, Pricing Approver",
        "sso_mfa_claim": "amr",
        "sso_mfa_value": "mfa",
    }
    values.update(over)
    return values


def _env_dicts(values: dict[str, str], tmp: Path) -> tuple[dict[str, str], dict[str, str]]:
    compose, app = answers.env_files(
        answers.check(values),
        tmp / "tls",
        tmp / "secrets",
        {"BIDSUITE_IMAGE_APP": f"sample.test/bidsuite-app@{APP_DIGEST}"},
        tmp / "app.env",
    )
    out = []
    for text in (compose, app):
        pairs = (line.split("=", 1) for line in text.splitlines() if not line.startswith("#"))
        out.append({k: s.strip("'") for k, s in pairs})
    return out[0], out[1]


def _refused(values: dict[str, str]) -> list[str]:
    with pytest.raises(answers.Stop) as stop:
        answers.check(values)
    problems: list[str] = stop.value.problems
    return problems


# ---- Answers file and the app's own checks ----------------------------------------------
def test_answers_file_format() -> None:
    text = "# SAMPLE\n\nsite_address: 'bidsuite.sample.test'\nsignin_mode: \"local\"\n"
    assert answers.parse(text) == {"site_address": "bidsuite.sample.test", "signin_mode": "local"}
    for bad, why in (
        ("colour: blue\n", "unknown key colour"),
        ("signin_mode: sso\nsignin_mode: local\n", "given twice"),
        ("just words\n", "expected 'key: value'"),
    ):
        with pytest.raises(answers.Stop) as stop:
            answers.parse(bad)
        assert why in str(stop.value)


def test_names_match_the_app() -> None:
    assert answers.DEPARTMENTS == tuple(d.value for d in Department)
    assert set(answers.DESIGNATIONS) == {d.value for d in Designation}
    assert answers.PROVIDERS == tuple(p.value for p in ProviderType)
    assert answers.MODES == tuple(m.value for m in SignInMode)


def test_local_answers_give_settings_the_app_accepts(tmp_path: Path) -> None:
    compose, app = _env_dicts(
        _sample(tmp_path, log_forward="syslog+tcp://siem.sample.test:6514"), tmp_path
    )
    policy = load_policy(app)
    assert (policy.profile.value, policy.mode.value, policy.password_min_length) == (
        "Standard",
        "local",
        16,
    )
    assert load_sso(app, policy.mode) is None
    assert load_forward(app) is not None
    assert compose["BIDSUITE_HOSTNAME"] == "bidsuite.sample.test"
    assert compose["BIDSUITE_TLS_MODE"] == "self-signed"  # 4B default if skipped
    assert "BIDSUITE_SSO_SECRET_SOURCE" not in compose
    assert not any("PASSWORD" in k and not k.endswith("_LENGTH") for k in {**compose, **app})
    assert SAMPLE_PASSWORD not in json.dumps([compose, app])


def test_sso_answers_give_settings_the_app_accepts(tmp_path: Path) -> None:
    values = {**_sample(tmp_path, signin_mode="both"), **_sso(tmp_path)}
    compose, app = _env_dicts(values, tmp_path)
    # compose.yaml sets the container path of the secret; here the SAMPLE file stands in.
    app["BIDSUITE_SSO_CLIENT_SECRET_FILE"] = values["sso_client_secret_file"]
    sso = load_sso(app, load_policy(app).mode)
    assert sso is not None and sso.mfa_claim == "amr"
    assert sso.department_designations[Department.ESTIMATING] == {
        Designation.BID_MANAGER,
        Designation.PRICING_APPROVER,
    }
    assert compose["BIDSUITE_SSO_SECRET_SOURCE"] == str(tmp_path / "secrets" / "sso_client_secret")
    assert "SAMPLE-client-secret" not in json.dumps([compose, app])


# ---- "Done when": the installer's share of AT-G1 ----------------------------------------
def test_at_g1_install_part(tmp_path: Path) -> None:
    # An Enclave install refuses to go on until the 11.1 account controls are set.
    enclave = _sample(
        tmp_path,
        security_profile="Enclave",
        signin_mode="<drop>",
        lockout_failures="<drop>",
        session_idle_minutes="<drop>",
        session_end_minutes="<drop>",
        first_admin_username="<drop>",
        first_admin_name="<drop>",
        first_admin_email="<drop>",
        first_admin_password_file="<drop>",  # noqa: S106
    )
    problems = _refused({**enclave, **_sso(tmp_path)})
    for key in ("lockout_failures", "session_idle_minutes", "session_end_minutes"):
        assert f"{key} is required (design 11.1 account controls, Enclave profile)" in problems
    # Local or both sign-in on Enclave only once the SSP covers local accounts (4B).
    for mode in ("local", "both"):
        local = _sample(tmp_path, security_profile="Enclave", signin_mode=mode)
        extra = _sso(tmp_path) if mode == "both" else {}
        assert any("11.5 item 21" in p for p in _refused({**local, **extra}))
        confirmed = {**local, **extra, "ssp_local_accounts_confirmed": "yes"}
        assert load_policy(_env_dicts(confirmed, tmp_path)[1]).local_accounts_confirmed
    # With the controls set, Enclave defaults to SSO only (4B) and the app accepts it.
    ready = {**enclave, **_sso(tmp_path), "lockout_failures": "3"}
    ready |= {"session_idle_minutes": "15", "session_end_minutes": "720"}
    app = _env_dicts(ready, tmp_path)[1]
    policy = load_policy(app)
    assert (policy.profile.value, policy.mode.value) == ("Enclave", "sso")
    # A Standard install writes the Standard profile, which the app enforces (11.1).
    assert load_policy(_env_dicts(_sample(tmp_path), tmp_path)[1]).profile.value == "Standard"


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"site_address": "https://bidsuite.sample.test"}, "site_address must be a host name"),
        ({"security_profile": "Open"}, "security_profile must be Enclave or Standard"),
        ({"password_min_length": "12"}, "password_min_length must be 16 or more"),
        ({"lockout_failures": "0"}, "lockout_failures must be a whole number above 0"),
        ({"tls_mode": "uploaded"}, "tls_cert_file is required when tls_mode is uploaded"),
        ({"tls_mode": "internal-ca", "tls_acme_url": "http://ca.sample.test"}, "https://"),
        ({"tls_cert_file": "/nowhere"}, "tls_cert_file is used only when tls_mode is uploaded"),
        ({"sso_issuer": "https://idp.sample.test"}, "used only in sso or both sign-in mode"),
        ({"log_forward": "tcp://siem.sample.test:514"}, "log_forward must be syslog://"),
        ({"first_admin_name": "O'Brien"}, "may not contain a single quote"),
        ({"first_admin_email": "nobody"}, "first_admin_email is not an email address"),
        ({"example_pack": "maybe"}, "example_pack must be yes or no"),
    ],
)
def test_bad_answers_are_refused(tmp_path: Path, over: dict[str, str], why: str) -> None:
    assert any(why in p for p in _refused(_sample(tmp_path, **over)))


@pytest.mark.parametrize(
    ("password", "missing"),
    [
        ("Short-Pw0rd!", "at least 16 characters"),
        ("sample-admin-passw0rd!", "an upper-case letter"),
        ("SAMPLE-ADMIN-PASSW0RD!", "a lower-case letter"),
        ("Sample-Admin-Password!", "a number"),
        ("SampleAdminPassw0rdXyz", "a special character"),
    ],
)
def test_first_administrator_password_rules(tmp_path: Path, password: str, missing: str) -> None:
    (tmp_path / "pw").write_text(password, encoding="utf-8")
    problems = _refused(_sample(tmp_path, first_admin_password_file=str(tmp_path / "pw")))
    assert any(missing in p and "design 11.1" in p for p in problems)


def test_sso_mode_has_no_local_first_administrator(tmp_path: Path) -> None:
    problems = _refused({**_sample(tmp_path, signin_mode="sso"), **_sso(tmp_path)})
    assert any("first_admin_username is not used in sso mode" in p for p in problems)


def test_wizard_asks_and_keeps_the_password_out_of_the_answers(tmp_path: Path) -> None:
    replies = [
        "bidsuite.sample.test",
        "",
        "Standard",
        "",
        "",
        "5",
        "15",
        "480",
        "sample-admin",
        "SAMPLE Administrator",
        "admin@sample.test",
        SAMPLE_PASSWORD,
        SAMPLE_PASSWORD,
        "",
        "",  # B115: work types (both)
        "",  # B115: business units (later)
        "",
    ]
    out = io.StringIO()
    values = answers.wizard(io.StringIO("\n".join(replies) + "\n"), out, tmp_path)
    stored = tmp_path / "first_admin_password"
    assert values["first_admin_password_file"] == str(stored)
    assert stored.read_text(encoding="utf-8").strip() == SAMPLE_PASSWORD
    assert stored.stat().st_mode & 0o777 == 0o400
    assert (values["tls_mode"], values["signin_mode"], values["example_pack"]) == (
        "self-signed",
        "local",
        "no",
    )
    assert values["work_types"] == "both" and "business_units" not in values  # B115
    assert SAMPLE_PASSWORD not in answers.dump(values) + out.getvalue()
    mismatch = [*replies[:11], SAMPLE_PASSWORD, "Other-Passw0rd-Typed!"]
    with pytest.raises(answers.Stop, match="differ"):
        answers.wizard(io.StringIO("\n".join(mismatch) + "\n"), io.StringIO(), tmp_path / "x")


# ---- compose.yaml and Caddyfile take the install values ---------------------------------
@needs_cli
def test_compose_takes_the_install_settings(tmp_path: Path) -> None:
    values = {**_sample(tmp_path, signin_mode="both", tls_mode="public"), **_sso(tmp_path)}
    (tmp_path / "answers").write_text(answers.dump(answers.check(values)), encoding="utf-8")
    images = [
        f"--image=BIDSUITE_IMAGE_APP=sample.test/bidsuite-app@{APP_DIGEST}",
        f"--image=BIDSUITE_IMAGE_DB=sample.test/postgres@{DB_DIGEST}",
    ]
    files = [
        "--compose-env",
        str(tmp_path / "bidsuite.env"),
        "--app-env",
        str(tmp_path / "app.env"),
    ]
    dirs = ["--tls-dir", str(tmp_path / "tls"), "--secrets-dir", str(tmp_path / "secrets")]
    assert (
        answers.main(["env", "--answers", str(tmp_path / "answers"), *files, *dirs, *images]) == 0
    )
    for name in ("bidsuite.env", "app.env"):
        assert (tmp_path / name).stat().st_mode & 0o777 == 0o600
    clean = {k: s for k, s in os.environ.items() if not k.startswith("BIDSUITE_")}
    result = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "docker",
            "compose",
            "--env-file",
            str(tmp_path / "bidsuite.env"),
            "-f",
            str(COMPOSE),
            "config",
            "--format",
            "json",
        ],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        env=clean,
    )
    config = json.loads(result.stdout)
    services, secrets = config["services"], config["secrets"]
    for name in ("web", "worker"):
        environment = services[name]["environment"]
        assert environment["BIDSUITE_SECURITY_PROFILE"] == "Standard"
        assert environment["BIDSUITE_SIGNIN_MODE"] == "both"
        assert environment["BIDSUITE_SSO_ADMIN_GROUP"] == "SAMPLE BidSuite Administrators"
        secret_file = environment["BIDSUITE_SSO_CLIENT_SECRET_FILE"]
        assert secret_file == "/run/secrets/sso_client_secret"  # noqa: S105
        assert services[name]["image"] == f"sample.test/bidsuite-app@{APP_DIGEST}"
    assert services["db"]["image"] == f"sample.test/postgres@{DB_DIGEST}"
    assert services["proxy"]["environment"]["BIDSUITE_TLS_MODE"] == "public"
    assert services["scan"]["image"] == "clamav/clamav:stable"  # not in the SAMPLE images
    assert secrets["db_postgres_password"]["file"] == str(
        tmp_path / "secrets" / "db_postgres_password"
    )
    assert secrets["sso_client_secret"]["file"] == str(tmp_path / "secrets" / "sso_client_secret")
    assert (str(tmp_path / "tls"), "/etc/caddy/tls") in {
        (v["source"], v["target"]) for v in services["proxy"]["volumes"]
    }
    assert "SAMPLE-client-secret" not in result.stdout and SAMPLE_PASSWORD not in result.stdout


@needs_docker
@pytest.mark.parametrize(
    ("mode", "issuer"),
    [
        ("self-signed", {"module": "internal"}),
        ("public", None),
        ("internal-ca", {"module": "acme", "ca": "https://ca.sample.test/acme/directory"}),
        ("uploaded", "load_files"),
    ],
)
def test_caddyfile_serves_each_tls_mode(mode: str, issuer: Any) -> None:
    result = b04._run(
        "docker",
        "run",
        "--rm",
        "-e=BIDSUITE_HOSTNAME=bidsuite.sample.test",
        f"-e=BIDSUITE_TLS_MODE={mode}",
        "-e=BIDSUITE_TLS_ACME_URL=https://ca.sample.test/acme/directory",
        f"-v={CADDYFILE}:/etc/caddy/Caddyfile:ro",
        "caddy:2.11",
        "caddy",
        "adapt",
        "--config",
        "/etc/caddy/Caddyfile",
    )
    assert result.returncode == 0, result.stderr
    tls = json.loads(result.stdout).get("apps", {}).get("tls", {})
    if issuer is None:  # Caddy's automatic HTTPS from a public authority
        assert tls == {}
    elif issuer == "load_files":
        assert tls["certificates"]["load_files"][0]["key"] == "/etc/caddy/tls/key.pem"
    else:
        used = tls["automation"]["policies"][0]["issuers"][0]
        assert issuer.items() <= used.items()


# ---- Steps 5 and 6 on a host (root in a container) --------------------------------------
HOST_SCRIPT = r"""
set -u
/opt/stamp.sh --repo sample-org/bidsuite --tag v0.0.0-sample --app-image sample.test/app \
  /opt/repo/installer/install.sh /tmp/install.sh >/dev/null
rel=/etc/bidsuite/release/v0.0.0-sample
mkdir -p "$rel"
cp /opt/repo/installer/answers.py /opt/repo/deploy/compose.yaml /opt/repo/deploy/Caddyfile "$rel/"
# Stand-in age-keygen (B06a: step 6 makes the backup key; this image has no age package).
age-keygen() { [[ "$1" == -o ]] && printf 'SAMPLE-AGE-IDENTITY\n' > "$2"; }
run() { (BIDSUITE_INSTALL_SOURCED=1; set -euo pipefail; source /tmp/install.sh;
         ANSWERS_FILE="$1"; configure; make_secrets) >> /tmp/run.log 2>&1; echo "rc=$?"; }
echo ---ENCLAVE; run /opt/answers/enclave
ls -A /etc/bidsuite/secrets; test -e /etc/bidsuite/bidsuite.env && echo SETTINGS-WRITTEN
echo ---FIRST; run /opt/answers/standard
stat -c '%a %u %n' /etc/bidsuite /etc/bidsuite/secrets /etc/bidsuite/secrets/* \
  /etc/bidsuite/bidsuite.env /etc/bidsuite/app.env /etc/bidsuite/answers /etc/bidsuite/deploy/*
sha256sum /etc/bidsuite/secrets/django_secret_key /etc/bidsuite/secrets/postgres_password \
  /etc/bidsuite/secrets/db_postgres_password /etc/bidsuite/secrets/ai_key | cut -c1-64 > /tmp/first
cmp -s /etc/bidsuite/secrets/postgres_password /etc/bidsuite/secrets/db_postgres_password \
  && echo SAME-DB-PASSWORD
echo ---SECOND; run /opt/answers/standard
sha256sum /etc/bidsuite/secrets/django_secret_key /etc/bidsuite/secrets/postgres_password \
  /etc/bidsuite/secrets/db_postgres_password /etc/bidsuite/secrets/ai_key | cut -c1-64 \
  | cmp -s - /tmp/first && echo KEPT
echo ---LOG; cat /tmp/run.log
for f in django_secret_key postgres_password ai_key; do
  grep -qF -- "$(cat /etc/bidsuite/secrets/$f)" /tmp/run.log /etc/bidsuite/*.env \
    /etc/bidsuite/answers && echo "LEAK $f"
done
grep -rqF -- "$(cat /opt/answers/sample_admin_password)" /tmp/run.log /etc/bidsuite/*.env \
  /etc/bidsuite/answers && echo "LEAK password"
true
"""


@needs_docker
def test_steps_5_and_6_write_settings_and_secrets_on_the_host(tmp_path: Path) -> None:
    folder = tmp_path / "answers"
    folder.mkdir()
    in_container = "/opt/answers/sample_admin_password"
    standard = _sample(folder, first_admin_password_file=in_container)
    enclave = _sample(folder, security_profile="Enclave", lockout_failures="<drop>")
    for name, values in (("standard", standard), ("enclave", enclave)):
        lines = (f"{k}: '{s}'" for k, s in values.items())
        (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    for path in folder.iterdir():
        path.chmod(0o644)
    result = b04._run(
        "docker",
        "run",
        "--rm",
        f"-v={REPO}:/opt/repo:ro",
        f"-v={folder}:/opt/answers:ro",
        f"-v={b04.STAMP}:/opt/stamp.sh:ro",
        "python:3.14-slim-trixie",
        "bash",
        "-c",
        HOST_SCRIPT,
    )
    out = result.stdout
    assert result.returncode == 0, out + result.stderr
    enclave_part, rest = out.split("---ENCLAVE", 1)[1].split("---FIRST", 1)
    # AT-G1 (installer part): the refused Enclave answers leave no settings and no secrets.
    assert "rc=1" in enclave_part and "SETTINGS-WRITTEN" not in enclave_part
    assert enclave_part.split("rc=1", 1)[1].strip() == ""  # secrets folder is empty
    first, rest = rest.split("---SECOND", 1)
    second, log = rest.split("---LOG", 1)
    assert "rc=0" in first and "rc=0" in second
    modes = {
        line.split()[2]: tuple(line.split()[:2])
        for line in first.splitlines()
        if line.count(" ") == 2 and line.split()[2].startswith("/etc")
    }
    secrets = "/etc/bidsuite/secrets"
    assert modes["/etc/bidsuite"] == ("700", "0") and modes[secrets] == ("700", "0")
    assert modes[f"{secrets}/django_secret_key"] == ("400", "10001")
    assert modes[f"{secrets}/postgres_password"] == ("400", "10001")
    assert modes[f"{secrets}/db_postgres_password"] == ("400", "999")
    assert modes[f"{secrets}/first_admin_password"] == ("400", "0")
    assert modes[f"{secrets}/backup_key"] == ("400", "0")  # B06a
    assert modes[f"{secrets}/ai_key"] == ("400", "10001")  # B87
    assert f"{secrets}/sso_client_secret" not in modes  # local mode
    for name in ("bidsuite.env", "app.env", "answers"):
        assert modes[f"/etc/bidsuite/{name}"] == ("600", "0")
    assert modes["/etc/bidsuite/deploy/compose.yaml"] == ("644", "0")
    assert "SAME-DB-PASSWORD" in first and "KEPT" in second
    assert "lockout_failures is required (design 11.1 account controls, Enclave profile)" in log
    assert "Kept the existing django_secret_key" in log
    assert "LEAK" not in log


# ---- Barebones Ubuntu 26.04 through step 6 (B04's SAMPLE release) -----------------------
@needs_docker
def test_barebones_install_reaches_secrets(env: b04.Env, tmp_path: Path) -> None:
    folder = tmp_path / "sample-answers"
    folder.mkdir()
    in_container = "/opt/sample-answers/sample_admin_password"
    values = _sample(folder, first_admin_password_file=in_container)
    (folder / "answers").write_text("\n".join(f"{k}: '{s}'" for k, s in values.items()), "utf-8")
    for path in folder.iterdir():
        path.chmod(0o644)
    post = "echo ---STATE; stat -c '%a %u %n' /etc/bidsuite/secrets/* /etc/bidsuite/*.env\n"
    post += "grep -c . /var/log/sample-cosign.log; cat /etc/bidsuite/bidsuite.env"
    result = env.run(
        "ubuntu:26.04",
        stop_after="secrets",
        options="--answers /opt/sample-answers/answers",
        extra=(f"-v={folder}:/opt/sample-answers:ro",),
        post=post,
    )
    out = result.stdout
    assert result.returncode == 0, out[-4000:] + result.stderr[-4000:]
    for text in ("5 of 8: Configuration", "6 of 8: Secrets", "Stopped after step: secrets."):
        assert text in out
    state = out.split("---STATE", 1)[1]
    assert "400 10001 /etc/bidsuite/secrets/django_secret_key" in state
    assert "400 999 /etc/bidsuite/secrets/db_postgres_password" in state
    assert "600 0 /etc/bidsuite/app.env" in state
    assert "400 0 /etc/bidsuite/secrets/backup_key" in state  # B06a: real age-keygen
    assert f"\n{len(b04.RELEASE_FILES) + 1}\n" in state  # every signed file + the app image
    assert "BIDSUITE_IMAGE_APP='sample-registry.test:" in state and "@sha256:" in state
    assert SAMPLE_PASSWORD not in out


def test_get_reads_a_key_given_after_the_answers_option(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """install.sh step 7 runs "get --answers FILE key"; Python 3.12 on 24.04 parses it (B47b1)."""
    (tmp_path / "answers").write_text(
        answers.dump(answers.check(_sample(tmp_path))), encoding="utf-8"
    )
    assert answers.main(["get", "--answers", str(tmp_path / "answers"), "security_profile"]) == 0
    assert capsys.readouterr().out.strip() == "Standard"
