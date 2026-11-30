"""App configuration for app.estimating (B18b: connects the bid revision counter; B19b:
registers the T8 and T1 grids)."""

from django.apps import AppConfig


class EstimatingConfig(AppConfig):
    name = "app.estimating"
    label = "estimating"

    def ready(self) -> None:
        from app.estimating import registers, revision

        revision.connect()
        registers.load()  # T8 and T1 grids (B19b)
