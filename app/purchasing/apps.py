"""app.purchasing configuration. B45a: ready() connects the 9.2b change rules that follow a
change made anywhere in BidSuite (an RFI's status, a T2 document superseded or changed by an
addendum, a vendor set to Do not use or found excluded in SAM.gov; app/purchasing/ruleevents.py).
B53a: importing subplan registers the SP1 Subcontracting plan bid report; B53c: importing
variancereport registers management report A6; B70c: expiringreport registers A5; B77:
systemmap and systempack register PS1 and PS2 (purchasing-system criteria map, report pack)."""

from django.apps import AppConfig


class PurchasingConfig(AppConfig):
    name = "app.purchasing"
    label = "purchasing"

    def ready(self) -> None:
        from app.purchasing import (  # noqa: F401 (B53a SP1; B53c A6; B70c A5; B77 PS1, PS2)
            expiringreport,
            ruleevents,
            subplan,
            systemmap,
            systempack,
            variancereport,
        )

        ruleevents.connect()
