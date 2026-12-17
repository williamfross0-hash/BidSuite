"""send_deadline_notifications (block B62b, design 11.6): make the deadline notices that
are due now, in-app and by email when SMTP is set. Safe to rerun: nothing is sent twice.
B72b: also the 7.14 discussion-log due dates (discussions.run).
B74c: also the 7.13 contract-change notice deadlines (contractchange.run).
B81a: also the 7.8a quote validity notices (quotevalidity.run).
B105: also the step 10 closeout deadlines' 24-hour and 1-hour notices (closeout.run).
B83d1: also "Waiting on you" notifications (home.notify_waiting, at once) and the daily
digests of ordinary notifications (app.core.notify.run, 11.2a).

B88: the worker runs this every BIDSUITE_SCHEDULE_MINUTES (run_worker, app.core.jobs).
"""

from typing import Any

from django.core.management.base import BaseCommand

from app.core import notify
from app.estimating import closeout, contractchange, deadlines, discussions, home, quotevalidity


class Command(BaseCommand):
    help = "Make the 11.6 deadline notifications that are due now (in-app and email)."

    def handle(self, *args: Any, **options: Any) -> None:
        made = (
            deadlines.run()
            + closeout.run()
            + discussions.run()
            + contractchange.run()
            + quotevalidity.run()
        )
        self.stdout.write(f"{len(made)} deadline notification(s) made")
        waiting = home.notify_waiting()
        self.stdout.write(f"{len(waiting)} waiting-on-you notification(s) made")
        delivered = notify.run()
        self.stdout.write(f"{len(delivered)} notification(s) delivered by mode or digest")
