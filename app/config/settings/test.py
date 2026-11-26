"""Test settings: in-memory SQLite, fast password hashing, no secrets needed."""

from .base import *  # noqa: F403

DEBUG = False
ALLOWED_HOSTS = ["testserver"]
SECRET_KEY = "test-only-insecure-key"  # noqa: S105  (test settings only)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
