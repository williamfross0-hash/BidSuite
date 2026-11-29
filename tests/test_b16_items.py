"""B16: Item ID service, item table, ForeignObject references, immutability and
no-delete triggers (design 6.2). AT-X1 and AT-X3 run on SQLite and on PostgreSQL 18.
SAMPLE data only."""

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from b16app import checks

from app.core.items import create_item, item_reference, next_item_id, supersede
from app.core.models import ChangeLog, Item, ItemOrigin, ItemStatus, User

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.django_db

PG_SKIP = os.environ.get("BIDSUITE_SKIP_STACK") == "1" or shutil.which("docker") is None


def _person() -> User:
    return User.objects.create_user(username="sample-b16")


def _docker(*args: str) -> str:
    out = subprocess.run(["docker", *args], capture_output=True, text=True, check=True)  # noqa: S603, S607
    return out.stdout.strip()


@pytest.fixture(scope="module")
def postgresql_results() -> dict[str, dict[str, bool]]:
    """Migrate a throwaway postgres:18 (prod settings, SAMPLE values) and run the checks."""
    if PG_SKIP:
        pytest.skip("needs Docker (BIDSUITE_SKIP_STACK=1 or docker not installed)")
    name = f"bidsuite-b16-pg-{uuid.uuid4().hex[:8]}"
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
            "PYTHONPATH": str(ROOT / "tests"),
            "DJANGO_SETTINGS_MODULE": "b16app.pg_settings",
            "DJANGO_SECRET_KEY": "sample-b16-not-a-real-key",  # pragma: allowlist secret (SAMPLE)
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
                [sys.executable, "manage.py", *args], capture_output=True, text=True,
                cwd=ROOT, env=env,
            )  # fmt: skip

        migrated = manage("migrate", "--noinput")
        assert migrated.returncode == 0, migrated.stderr
        out = manage("shell", "-c", "from b16app.checks import run; run()")
        assert out.returncode == 0, out.stderr
        # The change-log JSON lines (B12b) also print to stdout: take the result line.
        line = [x for x in out.stdout.splitlines() if x.startswith('{"vendor"')][-1]
        result: dict[str, dict[str, bool]] = json.loads(line)
        assert result["vendor"] == "postgresql"  # type: ignore[comparison-overlap]
        return result
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)  # noqa: S603, S607


def _all_pass(results: dict[str, bool]) -> None:
    failed = [name for name, ok in results.items() if not ok]
    assert failed == [], failed


# --- AT-X1 and AT-X3 (11.3) ------------------------------------------------------


def test_at_x1_item_id_permanence() -> None:
    sqlite = checks.at_x1(_person())
    assert len(sqlite) == 10
    _all_pass(sqlite)


@pytest.mark.skipif(PG_SKIP, reason="needs Docker")
def test_at_x1_item_id_permanence_postgresql(
    postgresql_results: dict[str, dict[str, bool]],
) -> None:
    assert len(postgresql_results["x1"]) == 10
    _all_pass(postgresql_results["x1"])


def test_at_x3_item_id_per_bid() -> None:
    sqlite = checks.at_x3(_person())
    assert len(sqlite) == 14
    _all_pass(sqlite)


@pytest.mark.skipif(PG_SKIP, reason="needs Docker")
def test_at_x3_item_id_per_bid_postgresql(
    postgresql_results: dict[str, dict[str, bool]],
) -> None:
    assert len(postgresql_results["x3"]) == 14
    _all_pass(postgresql_results["x3"])


# --- Item ID service ---------------------------------------------------------------


def test_next_item_id_format_and_numbering() -> None:
    person, bid = _person(), uuid.uuid4()
    checks.sample_bid(person, bid)
    assert next_item_id(bid, "03") == "03-0001"
    for item_id in ("03-0001", "03-0007", "03-0007-EST", "030-0050", "SVC-0002"):
        create_item(bid_id=bid, item_id=item_id, origin=ItemOrigin.TAKEOFF,
                    description="SAMPLE", current_rev="SAMPLE-0", created_by=person)  # fmt: skip
    supersede(Item.objects.get(bid_id=bid, item_id="03-0007"))
    assert next_item_id(bid, "03") == "03-0008"  # superseded numbers stay used
    assert next_item_id(bid, "SVC") == "SVC-0003"
    for bad in ("", "03-", "0 3", "03%"):
        with pytest.raises(ValueError, match="letters and digits"):
            next_item_id(bid, bad)
    create_item(bid_id=bid, item_id="09-9999", origin=ItemOrigin.TAKEOFF,
                description="SAMPLE", current_rev="SAMPLE-0", created_by=person)  # fmt: skip
    with pytest.raises(ValueError, match="Unknown"):
        next_item_id(bid, "09")


def test_create_item_rules_and_change_log() -> None:
    person, bid = _person(), uuid.uuid4()
    checks.sample_bid(person, bid)
    with pytest.raises(ValueError, match="required"):
        create_item(bid_id=bid, item_id="  ", origin=ItemOrigin.EST, description="SAMPLE",
                    current_rev="SAMPLE-0", created_by=person)  # fmt: skip
    item = create_item(bid_id=bid, item_id="23-0001", origin=ItemOrigin.PUR,
                       description="SAMPLE", current_rev="SAMPLE-0", created_by=person)  # fmt: skip
    assert item.status == ItemStatus.ACTIVE
    assert supersede(supersede(item)).status == ItemStatus.SUPERSEDED
    rows = ChangeLog.objects.filter(record_type="core.Item")
    assert {r.bid_id for r in rows} == {str(bid)}
    assert rows.filter(field="status", new="Superseded").count() == 1


def test_item_reference_refuses_unsafe_names() -> None:
    for bad in (("estimate line", "fk"), ("t", "fk;DROP"), ("t", "fk", ("bid_id", "x y"))):
        with pytest.raises(ValueError, match="plain SQL name"):
            item_reference(*bad)
