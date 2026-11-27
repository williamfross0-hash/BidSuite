"""Settings shared by every environment.

Secrets are never written here. read_secret() takes them from a file named by
<NAME>_FILE (preferred) or from the <NAME> environment variable.
"""

import os
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[3]


def read_secret(name: str) -> str | None:
    """Return a secret from the file in <name>_FILE, else from <name>, else None."""
    path = os.environ.get(f"{name}_FILE")
    if path:
        value = Path(path).read_text(encoding="utf-8").strip()
        return value or None
    value = os.environ.get(name, "").strip()
    return value or None


INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # BidSuite modules (design 12.2); each is empty until its first block.
    "app.rules",
    "app.core",
    "app.estimating",
    "app.forms",
    "app.servicequote",
    "app.takeoff",
    "app.purchasing",
    "app.ai",
    "app.exports",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# BidSuite account with the 4A role (B10).
AUTH_USER_MODEL = "core.User"

ROOT_URLCONF = "app.config.urls"
WSGI_APPLICATION = "app.config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
