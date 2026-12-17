"""run_worker (B88, design 4.1, 4.4): the worker container's command.

Runs django-tasks-db's db_worker (AI calls handed over by the web, app.ai.relay) and, in a
second thread, the scheduled jobs (app.core.jobs.run_due) every
settings.BIDSUITE_SCHEDULE_MINUTES. Sets BIDSUITE_PROCESS=worker for this process, so AI keys
can be read here (app.ai.keys).
"""

from __future__ import annotations

import os
import threading
from typing import Any

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandParser
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor

from app.ai.relay import WORKER_ENV
from app.core import jobs

WAIT_SECONDS = 5


def migrations_pending() -> bool:
    """True while the database is unreachable or has migrations not yet applied.

    The installer and the update command run migrate after the stack starts (design 4.2,
    4.6); until then the worker waits instead of failing on missing tables.
    """
    try:
        executor = MigrationExecutor(connection)
        return bool(executor.migration_plan(executor.loader.graph.leaf_nodes()))
    except DatabaseError:
        return True
    finally:
        connection.close()


def wait_for_migrations(stop: threading.Event, seconds: float = WAIT_SECONDS) -> None:
    while not stop.is_set() and migrations_pending():
        stop.wait(seconds)


def _schedule(stop: threading.Event, minutes: float) -> None:
    while not stop.is_set():
        try:
            jobs.run_due()
        except DatabaseError:
            connection.close()  # a lost connection; the next run tries again
        stop.wait(minutes * 60)


class Command(BaseCommand):
    help = "Run the background worker: AI calls and the scheduled jobs (design 4.4)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--once", action="store_true", help="Run the jobs once and stop.")

    def handle(self, *args: Any, **options: Any) -> None:
        os.environ[WORKER_ENV] = "worker"
        if options["once"]:
            for outcome in jobs.run_due():
                self.stdout.write(f"{outcome.name}: {'ok' if outcome.ok else 'failed'}")
            return
        stop = threading.Event()
        if migrations_pending():
            self.stdout.write("Waiting for database migrations before starting the worker.")
            wait_for_migrations(stop)
        minutes = float(getattr(settings, "BIDSUITE_SCHEDULE_MINUTES", 5))
        thread = threading.Thread(
            target=_schedule, args=(stop, minutes), name="schedule", daemon=True
        )
        thread.start()
        try:
            call_command("db_worker", "--interval", "1")
        finally:
            stop.set()
