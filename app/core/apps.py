"""app.core configuration. B12: ready() connects the change-log signal handlers."""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "app.core"
    label = "core"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from app.core import audit  # noqa: F401  (connects the model signals)
