"""Development settings: local machine only, SQLite, debug on."""

from .base import *  # noqa: F403
from .base import REPO_DIR, read_secret

DEBUG = True
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
# A development-only key; production refuses to start without its own (prod.py).
SECRET_KEY = read_secret("DJANGO_SECRET_KEY") or "dev-only-insecure-key-never-used-in-production"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": REPO_DIR / "var" / "dev.sqlite3",
    }
}
