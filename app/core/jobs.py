"""The worker's scheduled jobs (B88; design 4.4 "worker", 7.9b, 7.9c, 11.6, 11.2a).

run_due() runs each job once; the worker (run_worker) calls it every
settings.BIDSUITE_SCHEDULE_MINUTES. Every job is safe to rerun: nothing is sent twice.
One failing job never stops the others; its error class goes to the worker's log.

TODO(design): 4.4 "scheduled backups" run on the host (bidsuite backup), not here: a backup
stops the web and worker containers (B06a).
"""

from __future__ import annotations

import io
import logging
from collections.abc import Callable
from dataclasses import dataclass

from django.conf import settings
from django.core.management import call_command
from django.db import close_old_connections

log = logging.getLogger("bidsuite.worker")


def _command(name: str, *args: str) -> Callable[[], str]:
    def run() -> str:
        out = io.StringIO()
        call_command(name, *args, stdout=out)
        return out.getvalue().strip()

    return run


def _cleanup() -> str:
    backend = str(getattr(settings, "TASKS", {}).get("default", {}).get("BACKEND", ""))
    if not backend.endswith("DatabaseBackend"):
        return "skipped: tasks are not kept in the database"
    return _command("prune_db_task_results", "--min-age-days", "1")()


@dataclass(frozen=True)
class Job:
    name: str
    run: Callable[[], str]


JOBS: tuple[Job, ...] = (
    # Deadline, discussion, contract-change and quote-validity notices, "Waiting on you"
    # and the daily notification digests (B62b, B72b, B74c, B81a, B83d1).
    Job("Deadline notices and digests", _command("send_deadline_notifications")),
    Job("Supplier reminders", _command("send_supplier_reminders")),  # 7.9c (B79b2)
    Job("Scheduled reports", _command("send_scheduled_reports")),  # 7.9b (B62d)
    # Finished background-task rows older than a day (AI call rows are deleted at once).
    Job("Task cleanup", _cleanup),
)


@dataclass(frozen=True)
class Outcome:
    name: str
    ok: bool
    text: str


def run_due(jobs: tuple[Job, ...] = JOBS) -> list[Outcome]:
    done: list[Outcome] = []
    for job in jobs:
        close_old_connections()
        try:
            text = job.run()
        except Exception as failure:  # noqa: BLE001 (one job never stops the others)
            log.error("worker job %s failed: %s", job.name, type(failure).__name__)
            done.append(Outcome(job.name, False, type(failure).__name__))
        else:
            log.info("worker job %s: %s", job.name, text)
            done.append(Outcome(job.name, True, text))
    close_old_connections()
    return done
