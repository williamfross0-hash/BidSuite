"""send_supplier_reminders (block B79b2, design 7.9c): send the scheduled supplier reminders
whose time came and cancel those whose invitation is marked Quoted or Declined (or whose
text is now refused), through suppliermail.send_due. Safe to rerun: a reminder that went or
was cancelled is never picked again. Without an email server, due reminders wait.

TODO(design): how the worker runs this on a schedule (deploy/) is not built (as B62b's
send_deadline_notifications); 7.9c names no interval.
"""

from typing import Any

from django.core.management.base import BaseCommand

from app.estimating import suppliermail
from app.estimating.models import BidMessage


class Command(BaseCommand):
    help = "Send the scheduled supplier reminders that are due (7.9c)."

    def handle(self, *args: Any, **options: Any) -> None:
        done = suppliermail.send_due()
        sent = sum(1 for m in done if m.sent_at is not None)
        cancelled = sum(1 for m in done if m.cancelled_at is not None)
        failed = len(done) - sent - cancelled
        waiting = BidMessage.objects.filter(
            scheduled_at__isnull=False, sent_at__isnull=True, cancelled_at__isnull=True,
            server_response="",
        ).count()  # fmt: skip
        self.stdout.write(
            f"{sent} reminder(s) sent, {cancelled} cancelled, {failed} refused by the mail "
            f"server, {waiting} waiting"
        )
