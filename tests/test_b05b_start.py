"""B05b: install.sh part 2b (design 4.2 step 7, 11.1; B05 plan Q9-Q15, B05b plan Q1-Q6).

Done when: test_at_i1_one_command_install passes on a barebones ubuntu:26.04 (healthy
stack, sign-in page, seeded Master Library, install log listing every package the
installer added) and the Enclave break-glass part of AT-G1 passes (the same container,
reinstalled with Enclave answers). B47b1: the same test runs on barebones ubuntu:24.04 too.

The barebones run reuses B04's SAMPLE release server and registry with a fuller SAMPLE
release: the real app image built from the Dockerfile with a SAMPLE library layered on
top (library/manifest.json ships empty, B14 Q3), and caddy, postgres and clamav copied
into the local registry. All answers, passwords and library files are SAMPLE values.
"""

import hashlib
import io
import json
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
import test_b04_install as b04
import test_b05a_wizard as b05a
from django.core.management import call_command
from django.core.management.base import CommandError

from app.core.contracts import Role
from app.core.models import AccountKind, ChangeLog, User

REPO = Path(__file__).resolve().parents[1]
answers = b05a.answers
env = b04.env  # B04's SAMPLE release server and registry (module fixture)
needs_docker = b04.needs_docker
# SAMPLE password, made up for these tests only.
SAMPLE_PASSWORD = "Sample-Glass-Passw0rd-1!"  # noqa: S105  # pragma: allowlist secret
SITE = "bidsuite.sample.test"
ATW = REPO / "tests" / "b47_installed_atw.py"  # B47: AT-W1 to AT-W4 on the installed stack


# ---- answers.py: get and password ----------------------------------------------------
def test_make_password_meets_the_11_1_rule() -> None:
    for length in (24, 30):
        made = {answers.make_password(length) for _ in range(20)}
        assert len(made) == 20
        assert all(len(p) == length and not answers.password_problems(p, length) for p in made)


def test_password_command_writes_a_root_only_file_and_keeps_an_existing_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "break-glass-1"
    assert answers.main(["password", "--out", str(out), "--length", "8"]) == 0
    password = out.read_text(encoding="utf-8").strip()
    assert len(password) == answers.PASSWORD_FLOOR  # never shorter than the 11.1 floor
    assert out.stat().st_mode & 0o777 == 0o400
    assert answers.main(["password", "--out", str(out)]) == 1
    assert out.read_text(encoding="utf-8").strip() == password
    assert password not in capsys.readouterr().out


def test_get_reads_one_checked_value(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    checked = tmp_path / "answers"
    checked.write_text(answers.dump(answers.check(b05a._sample(tmp_path))), encoding="utf-8")
    for key, value in (("example_pack", "no"), ("signin_mode", "local"), ("nothing", "")):
        assert answers.main(["get", "--answers", str(checked), key]) == 0
        assert capsys.readouterr().out == value + "\n"


# ---- manage.py create_administrator ----------------------------------------------------
def _create(*args: str, password: str = SAMPLE_PASSWORD) -> str:
    out = io.StringIO()
    old = sys.stdin
    sys.stdin = io.StringIO(password + "\n")
    try:
        call_command("create_administrator", *args, "--password-stdin", stdout=out)
    finally:
        sys.stdin = old
    return out.getvalue()


@pytest.mark.django_db
def test_create_first_administrator() -> None:
    said = _create("--username", "sample-admin", "--name", "SAMPLE Admin", "--email", "a@x.test")
    assert "Created the first Administrator sample-admin" in said
    user = User.objects.get(username="sample-admin")
    assert (user.role, user.account_kind, user.break_glass) == (
        Role.ADMINISTRATOR.value,
        AccountKind.LOCAL,
        False,
    )
    assert user.check_password(SAMPLE_PASSWORD) and not user.is_superuser
    assert (user.first_name, user.last_name, user.email) == ("SAMPLE", "Admin", "a@x.test")
    rows = ChangeLog.objects.filter(record_type="core.User", record_id=str(user.pk))
    assert rows.exists() and {r.source for r in rows} == {"system"}
    assert SAMPLE_PASSWORD not in json.dumps([r.new for r in rows])
    # A rerun keeps the account and its password.
    assert "Kept the existing" in _create("--username", "sample-admin", password="")
    assert User.objects.get(username="sample-admin").check_password(SAMPLE_PASSWORD)


@pytest.mark.django_db
def test_create_administrator_refusals() -> None:
    with pytest.raises(CommandError, match="password refused"):
        _create("--username", "weak", password="short")  # noqa: S106  # pragma: allowlist secret (SAMPLE weak password)
    assert not User.objects.filter(username="weak").exists()
    User.objects.create_user("sample-user", role=Role.USER.value)
    with pytest.raises(CommandError, match="not a matching local Administrator"):
        _create("--username", "sample-user")
    User.objects.create_user("sample-sso", role=Role.ADMINISTRATOR.value, account_kind="SSO")
    with pytest.raises(CommandError, match="not a matching local Administrator"):
        _create("--username", "sample-sso")
    with pytest.raises(CommandError, match="required"):
        call_command("create_administrator", "--username", "x")


@pytest.mark.django_db
def test_check_break_glass_needs_both_accounts() -> None:
    names = ("break-glass-1", "break-glass-2")
    with pytest.raises(CommandError, match="break-glass-1, break-glass-2"):
        call_command("create_administrator", "--check-break-glass", *names)
    _create("--username", names[0], "--break-glass")
    with pytest.raises(CommandError, match="missing or not usable: break-glass-2$"):
        call_command("create_administrator", "--check-break-glass", *names)
    _create("--username", names[1], "--break-glass")
    out = io.StringIO()
    call_command("create_administrator", "--check-break-glass", *names, stdout=out)
    assert "present" in out.getvalue()
    assert User.objects.get(username=names[1]).break_glass
    User.objects.filter(username=names[1]).update(is_active=False)
    with pytest.raises(CommandError, match="break-glass-2"):
        call_command("create_administrator", "--check-break-glass", *names)


# ---- Step 7 on a host with a stand-in docker (root in a container) ---------------------
STEP7_SCRIPT = r"""
set -u
/opt/stamp.sh --repo sample-org/bidsuite --tag v0.0.0-sample --app-image sample.test/app \
  /opt/repo/installer/install.sh /tmp/install.sh >/dev/null
rel=/etc/bidsuite/release/v0.0.0-sample
mkdir -p "$rel" /etc/bidsuite/secrets /etc/bidsuite/deploy
cp /opt/repo/installer/answers.py "$rel/"
cp /opt/answers/enclave /etc/bidsuite/answers
d="@sha256:$(printf 'c%.0s' $(seq 64))"
printf "BIDSUITE_IMAGE_APP='a$d'\nBIDSUITE_IMAGE_PROXY='p$d'\nBIDSUITE_IMAGE_DB='d$d'\n" \
  > /etc/bidsuite/bidsuite.env
# Stand-in docker: records arguments and standard input; the break-glass check fails.
docker() {
  printf 'ARGS %s\n' "$*" >> /tmp/docker.log
  if [[ "$*" == *--password-stdin* ]]; then printf 'STDIN %s\n' "$(cat)" >> /tmp/docker.log; fi
  if [[ "$*" == *"--check-break-glass break-glass-1 break-glass-2"* ]]; then return 1; fi
  if [[ "$*" == *--check-break-glass* ]]; then return 1; fi
  return 0
}
run() { (BIDSUITE_INSTALL_SOURCED=1; set -euo pipefail; source /tmp/install.sh;
         install -d /var/log/bidsuite; : > /var/log/bidsuite/dpkg-before.list
         : > /var/log/bidsuite/dpkg-after.list; start_and_seed) >> /tmp/run.log 2>&1
       echo "rc=$?"; }
echo ---NODIGEST; run; test -e /tmp/docker.log && echo DOCKER-CALLED
printf "BIDSUITE_IMAGE_SCAN='s$d'\n" >> /etc/bidsuite/bidsuite.env
echo ---ENCLAVE; run
stat -c '%a %u %n' /etc/bidsuite/secrets/break-glass-1 /etc/bidsuite/secrets/break-glass-2
test -e /var/log/bidsuite/install.log && echo LOG-WRITTEN
echo ---DOCKER; cat /tmp/docker.log
echo ---PASSWORD; cat /etc/bidsuite/secrets/break-glass-1
echo ---LOG; cat /tmp/run.log
"""


@needs_docker
def test_step_7_refuses_without_every_digest_and_stops_without_break_glass(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "answers"
    folder.mkdir()
    sso = b05a._sso(folder, sso_client_secret_file="/opt/answers/sample_sso_secret")  # noqa: S106
    values = b05a._sample(folder, security_profile="Enclave", signin_mode="sso") | sso
    for key in b05a.answers.ADMIN_KEYS:
        values.pop(key)
    checked = answers.check({**values, "sso_client_secret_file": str(folder / "sample_sso_secret")})
    (folder / "enclave").write_text(answers.dump(checked), encoding="utf-8")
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
        STEP7_SCRIPT,
    )
    out = result.stdout
    assert result.returncode == 0, out + result.stderr
    no_digest, rest = out.split("---NODIGEST", 1)[1].split("---ENCLAVE", 1)
    assert "rc=1" in no_digest and "DOCKER-CALLED" not in no_digest
    enclave, rest = rest.split("---DOCKER", 1)
    calls, rest = rest.split("---PASSWORD", 1)
    password, log = rest.split("---LOG", 1)
    password = password.strip()
    assert "BIDSUITE_IMAGE_SCAN is not set to an image by digest" in log
    # Enclave: two generated passwords, root-only; given on standard input only; stopped.
    assert "rc=1" in enclave and "LOG-WRITTEN" not in enclave
    assert "400 0 /etc/bidsuite/secrets/break-glass-1" in enclave
    assert "400 0 /etc/bidsuite/secrets/break-glass-2" in enclave
    assert "the Enclave profile needs both break-glass accounts (design 11.1)" in log
    args = [line for line in calls.splitlines() if line.startswith("ARGS")]
    assert any("run --rm --no-deps -T web python manage.py migrate --noinput" in a for a in args)
    assert any("up -d --no-build --wait --wait-timeout" in a for a in args)
    made = [a for a in args if "--break-glass --password-stdin" in a]
    assert len(made) == 2 and all("--env-file /etc/bidsuite/bidsuite.env" in a for a in made)
    assert not any(
        "create_administrator --username" in a and "--break-glass" not in a for a in args
    )
    assert f"STDIN {password}" in calls and len(password) == 24
    assert password not in "\n".join(args) and password not in log


# ---- Barebones Ubuntu 26.04: AT-I1 and the Enclave break-glass part of AT-G1 -----------
SAMPLE_LIBRARY = (  # folder, name, example
    ("Reference", "SAMPLE Reference note.txt", False),
    ("Estimating templates", "EXAMPLE SAMPLE template.txt", True),
)


def _push_image(source: str, ref: str) -> str:
    assert b04._run("docker", "tag", source, ref).returncode == 0
    pushed = b04._run("docker", "push", ref, timeout=900)
    match = re.search(r"digest: (sha256:[0-9a-f]{64})", pushed.stdout)
    assert match, pushed.stdout + pushed.stderr
    return match.group(1)


def _build_app(root: Path) -> str:
    """The real app image (Dockerfile) with a SAMPLE library layered over library/."""
    build = ["docker", "build", "--network=host", "-t", "bidsuite-b05b-app:sample"]
    build += [f"--build-arg={k}" for k in ("HTTPS_PROXY", "NO_PROXY") if k in os.environ]
    if os.environ.get("BIDSUITE_EXTRA_CA"):
        build.append(f"--secret=id=extra_ca,src={os.environ['BIDSUITE_EXTRA_CA']}")
    made = b04._run(*build, str(REPO), timeout=1500)
    assert made.returncode == 0, made.stdout[-3000:] + made.stderr[-3000:]
    lib = root / "sample-app" / "library"
    lib.mkdir(parents=True)
    entries = []
    for folder, name, example in SAMPLE_LIBRARY:
        data = f"SAMPLE library file: {name}\n".encode()
        (lib / name).write_bytes(data)
        entries.append(
            {
                "folder": folder,
                "name": name,
                "file": name,
                "version": 1,
                "sha256": hashlib.sha256(data).hexdigest(),
                "example": example,
            }
        )
    # B90: the install seeds the form library register (library/forms), whose files must be
    # Master Library entries, so the real entries (files already in the image) stay listed.
    shipped = json.loads((REPO / "library" / "manifest.json").read_text("utf-8"))["entries"]
    entries += shipped
    (lib / "manifest.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")
    (root / "sample-app" / "Dockerfile").write_text(
        "FROM bidsuite-b05b-app:sample\nCOPY library /srv/app/library\n", encoding="utf-8"
    )
    layered = b04._run(
        "docker", "build", "-t", "bidsuite-b05b-app:sample-library", str(root / "sample-app")
    )
    assert layered.returncode == 0, layered.stderr[-3000:]
    return "bidsuite-b05b-app:sample-library"


@pytest.fixture(scope="module")
def full(env: b04.Env) -> Iterator[str]:
    """A SAMPLE release with the four images compose.yaml takes by digest."""
    local, registry = f"127.0.0.1:{env.reg_port}", env.registry
    digests = {
        "bidsuite-app": _push_image(_build_app(env.root), f"{local}/sample/bidsuite-app:full")
    }
    third = {"caddy": "caddy:2.11", "postgres": "postgres:18", "clamav": "clamav/clamav:stable"}
    for name, image in third.items():
        digests[name] = _push_image(image, f"{local}/sample/{name}:full")
    common = {"supported_until": "2099-12-31", "supported_until_source": "SAMPLE"}
    comps = [{"name": "bidsuite-app", "kind": "image", "image": "built", "version": b04.TAG}]
    comps += [
        {"name": n, "kind": "image", "image": f"{registry}/sample/{n}:full", "version": "SAMPLE"}
        for n in third
    ]
    for comp in comps:
        comp.update(common, image_digest=digests[comp["name"]])
    b04._write_release(env.root / "www" / "full", comps)
    yield "full"


SHELL = (
    "cd /etc/bidsuite/deploy && "
    "docker compose --env-file /etc/bidsuite/bidsuite.env -f compose.yaml"
)
QUERY = (
    "from app.core.models import User, LibraryEntry; "
    "print('USERS', sorted((u.username, u.role, u.account_kind, u.break_glass) "
    "for u in User.objects.all())); "
    "print('LIBRARY', sorted((e.folder, e.name, e.example) "
    "for e in LibraryEntry.objects.all()))"
)
CHECK_PW = (
    "import sys; from app.core.models import User; "
    "u = User.objects.get(username=sys.argv[-1]); "
    "print('PW-OK' if u.check_password(sys.stdin.read().strip()) else 'PW-BAD')"
)
PKGS = "dpkg -l | awk '/^ii/ { sub(/:.*/, \"\", $2); print $2 }' | sort -u"
POST = rf"""
echo ---STANDARD; cat /var/log/bidsuite/install.log; stat -c '%a %u' /var/log/bidsuite/install.log
{SHELL} ps --format 'SVC {{{{.Service}}}} {{{{.Health}}}}'
curl -ksS --resolve {SITE}:443:127.0.0.1 https://{SITE}/accounts/login/ -o /tmp/login.html \
  -w 'HTTP %{{http_code}}\n'; grep -c 'name="password"' /tmp/login.html
({SHELL} exec -T web python manage.py shell -c "{QUERY}")
({SHELL} exec -T web python -c "import django; django.setup(); {CHECK_PW}" sample-admin) \
  < /opt/sample-answers/sample_admin_password
ls /etc/bidsuite/secrets
echo ---ATW
({SHELL} exec -T -e BIDSUITE_B47_RUN=1 -e BIDSUITE_B47_HOST={SITE} web \
  python manage.py shell -c "$(cat /opt/b47/b47_installed_atw.py)") > /tmp/atw.out 2>&1
grep '^AT-W' /tmp/atw.out || tail -n 40 /tmp/atw.out
echo ---ATW-END
{PKGS} > /tmp/pkgs-after; echo ---ADDED; comm -13 /tmp/pkgs-before /tmp/pkgs-after
echo ---ENCLAVE; cd /
({SHELL} down --volumes) >/dev/null 2>&1
rm -rf /srv/bidsuite /etc/bidsuite/answers /etc/bidsuite/*.env /etc/bidsuite/secrets \
  /etc/bidsuite/deploy /etc/bidsuite/tls /var/log/bidsuite/install.log
bash /opt/bidsuite-install.sh --answers /opt/sample-answers/enclave > /tmp/enclave.out 2>&1
echo "enclave-rc=$?"; tail -n 25 /tmp/enclave.out
({SHELL} exec -T web python manage.py shell -c "{QUERY}")
for n in break-glass-1 break-glass-2; do
  stat -c '%a %u %n' /etc/bidsuite/secrets/$n
  ({SHELL} exec -T web python -c "import django; django.setup(); {CHECK_PW}" $n) \
    < /etc/bidsuite/secrets/$n
  p=$(cat /etc/bidsuite/secrets/$n 2>/dev/null) || p=""
  [[ -z "$p" ]] && echo "NO-PASSWORD $n"
  [[ -n "$p" ]] && grep -qF -- "$p" /tmp/enclave.out /var/log/bidsuite/install.log \
    /etc/bidsuite/answers /etc/bidsuite/*.env && echo "LEAK $n"
done
grep -A3 '^Accounts' /var/log/bidsuite/install.log
"""


@needs_docker
@pytest.mark.parametrize("image", ["ubuntu:26.04", "ubuntu:24.04"])  # 24.04: B47b1
def test_at_i1_one_command_install(env: b04.Env, full: str, tmp_path: Path, image: str) -> None:
    folder = tmp_path / "sample-answers"
    folder.mkdir()
    pw = "/opt/sample-answers/sample_admin_password"
    standard = b05a._sample(folder, first_admin_password_file=pw, example_pack="yes")
    enclave = b05a._sample(folder, security_profile="Enclave", signin_mode="sso")
    enclave |= b05a._sso(folder, sso_client_secret_file="/opt/sample-answers/sample_sso_secret")  # noqa: S106
    for key in answers.ADMIN_KEYS:
        enclave.pop(key)
    for name, values in (("answers", standard), ("enclave", enclave)):
        lines = (f"{k}: '{s}'" for k, s in values.items())
        (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    for path in folder.iterdir():
        path.chmod(0o644)
    result = env.run(
        image,
        release=full,
        stop_after="start",
        options="--answers /opt/sample-answers/answers",
        extra=(f"-v={folder}:/opt/sample-answers:ro", f"-v={ATW}:/opt/b47/{ATW.name}:ro"),
        pre=f"{PKGS} > /tmp/pkgs-before",
        post=POST,
    )
    out = result.stdout
    (tmp_path / "container.log").write_text(out + result.stderr, encoding="utf-8")  # to debug
    assert result.returncode == 0, out[-6000:] + result.stderr[-4000:]
    for text in ("7 of 8: Start, migrations, seed and accounts", "Stopped after step: start."):
        assert text in out
    standard_part, enclave_part = out.split("---STANDARD", 1)[1].split("---ENCLAVE", 1)
    log, rest = standard_part.split("\n600 0\n", 1)
    # Healthy stack: all five containers healthy.
    health = dict(line.split()[1:3] for line in rest.splitlines() if line.startswith("SVC "))
    assert health == dict.fromkeys(("proxy", "web", "worker", "db", "scan"), "healthy"), rest
    # Sign-in page over HTTPS through the proxy.
    assert "HTTP 200" in rest and "\n1\n" in rest
    # Seeded Master Library (SAMPLE library, example pack yes) and the first Administrator.
    assert "('Reference', 'SAMPLE Reference note.txt', False)" in rest
    assert "('Estimating templates', 'EXAMPLE SAMPLE template.txt', True)" in rest
    assert "('sample-admin', 'Administrator', 'Local', False)" in rest and "PW-OK" in rest
    assert "first_admin_password" not in rest.split("PW-OK", 1)[1].split("---ADDED", 1)[0]
    # Install log lists every package the installer added (independent dpkg -l diff).
    # B47: AT-W1 to AT-W4 on this installed stack (tests/b47_installed_atw.py).
    atw = rest.split("---ATW\n", 1)[1].split("---ATW-END", 1)[0]
    assert atw.split("\n")[:4] == [f"AT-W{n} PASS" for n in range(1, 5)], atw
    added = rest.split("---ADDED", 1)[1].split()
    logged = log.split("Packages added:", 1)[1].split()
    assert added and sorted(logged) == sorted(added)
    assert {"docker-ce", "curl", "cosign"} <= set(logged)
    for key in ("BIDSUITE_IMAGE_APP", "BIDSUITE_IMAGE_PROXY", "BIDSUITE_IMAGE_DB", "SCAN"):
        assert re.search(rf"{key}\S*=\S+@sha256:[0-9a-f]{{64}}", log)
    assert "sample-admin (first Administrator)" in log
    assert b05a.SAMPLE_PASSWORD not in out
    # AT-G1 (Enclave break-glass part): an Enclave sso install has exactly the two local
    # break-glass Administrators, no first Administrator, root-only password files.
    assert "enclave-rc=0" in enclave_part, enclave_part
    assert (
        "USERS [('break-glass-1', 'Administrator', 'Local', True), "
        "('break-glass-2', 'Administrator', 'Local', True)]" in enclave_part
    )
    # B90: the shipped form library entries are listed too; no example-pack entry is.
    library = next(ln for ln in enclave_part.splitlines() if ln.startswith("LIBRARY ["))
    assert "('Reference', 'SAMPLE Reference note.txt', False)" in library, library
    assert "EXAMPLE SAMPLE template.txt" not in library and ", True)" not in library, library
    for n in ("break-glass-1", "break-glass-2"):
        assert f"400 0 /etc/bidsuite/secrets/{n}" in enclave_part
    assert enclave_part.count("PW-OK") == 2 and "LEAK" not in enclave_part
    assert "NO-PASSWORD" not in enclave_part
    assert "Break-glass passwords are in" in enclave_part


def test_dockerfile_ships_the_library() -> None:
    lines = (REPO / "Dockerfile").read_text(encoding="utf-8").splitlines()
    assert "COPY library ./library" in lines
