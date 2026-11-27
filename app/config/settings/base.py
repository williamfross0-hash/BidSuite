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
    # Sign-in (B11a; design 4.1 "django-allauth with its mfa and socialaccount parts").
    # After app.core so BidSuite's templates override allauth's.
    "allauth",
    "allauth.account",
    "allauth.mfa",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "app.core.signin.SignInPolicyMiddleware",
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

# Sign-in (B11a; design 4A sign-in security, 11.1). Each settings file sets
# BIDSUITE_SIGNIN (app.config.signin.SignInPolicy); prod reads it from the install values.
AUTHENTICATION_BACKENDS = ["app.core.signin.LocalAccountBackend"]
AUTH_PASSWORD_VALIDATORS = [{"NAME": "app.core.signin.PasswordRuleValidator"}]
LOGIN_URL = "account_login"
# TODO(design): no home page exists yet; after sign-in people land on the MFA page.
LOGIN_REDIRECT_URL = "mfa_index"
ACCOUNT_ADAPTER = "app.core.signin.AccountAdapter"
ACCOUNT_LOGIN_METHODS = {"username"}
ACCOUNT_SIGNUP_FIELDS = ["username*", "password1*"]
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_SESSION_REMEMBER = False  # no "remember me": sessions end by the 11.1 times
ACCOUNT_LOGOUT_REDIRECT_URL = "account_login"
# Lockout is counted on the account in the database (accepted proposal, B11 question 8),
# so allauth's cache-based throttles are off.
ACCOUNT_RATE_LIMITS = False
MFA_SUPPORTED_TYPES = ["totp"]  # authenticator app only (4A, 11.1)
MFA_TOTP_ISSUER = "BidSuite"
SESSION_COOKIE_HTTPONLY = True
SESSION_SAVE_EVERY_REQUEST = True
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"bidsuite.security": {"handlers": ["console"], "level": "INFO"}},
}
