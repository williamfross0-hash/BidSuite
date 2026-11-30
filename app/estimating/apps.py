"""App configuration for app.estimating (B18b: connects the bid revision counter; B19b:
registers the T8 and T1 grids; B20a: registers the T5 direct-cost total)."""

from django.apps import AppConfig


class EstimatingConfig(AppConfig):
    name = "app.estimating"
    label = "estimating"

    def ready(self) -> None:
        from app.estimating import estimate, registers, revision

        revision.connect()
        registers.load()  # T8 and T1 grids (B19b)
        estimate.load()  # T5 direct-cost total (B20a)
