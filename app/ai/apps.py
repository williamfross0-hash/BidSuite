"""app.ai configuration. B28b: ready() connects the 7.8 offer made when an addendum is
recorded (a new ChangeEvent with trigger Addendum offers EST-13; no AI call). B66: the change
log keeps no Ask AI text (10.6 1, 6: deleted conversations leave only hashes)."""

from django.apps import AppConfig
from django.db.models.signals import post_save


class AiConfig(AppConfig):
    name = "app.ai"
    label = "ai"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from app.ai import tasks
        from app.core import audit

        # TODO(design): registered at start-up from app.ai, not written in app.core.audit.
        audit.REDACTED["ai.AiMessage"] = frozenset({"text"})

        post_save.connect(
            tasks.offer_on_change, sender="estimating.ChangeEvent", dispatch_uid="ai_offer_est13"
        )
