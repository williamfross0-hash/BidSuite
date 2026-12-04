"""send_deadline_notifications (block B62b, design 11.6): make the deadline notices that
are due now, in-app and by email when SMTP is set. Safe to rerun: nothing is sent twice.

TODO(design): how the worker runs this on a schedule (deploy/) is not built.
"""

from typing import Any

from django.core.management.base import BaseCommand

from app.estimating import deadlines


class Command(BaseCommand):
    help = "Make the 11.6 deadline notifications that are due now (in-app and email)."

    def handle(self, *args: Any, **options: Any) -> None:
        made = deadlines.run()
        self.stdout.write(f"{len(made)} deadline notification(s) made")
