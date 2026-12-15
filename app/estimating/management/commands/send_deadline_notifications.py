"""send_deadline_notifications (block B62b, design 11.6): make the deadline notices that
are due now, in-app and by email when SMTP is set. Safe to rerun: nothing is sent twice.
B72b: also the 7.14 discussion-log due dates (discussions.run).
B74c: also the 7.13 contract-change notice deadlines (contractchange.run).
B81a: also the 7.8a quote validity notices (quotevalidity.run).

TODO(design): how the worker runs this on a schedule (deploy/) is not built.
"""

from typing import Any

from django.core.management.base import BaseCommand

from app.estimating import contractchange, deadlines, discussions, quotevalidity


class Command(BaseCommand):
    help = "Make the 11.6 deadline notifications that are due now (in-app and email)."

    def handle(self, *args: Any, **options: Any) -> None:
        made = deadlines.run() + discussions.run() + contractchange.run() + quotevalidity.run()
        self.stdout.write(f"{len(made)} deadline notification(s) made")
