"""B06b: bidsuite update (design 4.2 step 8, 4.3, 4.5; B06b plan Q1-Q9).

Done when: the update part of AT-I2 passes ("A manifest listing a component past its
supported-until date stops install and update"): test_at_i2_update_refuses_end_of_life.

One barebones ubuntu:26.04 host is installed from B05b's SAMPLE release (release
v0.0.0-sample), then `bidsuite update --yes` runs against SAMPLE newer releases served by
B04's SAMPLE release server, in this order:
  expired  v0.0.1-sample, a component past its supported-until date: refused, host unchanged
  older    v0.0.2-sample, manifest created before the installed one: refused, host unchanged
  broken   v0.0.4-sample, its compose.yaml names settings that do not exist, so migrations
           fail after the backup and stop: rolled back to v0.0.0-sample, records unchanged
  good     v0.0.5-sample, a new app image digest: updated, healthy, records kept
  again    the same v0.0.5-sample: refused ("already runs")
cosign is B04's SAMPLE stand-in: the real signature checks stay Not verified until the
first tagged release. A real Django or PostgreSQL major upgrade is Not verified (the
SAMPLE app image is the same build with one more layer; no new migration exists).
"""

import json
import re
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
import test_b04_install as b04
import test_b05a_wizard as b05a
import test_b05b_start as b05b
import test_b06_backup as b06

REPO = Path(__file__).resolve().parents[1]
INSTALL = REPO / "installer" / "install.sh"
BIDSUITE = REPO / "installer" / "bidsuite.sh"
env = b04.env  # B04's SAMPLE release server and registry (module fixture)
full = b05b.full  # B05b's SAMPLE release with the four images by digest
needs_docker = b04.needs_docker
SHELL = b05b.SHELL
INSTALLED_TAG = b04.TAG  # v0.0.0-sample
RELEASES = {  # name: (tag, created, expired component, broken settings)
    "expired": ("v0.0.1-sample", "2026-11-27", True, False),
    "older": ("v0.0.2-sample", "2026-11-01", False, False),
    "broken": ("v0.0.4-sample", "2026-11-28", False, True),
    "good": ("v0.0.5-sample", "2026-11-28", False, False),
}


# ---- Static checks ----------------------------------------------------------------------
def test_update_mode_checks_the_release_before_changing_the_host() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    # Q4/Q6: release check before packages, no secrets step; a refusal changes nothing.
    assert 'UPDATE_STEPS="preflight release packages images config start finish"' in text
    update = text.split("update_start() {", 1)[1].split("\n}\n", 1)[0]
    assert "migrate_db" in update and "up -d --no-build --wait" in update
    migrate = text.split("migrate_db() {", 1)[1].split("\n}\n", 1)[0]  # B114
    assert "migrate --noinput" in migrate
    assert "docker compose --env-file" not in update  # always through compose() (B05a)
    assert '"$COMMAND" backup' in text and '"$COMMAND" restore "$UPDATE_BACKUP" --yes' in text
    assert "--answers nor --stop-after" in text and "already runs" in text


def test_update_verifies_the_new_installer_against_the_installed_root() -> None:
    text = BIDSUITE.read_text(encoding="utf-8")
    cmd = text.split("cmd_update() {", 1)[1].split("\n}\n", 1)[0]
    assert "--offline" in cmd and "--certificate-identity-regexp" in cmd
    assert '"$RELEASE_DIR/$tag/sigstore-trusted-root.json"' in cmd
    assert cmd.index("verify-blob") < cmd.index('bash "$WORK/install.sh"')
    assert "wget" not in text


# ---- The barebones host -----------------------------------------------------------------
def _new_app_digest(env: b04.Env) -> str:
    """The SAMPLE app image with one more layer: a new digest for the good update."""
    folder = env.root / "b06b-app"
    folder.mkdir(exist_ok=True)
    (folder / "Dockerfile").write_text(
        'FROM bidsuite-b05b-app:sample-library\nLABEL sample.b06b="SAMPLE update"\n', "utf-8"
    )
    made = b04._run("docker", "build", "-t", "bidsuite-b06b-app:sample", str(folder))
    assert made.returncode == 0, made.stderr[-3000:]
    return b05b._push_image(
        "bidsuite-b06b-app:sample", f"127.0.0.1:{env.reg_port}/sample/bidsuite-app:b06b"
    )


def _publish(env: b04.Env, full: str, name: str, app_digest: str) -> str:
    tag, created, expired, broken = RELEASES[name]
    www = env.root / "www"
    folder = www / f"b06b-{name}"
    shutil.copytree(www / full, folder)
    manifest = json.loads((folder / "release-manifest.json").read_text(encoding="utf-8"))
    manifest.update(release=tag, created=created)
    for comp in manifest["components"]:
        if comp["name"] == "bidsuite-app" and name == "good":
            comp["image_digest"] = app_digest
        if comp["name"] == "caddy" and expired:
            comp["supported_until"] = "2020-01-01"
    (folder / "release-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if broken:
        compose = folder / "compose.yaml"
        text = compose.read_text(encoding="utf-8")
        assert "app.config.settings.prod" in text
        compose.write_text(
            text.replace("app.config.settings.prod", "app.config.settings.sample_missing")
        )
    latest = www / f"latest-{name}"
    latest.mkdir()
    url = f"https://sample-release.test:{env.https_port}"
    stamped = b04._run(
        str(b04.STAMP),
        "--repo",
        b04.SAMPLE_REPO,
        "--tag",
        tag,
        "--app-image",
        f"{env.registry}/sample/bidsuite-app",
        "--base-url",
        f"{url}/b06b-{name}",
        "--latest-url",
        f"{url}/latest-{name}",
        str(INSTALL),
        str(latest / "install.sh"),
    )
    assert stamped.returncode == 0, stamped.stderr
    (latest / "install.sh.sigstore.json").write_text('{"SAMPLE": "bundle"}', encoding="utf-8")
    return f"{url}/latest-{name}"


SNAP = r"""
snap() {  # what a refused update must leave alone
  cat /etc/bidsuite/installed-release
  sha256sum /etc/bidsuite/bidsuite.env /etc/bidsuite/app.env /etc/bidsuite/answers \
    /etc/bidsuite/deploy/* /usr/local/sbin/bidsuite
  ls /etc/bidsuite/release /srv/bidsuite/backups; ls -d /etc/bidsuite/before-update-* 2>/dev/null
  docker ps -q --no-trunc | sort
}
upd() {  # upd NAME URL: bidsuite update from that SAMPLE latest-release address
  sed -i "s#^LATEST_URL=.*#LATEST_URL=$2#" /etc/bidsuite/release-source
  echo "---$1"; bidsuite update --yes 2>&1; echo "$1-rc=$?"
}
"""


def _post(urls: dict[str, str]) -> str:
    check_pw = f"{b06.CHECK_PW} sample-admin) < /opt/t/sample_admin_password"
    health = f"{SHELL} ps --format 'SVC {{{{.Service}}}} {{{{.Health}}}}'"
    return (
        b06.DUMP
        + SNAP
        + rf"""
echo ---SOURCE; cat /etc/bidsuite/release-source
snap > /opt/xfer/before.txt; dump > /opt/xfer/db-before.txt
: > /var/log/sample-cosign.log
upd expired {urls["expired"]}; snap > /opt/xfer/after-expired.txt
upd older {urls["older"]}; snap > /opt/xfer/after-older.txt
upd again-installed {urls["installed"]}
upd broken {urls["broken"]}
cat /etc/bidsuite/installed-release; dump > /opt/xfer/db-after-broken.txt; {health}; {check_pw}
upd good {urls["good"]}
echo ---AFTER-GOOD; cat /etc/bidsuite/installed-release; {health}; {check_pw}
docker inspect --format 'WEB-IMAGE {{{{.Config.Image}}}}' $({SHELL} ps -q web)
curl -ksS --resolve bidsuite.sample.test:443:127.0.0.1 -o /dev/null -w 'HTTP %{{http_code}}\n' \
  https://bidsuite.sample.test/accounts/login/
grep -A2 '^Update (UTC' /var/log/bidsuite/install.log; stat -c '%a %u' /var/log/bidsuite/install.log
bidsuite versions | head -n 1; cat /etc/bidsuite/release-source
dump > /opt/xfer/db-after-good.txt
upd again {urls["good"]}
echo ---COSIGN; grep verify-blob /var/log/sample-cosign.log | grep -c identity-regexp
"""
    )


@pytest.fixture(scope="module")
def updated(
    env: b04.Env, full: str, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[str, Path, str]]:
    tmp = tmp_path_factory.mktemp("b06b")
    t, xfer = tmp / "t", tmp / "xfer"
    t.mkdir()
    xfer.mkdir()
    values = b05a._sample(t, first_admin_password_file="/opt/t/sample_admin_password")  # noqa: S106
    (t / "answers").write_text("".join(f"{k}: '{v}'\n" for k, v in values.items()), "utf-8")
    for path in t.iterdir():
        path.chmod(0o644)
    digest = _new_app_digest(env)
    urls = {name: _publish(env, full, name, digest) for name in RELEASES}
    # The installed host's own release, served as "latest": the same tag is refused.
    (env.root / "www" / "latest-installed").mkdir()
    shutil.copy(env.installer(full), env.root / "www" / "latest-installed" / "install.sh")
    (env.root / "www" / "latest-installed" / "install.sh.sigstore.json").write_text("{}", "utf-8")
    urls["installed"] = f"https://sample-release.test:{env.https_port}/latest-installed"
    result = env.run(
        "ubuntu:26.04",
        release=full,
        stop_after="finish",
        options="--answers /opt/t/answers",
        extra=(f"-v={t}:/opt/t:ro", f"-v={xfer}:/opt/xfer"),
        post=_post(urls),
    )
    out = result.stdout + result.stderr
    (tmp / "host.log").write_text(out, encoding="utf-8")  # to debug
    assert result.returncode == 0, out[-6000:]
    assert "BidSuite is ready" in out
    yield out, xfer, digest


def _part(out: str, name: str) -> str:
    return out.split(f"---{name}\n", 1)[1].split(f"{name}-rc=", 1)[0]


def _rc(out: str, name: str) -> str:
    match = re.search(rf"^{name}-rc=(\d+)$", out, re.M)
    assert match, name
    return match.group(1)


@needs_docker
def test_at_i2_update_refuses_end_of_life(updated: tuple[str, Path, str]) -> None:
    out, xfer, _ = updated
    before = (xfer / "before.txt").read_text(encoding="utf-8")
    assert before.startswith(INSTALLED_TAG + "\n")
    expired = _part(out, "expired")
    assert _rc(out, "expired") == "1"
    assert "caddy: past its supported-until date 2020-01-01" in expired
    assert "failed the end-of-life check" in expired
    # Q4: the release check runs first: no packages, images, backup or settings change.
    assert "2 of 8" not in expired and "Pulled" not in expired and "Backup written" not in expired
    assert (xfer / "after-expired.txt").read_text(encoding="utf-8") == before


@needs_docker
def test_update_refuses_an_older_or_the_same_release(updated: tuple[str, Path, str]) -> None:
    out, xfer, _ = updated
    before = (xfer / "before.txt").read_text(encoding="utf-8")
    older = _part(out, "older")
    assert _rc(out, "older") == "1" and "is older than the installed v0.0.0-sample" in older
    assert (xfer / "after-older.txt").read_text(encoding="utf-8") == before
    assert _rc(out, "again-installed") == "1"
    assert f"already runs {INSTALLED_TAG}" in _part(out, "again-installed")
    assert _rc(out, "again") == "1" and "already runs v0.0.5-sample" in _part(out, "again")


@needs_docker
def test_failed_update_rolls_back_to_the_backup(updated: tuple[str, Path, str]) -> None:
    out, xfer, _ = updated
    broken = out.split("---broken\n", 1)[1].split("---good\n", 1)[0]
    assert _rc(out, "broken") == "1"
    assert "Backup written: /srv/bidsuite/backups/bidsuite-" in broken
    assert (
        "database migrations failed" in broken and "Rolled back: v0.0.0-sample runs again" in broken
    )
    after = broken.split("broken-rc=1\n", 1)[1]
    assert after.startswith(INSTALLED_TAG + "\n") and "PW-OK" in after
    assert all(f"SVC {s} healthy" in after for s in ("proxy", "web", "worker", "db", "scan"))
    db_before = (xfer / "db-before.txt").read_text(encoding="utf-8")
    assert (xfer / "db-after-broken.txt").read_text(encoding="utf-8") == db_before


@needs_docker
def test_update_backs_up_migrates_and_starts_the_new_release(
    updated: tuple[str, Path, str],
) -> None:
    out, xfer, digest = updated
    good = _part(out, "good")
    assert _rc(out, "good") == "0"
    assert "Backup written: /srv/bidsuite/backups/bidsuite-" in good
    assert "Health check passed" in good
    assert "Updated v0.0.0-sample to v0.0.5-sample. The backup taken first: /srv/" in good
    after = out.split("---AFTER-GOOD\n", 1)[1]
    assert "Backup taken first: /srv/bidsuite/backups/bidsuite-" in after
    assert after.startswith("v0.0.5-sample\n") and "PW-OK" in after and "HTTP 200" in after
    assert all(f"SVC {s} healthy" in after for s in ("proxy", "web", "worker", "db", "scan"))
    assert "WEB-IMAGE sample-registry.test:" in after and digest in after.split("WEB-IMAGE", 1)[1]
    assert (
        "Update (UTC" in after
        and "v0.0.0-sample -> v0.0.5-sample" in after
        and "\n600 0\n" in after
    )
    assert "Release: v0.0.5-sample" in after
    assert r"SIGNER_RE=^https://github\.com/sample-org/bidsuite/\.github/" in after
    # Records survive the update: every row from before is still there.
    db_before = (xfer / "db-before.txt").read_text(encoding="utf-8")
    db_after = (xfer / "db-after-good.txt").read_text(encoding="utf-8").splitlines()
    assert "sample-admin" in db_before and set(db_before.splitlines()) <= set(db_after) | {""}
    assert int(out.split("---COSIGN\n", 1)[1].split()[0]) >= 4  # each update checked install.sh
