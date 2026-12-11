"""app.purchasing configuration. B45a: ready() connects the 9.2b change rules that follow a
change made anywhere in BidSuite (an RFI's status, a T2 document superseded or changed by an
addendum, a vendor set to Do not use or found excluded in SAM.gov; app/purchasing/ruleevents.py)."""

from django.apps import AppConfig


class PurchasingConfig(AppConfig):
    name = "app.purchasing"
    label = "purchasing"

    def ready(self) -> None:
        from app.purchasing import ruleevents

        ruleevents.connect()
