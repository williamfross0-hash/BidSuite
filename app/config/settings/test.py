"""Test settings: in-memory SQLite, fast password hashing, no secrets needed."""

from app.config.signin import SecurityProfile, SignInMode, SignInPolicy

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

# SAMPLE sign-in values (not an install's values).
BIDSUITE_SIGNIN = SignInPolicy(
    profile=SecurityProfile.STANDARD,
    mode=SignInMode.LOCAL,
    password_min_length=16,
    lockout_failures=3,
    idle_minutes=15,
    session_end_minutes=480,
    local_accounts_confirmed=False,
)
SESSION_COOKIE_AGE = BIDSUITE_SIGNIN.session_end_minutes * 60
