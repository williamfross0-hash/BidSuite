"""Development settings: local machine only, SQLite, debug on."""

from app.config.signin import SecurityProfile, SignInMode, SignInPolicy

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
