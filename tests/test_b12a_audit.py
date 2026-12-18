"""B12a: audit log, change log, download log (design 6.1 change_log, 11.1 Audit, Evidence).

Done when: every write and download logged (test_every_write_and_download_logged).
All accounts and values are SAMPLE.
"""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from allauth.mfa.models import Authenticator
from django.apps import apps
from django.db import DatabaseError, connection, transaction
from django.http import HttpRequest, HttpResponse
from django.test import Client, RequestFactory, override_settings
from test_b11a_signin import PASSWORD, _account, _full_sign_in, _password_step, _policy

from app.core.access import grant_designation, revoke_designation
from app.core.audit import AuditMiddleware, audit_context, is_logged, record_download
from app.core.contracts import Designation, Role
from app.core.models import (
    AccountKind,
    AuditEvent,
    AuditKind,
    ChangeLog,
    DownloadLog,
    LogRowChanged,
    Outcome,
    User,
)
from app.core.signin import unlock_account
from app.core.sso import disable_account, sync_designations

pytestmark = pytest.mark.django_db
ROOT = Path(__file__).resolve().parents[1]


def _rows(user: User) -> dict[str, ChangeLog]:
    return {
        r.field: r
        for r in ChangeLog.objects.filter(record_type="core.User", record_id=str(user.pk))
    }


def _events(kind: AuditKind) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(kind=kind.value).order_by("event_id"))


# --- Done when --------------------------------------------------------------


def test_every_write_and_download_logged() -> None:
    """Every BidSuite model is logged; create, change and delete each leave change rows;
    downloads leave a download row, allowed or refused."""
    for model in apps.get_models():
        meta = model._meta
        bidsuite = apps.get_app_config(meta.app_label).name.startswith("app.")
        if bidsuite and meta.label not in {"core.ChangeLog", "core.AuditEvent", "core.DownloadLog"}:
            # B83b: 6.3 "A draft changes no record, gate, status or log" (user_draft).
            assert is_logged(model) == (meta.label != "core.UserDraft"), meta.label
    assert is_logged(Authenticator)
    assert not is_logged(ChangeLog)

    admin, _ = _account("b12-admin", role=Role.ADMINISTRATOR)
    person, _ = _account("b12-person", totp=False)
    created = _rows(person)
    assert created["username"].old is None and created["username"].new == "sample-b12-person"
    assert created["role"].new == Role.USER.value

    with audit_context(person=str(admin.pk), reason="SAMPLE rename"):
        person.first_name = "Sample"
        person.save()
    row = ChangeLog.objects.filter(record_id=str(person.pk), field="first_name", new="Sample").get()
    assert (row.old, row.new, row.person, row.reason) == (
        "",
        "Sample",
        str(admin.pk),
        "SAMPLE rename",
    )
    assert row.record_type == "core.User" and row.source == "system"

    grant = grant_designation(admin, person, Designation.BID_MANAGER)
    revoke_designation(admin, grant)
    grant_rows = ChangeLog.objects.filter(
        record_type="core.DesignationGrant", record_id=str(grant.pk)
    )
    assert {r.field for r in grant_rows} >= {
        "designation",
        "granted_by",
        "revoked_by",
        "revoked_at",
    }
    assert {r.person for r in grant_rows} == {str(admin.pk)}

    spare, _ = _account("b12-spare", totp=False)
    spare_pk = spare.pk
    spare.delete()
    gone = ChangeLog.objects.get(record_id=str(spare_pk), field="(deleted)")
    assert gone.old == "sample-b12-spare" and gone.new is None

    record_download(admin.pk, "SAMPLE/file-1.pdf", allowed=True, bid_id="SAMPLE-BID")
    record_download(person.pk, "SAMPLE/file-1.pdf", allowed=False, detail={"why": "SAMPLE"})
    assert [(d.person, d.outcome) for d in DownloadLog.objects.order_by("download_id")] == [
        (str(admin.pk), Outcome.ALLOWED),
        (str(person.pk), Outcome.REFUSED),
    ]


def test_unchanged_save_and_excluded_fields_write_nothing() -> None:
    user, _ = _account("b12-quiet", totp=False)
    before = ChangeLog.objects.count()
    user.save()
    user.last_login = user.date_joined
    user.failed_sign_ins = 2
    user.save(update_fields=["last_login", "failed_sign_ins"])
    assert ChangeLog.objects.count() == before


def test_secrets_are_redacted() -> None:
    user, secret = _account("b12-secret")
    assert secret is not None
    user.set_password("Sample-Other-Passw0rd-B12!")  # pragma: allowlist secret (SAMPLE)
    user.save()
    values = " ".join(f"{r.old} {r.new}" for r in ChangeLog.objects.all())
    assert user.password not in values and secret not in values
    auth = ChangeLog.objects.get(record_type="mfa.Authenticator", field="data")
    assert auth.new == "[redacted] set"
    assert _rows(user)["password"].new == "[redacted] changed"


# --- append-only (11.1 "not deletable by Administrators") --------------------


def test_logs_are_append_only_in_the_app_and_the_database() -> None:
    event = AuditEvent.objects.create(kind=AuditKind.SIGN_IN, person="1")
    download = record_download("1", "SAMPLE/file-2.pdf", allowed=True)
    for row in (event, download):
        with pytest.raises(LogRowChanged):
            row.save()
        with pytest.raises(LogRowChanged):
            row.delete()
    _account("b12-log", totp=False)
    for model in (ChangeLog, AuditEvent, DownloadLog):
        table = model._meta.db_table
        for sql in (f"UPDATE {table} SET person = 'x'", f"DELETE FROM {table}"):  # noqa: S608
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as c:
                c.execute(sql)
        with pytest.raises(DatabaseError), transaction.atomic():
            model.objects.all().delete()
        assert model.objects.exists()


# --- web requests: person, source, one transaction ----------------------------


def _middleware(view: Callable[[HttpRequest], HttpResponse], user: User) -> HttpResponse:
    request = RequestFactory().get("/administration/")
    request.user = user
    return AuditMiddleware(view)(request)


def test_request_writes_name_the_signed_in_person() -> None:
    admin, _ = _account("b12-web", role=Role.ADMINISTRATOR, totp=False)

    def view(request: HttpRequest) -> HttpResponse:
        admin.last_name = "Sample"
        admin.save()
        return HttpResponse("ok")

    _middleware(view, admin)
    row = ChangeLog.objects.get(record_id=str(admin.pk), field="last_name", new="Sample")
    assert (row.person, row.source) == (str(admin.pk), "web")


def test_write_is_rolled_back_when_its_log_row_fails() -> None:
    admin, _ = _account("b12-rollback", role=Role.ADMINISTRATOR, totp=False)

    def view(request: HttpRequest) -> HttpResponse:
        User.objects.create_user(username="sample-b12-lost", password=PASSWORD)
        return HttpResponse("ok")

    with (
        mock.patch.object(ChangeLog.objects, "create", side_effect=DatabaseError("SAMPLE")),
        pytest.raises(DatabaseError),
    ):
        _middleware(view, admin)
    assert not User.objects.filter(username="sample-b12-lost").exists()


def test_healthz_needs_no_database_transaction() -> None:
    with mock.patch("app.core.audit.transaction.atomic", side_effect=AssertionError):
        assert Client().get("/healthz").status_code == 200


# --- 11.1 Evidence events (taken over from B11a and B11b) ----------------------


def test_sign_in_failure_lockout_unlock_and_break_glass_events() -> None:
    admin, _ = _account("b12-unlocker", role=Role.ADMINISTRATOR, totp=False)
    user, secret = _account("b12-signer")
    assert _full_sign_in(Client(), user, secret)
    assert [e.person for e in _events(AuditKind.SIGN_IN)] == [str(user.pk)]
    for _ in range(3):  # SAMPLE lockout count in test settings
        _password_step(
            Client(), user, "Wrong-Sample-Passw0rd!"
        )  # pragma: allowlist secret (SAMPLE)
    failed = _events(AuditKind.SIGN_IN_FAILED)
    assert len(failed) == 3 and failed[0].outcome == Outcome.REFUSED
    assert failed[0].detail == {"method": "password", "username": user.username}
    assert [e.person for e in _events(AuditKind.LOCKOUT)] == [str(user.pk)]
    unlock_account(admin, user)
    action = _events(AuditKind.ADMIN_ACTION)[-1]
    assert action.person == str(admin.pk) and action.detail["action"] == "unlock account"
    assert _rows(user)["locked_at"].person == str(admin.pk)

    glass, glass_secret = _account("b12-glass", role=Role.ADMINISTRATOR, break_glass=True)
    with override_settings(BIDSUITE_SIGNIN=_policy(local_accounts_confirmed=True)):
        assert _full_sign_in(Client(), glass, glass_secret)
    assert [e.person for e in _events(AuditKind.BREAK_GLASS)] == [str(glass.pk)]


def test_designation_grant_and_revoke_are_administrator_actions() -> None:
    admin, _ = _account("b12-granter", role=Role.ADMINISTRATOR, totp=False)
    user, _ = _account("b12-grantee", totp=False)
    revoke_designation(admin, grant_designation(admin, user, Designation.ETHICS_REVIEWER))
    actions = [e.detail["action"] for e in _events(AuditKind.ADMIN_ACTION)]
    assert actions == ["grant designation", "revoke designation"]


def test_sso_account_changes_are_events_with_source_sso_groups() -> None:
    user, _ = _account("b12-sso", kind=AccountKind.SSO, totp=False)
    sync_designations(user, frozenset({Designation.QUALITY_REVIEWER}))
    disable_account(user, "in no BidSuite group")
    changes = [e.detail["change"] for e in _events(AuditKind.ACCOUNT_CHANGE)]
    assert changes == [
        "designation Quality Reviewer from SSO groups",
        "designation Quality Reviewer removed by SSO groups",
        "SSO account disabled (in no BidSuite group)",
    ]
    active = ChangeLog.objects.get(record_id=str(user.pk), field="is_active", old="True")
    assert (active.source, active.reason) == ("SSO groups", "in no BidSuite group")


# --- forwarding feed (B12b) ---------------------------------------------------


def test_json_line_written_after_commit(
    caplog: pytest.LogCaptureFixture, django_capture_on_commit_callbacks: Any
) -> None:
    with (
        caplog.at_level(logging.INFO, logger="bidsuite.audit"),
        django_capture_on_commit_callbacks(execute=True),
    ):
        record_download("7", "SAMPLE/file-3.pdf", allowed=False)
    lines = [json.loads(r.getMessage()) for r in caplog.records if r.name == "bidsuite.audit"]
    assert lines and lines[-1]["log"] == "download" and lines[-1]["outcome"] == "Refused"


# --- no write path around the signals (B12 plan Q4) ----------------------------

BYPASS = re.compile(r"\.(update|bulk_create|bulk_update|raw|delete)\(|\bcursor\(")


def test_app_code_has_no_bulk_or_raw_writes() -> None:
    """QuerySet.update(), bulk writes and raw SQL skip the change log. Only the failed
    sign-in counter (left out of the change log; failures are audit events) uses update().
    B19b: a single model instance's delete() is logged by the post_delete signal; such a
    line must say so ("instance delete: change-logged")."""
    found = []
    for path in sorted((ROOT / "app").rglob("*.py")):
        if "migrations" in path.parts:
            continue
        for number, line in enumerate(path.read_text().splitlines(), 1):
            allowed = "failed_sign_ins" in line or "instance delete: change-logged" in line
            allowed = allowed or "user_draft: not logged (6.3)" in line  # B83b
            # B87/B93: a worker queue row, a session, an authenticator (its reset is an
            # Account change audit event); none is a BidSuite record.
            allowed = allowed or "# not change-logged: " in line
            if BYPASS.search(line) and not allowed:
                found.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
    assert found == []


# --- PostgreSQL 18 ------------------------------------------------------------

PG_SCRIPT = """
import json
from django.db import DatabaseError, connection, transaction
from app.core.models import AuditKind, ChangeLog, User
from app.core.audit import record_download, record_event
SAMPLE_PW = "Sample-Pg-Passw0rd-B12!"  # pragma: allowlist secret (SAMPLE)
User.objects.create_user(username="sample-pg", password=SAMPLE_PW)
record_event(AuditKind.SIGN_IN, "SAMPLE", person="1")
record_download("1", "SAMPLE/file.pdf", allowed=True)
refused = {}
for table in ("core_changelog", "core_auditevent", "core_downloadlog"):
    for sql in ("UPDATE {t} SET person = 'x'", "DELETE FROM {t}", "TRUNCATE {t}"):
        try:
            with transaction.atomic(), connection.cursor() as c:
                c.execute(sql.format(t=table))
            refused[sql.format(t=table)] = False
        except DatabaseError:
            refused[sql.format(t=table)] = True
print(json.dumps({"changes": ChangeLog.objects.filter(record_type="core.User").count(),
                  "refused": refused}))
"""


def _docker(*args: str) -> str:
    out = subprocess.run(["docker", *args], capture_output=True, text=True, check=True)  # noqa: S603, S607
    return out.stdout.strip()


@pytest.mark.skipif(os.environ.get("BIDSUITE_SKIP_STACK") == "1", reason="BIDSUITE_SKIP_STACK=1")
@pytest.mark.skipif(shutil.which("docker") is None, reason="docker not installed")
def test_postgresql_migrations_and_append_only_triggers() -> None:
    name = f"bidsuite-b12-pg-{uuid.uuid4().hex[:8]}"
    _docker(
        "run", "-d", "--rm", "--name", name,
        "-e", "POSTGRES_PASSWORD=sample",  # pragma: allowlist secret (SAMPLE)
        "-e", "POSTGRES_USER=bidsuite", "-p", "127.0.0.1::5432", "postgres:18",
    )  # fmt: skip
    try:
        for _ in range(60):
            ready = subprocess.run(  # noqa: S603
                ["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "bidsuite"],  # noqa: S607
                capture_output=True,
            )
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            pytest.fail("PostgreSQL did not become ready")
        port = _docker("port", name, "5432/tcp").splitlines()[0].rsplit(":", 1)[1]
        env = {
            "PATH": os.environ.get("PATH", ""),
            "DJANGO_SETTINGS_MODULE": "app.config.settings.prod",
            "DJANGO_SECRET_KEY": "sample-b12-not-a-real-key",  # pragma: allowlist secret (SAMPLE)
            "DJANGO_ALLOWED_HOSTS": "localhost",
            "POSTGRES_PASSWORD": "sample",  # pragma: allowlist secret (SAMPLE)
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": port,
            "BIDSUITE_SECURITY_PROFILE": "Standard",
            "BIDSUITE_SIGNIN_MODE": "local",
            "BIDSUITE_LOCKOUT_FAILURES": "5",
            "BIDSUITE_SESSION_IDLE_MINUTES": "15",
            "BIDSUITE_SESSION_END_MINUTES": "480",
        }

        def manage(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(  # noqa: S603
                [sys.executable, "manage.py", *args],
                capture_output=True,
                text=True,
                cwd=ROOT,
                env=env,
            )

        migrated = manage("migrate", "--noinput")
        assert migrated.returncode == 0, migrated.stderr
        out = manage("shell", "-c", PG_SCRIPT)
        assert out.returncode == 0, out.stderr
        result = json.loads(out.stdout.strip().splitlines()[-1])
        assert result["changes"] > 0
        assert len(result["refused"]) == 9 and all(result["refused"].values()), result
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)  # noqa: S603, S607
