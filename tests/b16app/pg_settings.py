"""B16 PostgreSQL check: the prod settings (SAMPLE values from the environment) plus the
SAMPLE referencing app. Used only by tests/test_b16_items.py."""

from app.config.settings.prod import *  # noqa: F403
from app.config.settings.prod import INSTALLED_APPS

INSTALLED_APPS = [*INSTALLED_APPS, "b16app"]
