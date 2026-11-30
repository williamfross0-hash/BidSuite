"""App configuration for app.estimating (B18b: connects the bid revision counter)."""

from django.apps import AppConfig


class EstimatingConfig(AppConfig):
    name = "app.estimating"
    label = "estimating"

    def ready(self) -> None:
        from app.estimating import revision

        revision.connect()
