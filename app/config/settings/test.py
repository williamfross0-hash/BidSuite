"""Test settings: in-memory SQLite, fast password hashing, no secrets needed."""

import sys
from pathlib import Path

from app.config.signin import SecurityProfile, SignInMode, SignInPolicy

from .base import *  # noqa: F403
from .base import INSTALLED_APPS

# B16: the SAMPLE app that refers to items (tests/b16app), in test settings only.
_TESTS = str(Path(__file__).resolve().parents[3] / "tests")
if _TESTS not in sys.path:
    sys.path.insert(0, _TESTS)
INSTALLED_APPS = [*INSTALLED_APPS, "b16app"]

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
# B87: each test registers its own fake AI gateway (app.ai.tasks.set_gateway_factory).
BIDSUITE_AI_PRODUCTION_GATEWAY = False
# B88: background tasks run at once, in the test process.
TASKS = {"default": {"BACKEND": "django.tasks.backends.immediate.ImmediateBackend"}}

# B140: tests compare dates with UTC "today"; tests/test_b140_labels.py turns this on.
BIDSUITE_BID_LOCAL_TIMES = False
