"""Answer the host's backup timer (design 4.4; block B89; app.core.backupschedule).

manage.py backup_due --newest EPOCH|none   prints "due" or "not due", the reason, and
                                           "location=<second location>" (may be blank)
manage.py backup_due --record TEXT         keeps the result of a scheduled run
"""

from argparse import ArgumentParser
from datetime import UTC, datetime
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from app.core import backupschedule


class Command(BaseCommand):
    help = "Say whether a scheduled backup is due, or record a scheduled backup's result."

    def add_arguments(self, parser: ArgumentParser) -> None:
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--newest", help="the newest backup's time in Unix seconds, or none")
        group.add_argument("--record", help="the result of a scheduled backup run")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["record"] is not None:
            backupschedule.record(options["record"])
            self.stdout.write("recorded")
            return
        raw = options["newest"].strip()
        newest = None
        if raw != "none":
            try:
                newest = datetime.fromtimestamp(float(raw), tz=UTC)
            except ValueError, OverflowError:
                raise CommandError("--newest takes Unix seconds or none") from None
        decision = backupschedule.decide(timezone.now(), newest)
        self.stdout.write("due" if decision.due else "not due")
        self.stdout.write(decision.why)
        self.stdout.write(f"location={decision.location}")
