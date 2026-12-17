"""B06a: install.sh step 8 and the bidsuite command (design 4.2 step 8, 4.4; B06 plan Q1-Q12).

Done when: test_at_i4_backup_and_restore passes. Two separate barebones ubuntu:26.04 hosts
(and, since B47b1, two ubuntu:24.04 hosts)
are installed from B04's SAMPLE release (B05b's full release with the real app image), each
with its own generated secrets. Host A gets SAMPLE records (an Administrator, an audit
event, a bid file with its stored file), is backed up, and the backup and its key go to
host B, which restores them. Every table, sequence, trigger and stored file (content,
owner, mode) on B then matches A. "Bids" are Not verified: no Bid record exists yet (the
comparison covers every table, so it includes bids once the Bid block adds them).
systemd is a SAMPLE stand-in in these containers: the service's real boot behaviour is
Not verified.
"""

import re
import subprocess
from pathlib import Path

import pytest
import test_b04_install as b04
import test_b05a_wizard as b05a
import test_b05b_start as b05b

REPO = Path(__file__).resolve().parents[1]
BIDSUITE = REPO / "installer" / "bidsuite.sh"
INSTALL = REPO / "installer" / "install.sh"
env = b04.env  # B04's SAMPLE release server and registry (module fixture)
full = b05b.full  # B05b's SAMPLE release with the four images by digest
needs_docker = b04.needs_docker
# SAMPLE password, made up for this test only.
SAMPLE_PASSWORD_A = "Sample-Restore-Passw0rd-A!"  # noqa: S105  # pragma: allowlist secret
SHELL = b05b.SHELL


# ---- Static checks ----------------------------------------------------------------------
def test_command_never_uses_wget_and_backs_up_only_db_and_files() -> None:
    text = BIDSUITE.read_text(encoding="utf-8")
    assert "wget" not in text
    assert 'readonly PARTS="backup.json db.dump files.tar"' in text  # Q5: no /etc/bidsuite
    assert "/etc/bidsuite/secrets" not in text.split("readonly PARTS", 1)[1].split("cmd_restore")[0]


def test_rotate_ai_key_is_not_in_this_release() -> None:
    for cmd in ("rotate-ai-key",):  # update: B06b (tests/test_b06b_update.py)
        done = subprocess.run(  # noqa: S603
            ["bash", str(BIDSUITE), cmd],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 2 and "not available in this release" in done.stderr


def test_step_8_unit_starts_the_stack_without_building() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    unit = text.split("<<UNIT", 1)[1].split("\nUNIT\n", 1)[0]
    assert "Requires=docker.service" in unit and "Type=oneshot" in unit
    assert "up -d --no-build --wait" in unit and "WantedBy=multi-user.target" in unit
    assert 'readonly STEPS="preflight packages release images config secrets start finish"' in text
    assert 'STOP_AFTER="finish"' in text and ' age"' in text  # age in the base packages


# ---- AT-I4 ----------------------------------------------------------------------------
DATA = """
import hashlib, pathlib
from django.conf import settings
from app.core.audit import record_event
from app.core.models import AuditKind, BidFile
data = b"SAMPLE bid file for AT-I4\\n"
folder = pathlib.Path(settings.BIDSUITE_FILES_ROOT) / "SAMPLE-BID-1"
folder.mkdir(exist_ok=True)
(folder / "SAMPLE.txt").write_bytes(data)
BidFile.objects.create(bid_ref="SAMPLE-BID-1", name="SAMPLE.txt", revision=1,
    sha256=hashlib.sha256(data).hexdigest(), size=len(data), uploaded_by="1",
    path="SAMPLE-BID-1/SAMPLE.txt")
record_event(AuditKind.ADMIN_ACTION, "SAMPLE AT-I4 event", person="1", detail={"sample": "AT-I4"})
print("DATA-OK")
"""
PSQL = f"{SHELL} exec -T -u postgres db psql -At -U bidsuite -d bidsuite"
DUMP = r"""
dump() {  # every table's rows, sequences, triggers and the stored files
  local t
  for t in $(@PSQL@ -c "select tablename from pg_tables where schemaname = 'public' order by 1"); do
    echo "== $t"; @PSQL@ -c "COPY (SELECT * FROM \"$t\" ORDER BY 1) TO STDOUT"
  done
  echo "== sequences"; @PSQL@ -c "select sequencename, last_value from pg_sequences order by 1"
  echo "== triggers"
  @PSQL@ -c "select tgrelid::regclass, tgname from pg_trigger where not tgisinternal \
    order by 1::text, 2"
  echo "== files"; (cd /srv/bidsuite && find files -printf '%p %U %G %m\n' | sort &&
                    find files -type f -exec sha256sum {} + | sort)
}
""".replace("@PSQL@", PSQL)
CHECK_PW = f'({SHELL} exec -T web python -c "import django; django.setup(); {b05b.CHECK_PW}"'
HOST_A = rf"""
{DUMP}
echo ---STEP8
stat -c '%a %u %n' /usr/local/sbin/bidsuite /etc/systemd/system/bidsuite.service \
  /etc/bidsuite/secrets/backup_key /etc/bidsuite/installed-release
grep bidsuite /var/log/sample-systemctl.log
({SHELL} exec -T web python manage.py create_administrator --username sample-admin-a \
  --name "SAMPLE Admin A" --email a@sample.test --password-stdin) < /opt/t/pw_a
({SHELL} exec -T web python manage.py shell) < /opt/t/data.py
echo ---STATUS; bidsuite status; echo ---VERSIONS; bidsuite versions
dump > /opt/xfer/a.txt
echo ---BACKUP; bidsuite backup; echo "backup-rc=$?"
f=$(ls /srv/bidsuite/backups/bidsuite-*.tar.age); stat -c '%a %u' "$f"
age -d -i /etc/bidsuite/secrets/backup_key "$f" | tar -tf - | sort | tr '\n' ' '; echo
cp "$f" /opt/xfer/backup.tar.age; cp /etc/bidsuite/secrets/backup_key /opt/xfer/key
dump > /opt/xfer/a-after-backup.txt
"""
HOST_B = rf"""
{DUMP}
b=/opt/xfer/backup.tar.age
dump > /opt/xfer/b-before.txt
echo ---WRONGKEY; bidsuite restore "$b" --yes 2>&1; echo "rc=$?"
cp "$b" /tmp/tampered  # change byte 4000 to a different value (writing a fixed 'X' was a no-op
n=$(dd if=/tmp/tampered bs=1 skip=4000 count=1 2>/dev/null | od -An -tu1 | tr -d ' ')  # when
printf "\\$(printf '%03o' $(( (n + 1) % 256 )))" \
  | dd of=/tmp/tampered bs=1 seek=4000 conv=notrunc 2>/dev/null  # that byte was already 'X')
echo ---TAMPERED; bidsuite restore /tmp/tampered --key /opt/xfer/key --yes 2>&1; echo "rc=$?"
cp /etc/bidsuite/installed-release /tmp/rel; echo v9.9.9-sample > /etc/bidsuite/installed-release
echo ---RELEASE; bidsuite restore "$b" --key /opt/xfer/key --yes 2>&1; echo "rc=$?"
cp /tmp/rel /etc/bidsuite/installed-release
dump > /opt/xfer/b-refused.txt
echo ---RESTORE; bidsuite restore "$b" --key /opt/xfer/key --yes 2>&1; echo "restore-rc=$?"
dump > /opt/xfer/b-after.txt
{CHECK_PW} sample-admin-a) < /opt/t/pw_a
echo ---STATUS; bidsuite status
ls -d /srv/bidsuite/files.before-restore-*
"""


def _host(env: b04.Env, full: str, tmp: Path, post: str, image: str) -> str:
    result = env.run(
        image,
        release=full,
        stop_after="finish",
        options="--answers /opt/t/answers",
        extra=(f"-v={tmp / 't'}:/opt/t:ro", f"-v={tmp / 'xfer'}:/opt/xfer"),
        post=post,
    )
    out = result.stdout + result.stderr
    assert result.returncode == 0, out[-6000:]
    return out


@needs_docker
@pytest.mark.parametrize("image", ["ubuntu:26.04", "ubuntu:24.04"])  # 24.04: B47b1
def test_at_i4_backup_and_restore(env: b04.Env, full: str, tmp_path: Path, image: str) -> None:
    t, xfer = tmp_path / "t", tmp_path / "xfer"
    t.mkdir()
    xfer.mkdir()
    values = b05a._sample(t, first_admin_password_file="/opt/t/sample_admin_password")  # noqa: S106
    (t / "answers").write_text("".join(f"{k}: '{v}'\n" for k, v in values.items()), "utf-8")
    (t / "pw_a").write_text(SAMPLE_PASSWORD_A + "\n", encoding="utf-8")
    (t / "data.py").write_text(DATA, encoding="utf-8")
    for path in t.iterdir():
        path.chmod(0o644)

    a = _host(env, full, tmp_path, HOST_A, image)
    (tmp_path / "host-a.log").write_text(a, encoding="utf-8")  # to debug
    # Step 8: health check, command, service, sign-in address.
    assert "8 of 8: Finish" in a and "Health check passed" in a
    assert "Sign in at: https://bidsuite.sample.test/" in a and "Stopped after" not in a
    step8 = a.split("---STEP8", 1)[1]
    for line in (
        "700 0 /usr/local/sbin/bidsuite",
        "644 0 /etc/systemd/system/bidsuite.service",
        "400 0 /etc/bidsuite/secrets/backup_key",
        "600 0 /etc/bidsuite/installed-release",
        "enable bidsuite.service",
    ):
        assert line in step8
    assert "DATA-OK" in step8
    status = step8.split("---STATUS", 1)[1].split("---VERSIONS", 1)[0]
    assert f"Release: {b04.TAG}" in status
    assert all(f"  {s} running healthy" in status for s in ("proxy", "web", "worker", "db", "scan"))
    versions = step8.split("---VERSIONS", 1)[1].split("---BACKUP", 1)[0]
    assert len(re.findall(r"BIDSUITE_IMAGE_\w+=\S+@sha256:[0-9a-f]{64}", versions)) == 4
    assert "bidsuite-app" in versions and "2099-12-31 SAMPLE" in versions
    backup = step8.split("---BACKUP", 1)[1]
    assert "backup-rc=0" in backup and "\n600 0\n" in backup
    assert "backup.json db.dump files.tar" in backup
    dump_a = (xfer / "a.txt").read_text(encoding="utf-8")
    assert dump_a == (xfer / "a-after-backup.txt").read_text(encoding="utf-8")
    assert 'Administrator action\t1\tAllowed\t{"sample": "AT-I4"}' in dump_a
    assert "SAMPLE-BID-1/SAMPLE.txt" in dump_a
    assert "sample-admin-a" in dump_a
    triggers = dump_a.split("== triggers", 1)[1].split("== files", 1)[0]
    assert "core_auditevent" in triggers and "core_changelog" in triggers

    b = _host(env, full, tmp_path, HOST_B, image)
    (tmp_path / "host-b.log").write_text(b, encoding="utf-8")
    before = (xfer / "b-before.txt").read_text(encoding="utf-8")
    assert before != dump_a and "sample-admin-a" not in before
    wrong = b.split("---WRONGKEY", 1)[1].split("---TAMPERED", 1)[0]
    assert "rc=1" in wrong and "could not decrypt" in wrong
    tampered = b.split("---TAMPERED", 1)[1].split("---RELEASE", 1)[0]
    assert "rc=1" in tampered and "nothing was changed" in tampered
    release = b.split("---RELEASE", 1)[1].split("---RESTORE", 1)[0]
    assert "rc=1" in release and "this host's is v9.9.9-sample" in release
    assert (xfer / "b-refused.txt").read_text(encoding="utf-8") == before
    # AT-I4: the restore on the second host reproduces records, audit logs and files.
    restored = b.split("---RESTORE", 1)[1]
    assert "restore-rc=0" in restored and "PW-OK" in restored
    assert (xfer / "b-after.txt").read_text(encoding="utf-8") == dump_a
    assert all(
        f"  {s} running healthy" in restored for s in ("proxy", "web", "worker", "db", "scan")
    )
    assert "/srv/bidsuite/files.before-restore-" in restored
    assert SAMPLE_PASSWORD_A not in a + b and b05a.SAMPLE_PASSWORD not in a + b
