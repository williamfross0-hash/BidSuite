"""app.ai configuration. B28b: ready() connects the 7.8 offer made when an addendum is
recorded (a new ChangeEvent with trigger Addendum offers EST-13; no AI call). B66: the change
log keeps no Ask AI text (10.6 1, 6; the redaction is in app.core.audit.REDACTED since B29a).
B29a: ready() registers EST-01 and EST-05 and their record writers (esttasks.load); B29b
EST-02 to EST-04 (steponetasks.load)."""

from django.apps import AppConfig
from django.db.models.signals import post_save


class AiConfig(AppConfig):
    name = "app.ai"
    label = "ai"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from app.ai import esttasks, steponetasks, tasks

        esttasks.load()
        steponetasks.load()
        post_save.connect(
            tasks.offer_on_change, sender="estimating.ChangeEvent", dispatch_uid="ai_offer_est13"
        )
