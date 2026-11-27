"""B07: tracked database fields and their CHECK constraint (design 5.1). SAMPLE data only.

The cases run on the test database (SQLite) here, and on PostgreSQL 18 in a throwaway
container in test_postgresql_check (BIDSUITE_SKIP_STACK=1 skips it).
"""

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from b07.tracked_cases import check_results, define_model, run_cases
from django.db import connection, models
from django.db.migrations.state import ModelState
from django.test.utils import isolate_apps

from app.rules.fields import TrackedField
from app.rules.tracked import Marker, Tracked, TrackedDate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def sample_model(transactional_db: None) -> Iterator[type[models.Model]]:
    with isolate_apps("app.rules"):
        model = define_model()
        with connection.schema_editor() as editor:
            editor.create_model(model)
        yield model
        with connection.schema_editor() as editor:
            editor.delete_model(model)


def test_cases_on_test_database(sample_model: type[models.Model]) -> None:
    check_results(run_cases(connection, sample_model))


@isolate_apps("app.rules")
def test_columns_constraint_and_migration_state() -> None:
    model = define_model()
    cols = {f.name: f.column for f in model._meta.concrete_fields}
    assert cols["amount_value"] == "amount"
    assert {"amount_m", "amount_source", "amount_asof", "amount_reason"} <= set(cols.values())
    value = model._meta.get_field("amount_value")
    assert isinstance(value, models.DecimalField)
    assert (value.max_digits, value.decimal_places) == (18, 4)
    assert isinstance(model._meta.get_field("due_value"), models.DateField)
    assert isinstance(model._meta.get_field("opened_at_value"), models.DateTimeField)
    assert TrackedField().column_names("amount") == (
        "amount",
        "amount_m",
        "amount_source",
        "amount_asof",
        "amount_reason",
    )
    # makemigrations sees the CHECK constraints, so later blocks' migrations carry them.
    names = {c.name for c in ModelState.from_model(model).options["constraints"]}
    assert names == {
        "rules_b07sample_amount_tracked",
        "rules_b07sample_due_tracked",
        "rules_b07sample_opened_at_tracked",
    }


@isolate_apps("app.rules")
def test_accessor_refuses_bare_values_and_wrong_date_kind() -> None:
    obj: Any = define_model()()
    with pytest.raises(TypeError, match="takes a Tracked"):
        obj.amount = Decimal("5")
    with pytest.raises(TypeError, match="takes a TrackedDate"):
        obj.due = date(2026, 1, 5)
    with pytest.raises(TypeError, match="stores a date and time"):
        obj.opened_at = TrackedDate(date(2026, 1, 5), Marker.NONE)
    # A row nobody has set reads as an error, never as zero.
    with pytest.raises(ValueError, match="needs a value"):
        _ = obj.amount
    obj.amount = Tracked.unknown("SAMPLE")
    assert obj.amount_value is None and obj.amount_m == "Unknown"


@isolate_apps("app.rules")
def test_abstract_models_refused() -> None:
    with pytest.raises(TypeError, match="abstract"):

        class Base(models.Model):
            amount = TrackedField()

            class Meta:
                app_label = "rules"
                abstract = True


# ---- PostgreSQL 18 ----
def _docker(*args: str, check: bool = True) -> str:
    out = subprocess.run(["docker", *args], capture_output=True, text=True, check=check)  # noqa: S603, S607
    return out.stdout.strip()


@pytest.mark.skipif(os.environ.get("BIDSUITE_SKIP_STACK") == "1", reason="BIDSUITE_SKIP_STACK=1")
@pytest.mark.skipif(shutil.which("docker") is None, reason="docker not installed")
def test_postgresql_check() -> None:
    name = f"bidsuite-b07-pg-{uuid.uuid4().hex[:8]}"
    _docker(
        "run",
        "-d",
        "--rm",
        "--name",
        name,
        "-e",
        "POSTGRES_PASSWORD=sample",  # pragma: allowlist secret (SAMPLE)
        "-p",
        "127.0.0.1::5432",
        "postgres:18",
    )
    try:
        for _ in range(60):
            ready = subprocess.run(  # noqa: S603
                ["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],  # noqa: S607
                capture_output=True,
            )
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            pytest.fail("PostgreSQL did not become ready")
        port = _docker("port", name, "5432/tcp").splitlines()[0].rsplit(":", 1)[1]
        out = subprocess.run(  # noqa: S603
            [sys.executable, str(ROOT / "tests/b07/pg_check.py"), "127.0.0.1", port],
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        assert out.returncode == 0, out.stderr
        r = json.loads(out.stdout)
        check_results(r)
        cols = r["columns"]
        assert cols["amount"][:3] == ["numeric", 18, 4]
        assert cols["amount_m"][0] == "character varying" and cols["amount_m"][3] == 14
        assert cols["amount_source"][0] == cols["amount_reason"][0] == "text"
        assert cols["amount_asof"][0] == "date"
        assert cols["due"][0] == "date"
        assert cols["opened_at"][0] == "timestamp with time zone"
        assert r["checks"] == [
            "rules_b07sample_amount_tracked",
            "rules_b07sample_due_tracked",
            "rules_b07sample_opened_at_tracked",
        ]
    finally:
        _docker("rm", "-f", name, check=False)


def test_migration_state_model_keeps_the_check(transactional_db: None) -> None:
    """The model a migration builds (from ModelState) still refuses an invalid row."""
    from django.db import IntegrityError, transaction
    from django.db.migrations.state import ProjectState

    with isolate_apps("app.rules"):
        state = ModelState.from_model(define_model())
    project = ProjectState()
    project.add_model(state)
    rendered = project.apps.get_model("rules", "b07sample")
    with connection.schema_editor() as editor:
        editor.create_model(rendered)
    try:
        table = connection.ops.quote_name(rendered._meta.db_table)
        sql = (
            f"INSERT INTO {table} (amount, amount_m, due, due_m, opened_at, opened_at_m)"  # noqa: S608
            " VALUES (%s, %s, %s, %s, %s, %s)"
        )
        good = ["5", "", "2026-01-05", "", "2026-01-05 09:00:00+00:00", ""]
        with connection.cursor() as cur:
            cur.execute(sql, good)
            with pytest.raises(IntegrityError), transaction.atomic():
                cur.execute(sql, [None, "", *good[2:]])  # Unknown value without the marker
    finally:
        with connection.schema_editor() as editor:
            editor.delete_model(rendered)
