"""Production settings. Every secret comes from a file or the environment.

The server refuses to start when the secret key, the allowed hosts or the
database password is missing.
"""

import os

from django.core.exceptions import ImproperlyConfigured

from app.config.logforward import audit_logging, load_forward
from app.config.signin import load_policy, load_sso, provider_settings

from .base import *  # noqa: F403
from .base import read_secret


def _required(name: str) -> str:
    value = read_secret(name)
    if value is None:
        raise ImproperlyConfigured(f"{name} (or {name}_FILE) must be set in production")
    return value


DEBUG = False
SECRET_KEY = _required("DJANGO_SECRET_KEY")
ALLOWED_HOSTS = [h.strip() for h in _required("DJANGO_ALLOWED_HOSTS").split(",") if h.strip()]

# PostgreSQL 18 (design 4.1). The database driver is added with the db container (B02).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "bidsuite"),
        "USER": os.environ.get("POSTGRES_USER", "bidsuite"),
        "PASSWORD": _required("POSTGRES_PASSWORD"),
        "HOST": os.environ.get("POSTGRES_HOST", "db"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}

# Caddy terminates TLS in front of Gunicorn (design 4.4).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
# Sign-in values from the install (4B, 11.1); refuses to start if any is missing (B11a).
BIDSUITE_SIGNIN = load_policy(os.environ)
SESSION_COOKIE_AGE = BIDSUITE_SIGNIN.session_end_minutes * 60
# SSO values from the install when the mode is sso or both (B11b); refuses to start otherwise.
BIDSUITE_SSO = load_sso(os.environ, BIDSUITE_SIGNIN.mode)
SOCIALACCOUNT_PROVIDERS = provider_settings(BIDSUITE_SSO)
# Audit JSON lines to stdout, plus syslog when BIDSUITE_LOG_FORWARD is set (B12b, 11.1).
BIDSUITE_LOG_FORWARD_TARGET = load_forward(os.environ)
LOGGING = audit_logging(BIDSUITE_LOG_FORWARD_TARGET)
# TODO(design): HSTS (11.1 "Transport and browser") is not set here; the proxy block decides.
# B88: AI calls run in the worker container (app.ai.relay); keys are decrypted there only.
BIDSUITE_AI_IN_WORKER = True
