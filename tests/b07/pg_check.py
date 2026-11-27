"""Runs the B07 database cases on PostgreSQL and prints the results as JSON.

Usage (from the repository root): python tests/b07/pg_check.py <host> <port>
Connects as user postgres with the SAMPLE password "sample" (a throwaway test container).
"""

import json
import sys
from pathlib import Path

import django
from django.conf import settings

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

settings.configure(
    INSTALLED_APPS=["app.rules"],
    USE_TZ=True,
    TIME_ZONE="UTC",
    DATABASES={
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "postgres",
            "USER": "postgres",
            "PASSWORD": "sample",  # pragma: allowlist secret (SAMPLE throwaway test container)
            "HOST": sys.argv[1],
            "PORT": sys.argv[2],
        }
    },
)
django.setup()

from django.db import connection  # noqa: E402

from b07.tracked_cases import define_model, run_cases  # noqa: E402

model = define_model()
with connection.schema_editor() as editor:
    editor.create_model(model)
results = run_cases(connection, model)
with connection.cursor() as cur:
    cur.execute(
        "SELECT column_name, data_type, numeric_precision, numeric_scale, character_maximum_length"
        " FROM information_schema.columns WHERE table_name = %s",
        [model._meta.db_table],
    )
    results["columns"] = {row[0]: list(row[1:]) for row in cur.fetchall()}
    cur.execute(
        "SELECT conname FROM pg_constraint WHERE contype = 'c' AND conrelid = %s::regclass",
        [model._meta.db_table],
    )
    results["checks"] = sorted(row[0] for row in cur.fetchall())
print(json.dumps(results))
