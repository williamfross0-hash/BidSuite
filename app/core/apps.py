"""app.core configuration. B12: ready() connects the change-log signal handlers."""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "app.core"
    label = "core"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from app.core import audit, pdflock  # noqa: F401  (audit connects the model signals)

        pdflock.install()  # B144: pages run in several threads
