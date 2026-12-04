"""send_scheduled_reports (block B62d, design 7.9b "Scheduling and email"): send every
active report schedule whose time has come. Safe to rerun: a schedule sends once per time.

TODO(design): how the worker runs this on a schedule (deploy/) is not built.
"""

from typing import Any

from django.core.management.base import BaseCommand

from app.estimating import reportschedules


class Command(BaseCommand):
    help = "Send the 7.9b scheduled reports that are due now (by email)."

    def handle(self, *args: Any, **options: Any) -> None:
        made = reportschedules.run()
        self.stdout.write(f"{len(made)} scheduled report copy(ies) made")
