"""Settings shared by every environment.

Secrets are never written here. read_secret() takes them from a file named by
<NAME>_FILE (preferred) or from the <NAME> environment variable.
"""

import os
from pathlib import Path

from django.utils.csp import CSP

from app.config.logforward import ForwardTarget, audit_logging
from app.config.signin import SsoSettings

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
    # Background jobs (design 4.1, B88): django.tasks with the django-tasks-db backend; the
    # worker container runs app.core's run_worker (db_worker plus the schedule).
    "django_tasks_db",
    # Sign-in (B11a; design 4.1 "django-allauth with its mfa and socialaccount parts").
    # After app.core so BidSuite's templates override allauth's.
    "allauth",
    "allauth.account",
    "allauth.mfa",
    # B11b: SSO through OpenID Connect (4A, 11.1).
    "allauth.socialaccount",
    "allauth.socialaccount.providers.openid_connect",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # B98: the Content Security Policy (11.1, Django's built-in CSP support).
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # B12: one transaction per request; change-log rows name the signed-in person.
    "app.core.audit.AuditMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "app.core.signin.SignInPolicyMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "app.estimating.localtime.BidTimeZoneMiddleware",  # B140: the bid's own time zone (BS-021)
    "app.estimating.practice.PracticeBannerMiddleware",  # B82b1: PRACTICE on every page (11.2a)
    "app.core.signout.SignOutMiddleware",  # B118: Sign out on every page (BS-001)
    "app.estimating.shell.QuickMenuMiddleware",  # B126: the quick menu on every page (BS-005)
    "app.core.tips.FirstTimeTipMiddleware",  # B82c1: first-time tips (11.2a)
    "app.estimating.search.SearchBoxMiddleware",  # B83a: search box on every page (11.2a)
    "app.core.theme.ThemeMiddleware",  # B83c: stylesheet and theme on every page (11.2a)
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
                "app.core.signin.signin_context",
                "django.template.context_processors.csp",  # B98: {{ csp_nonce }}
            ],
        },
    },
]

# B98: Content Security Policy (design 11.1 "a Content Security Policy using Django's
# built-in CSP support"). Pages load scripts, styles, images and the PDF.js worker from
# BidSuite itself only; the few inline <script>/<style> blocks carry the request's nonce.
# 'wasm-unsafe-eval': PDF.js decodes JBIG2 and JPEG 2000 drawings with WebAssembly. No
# form-action: browsers apply it to the redirect to the SSO provider after a sign-in post.
# TODO(design): 11.1 gives no policy text; this is the smallest policy the pages work with.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.NONCE, CSP.WASM_UNSAFE_EVAL],
    "style-src": [CSP.SELF, CSP.NONCE],
    "img-src": [CSP.SELF, "data:", "blob:"],
    "font-src": [CSP.SELF, "data:"],
    "worker-src": [CSP.SELF, "blob:"],
    "connect-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
FORMAT_MODULE_PATH = ["app.config.formats"]  # BS-125: one date style
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"

# Sign-in (B11a; design 4A sign-in security, 11.1). Each settings file sets
# BIDSUITE_SIGNIN (app.config.signin.SignInPolicy); prod reads it from the install values.
AUTHENTICATION_BACKENDS = ["app.core.signin.LocalAccountBackend"]
AUTH_PASSWORD_VALIDATORS = [{"NAME": "app.core.signin.PasswordRuleValidator"}]
LOGIN_URL = "account_login"
# B94: after sign-in people land on My Bids (Home, 7.9); Administrators, who cannot open
# bid pages (4A), are sent on to Administration. A local account with no authenticator
# app is still sent to enrol first (app.core.signin).
LOGIN_REDIRECT_URL = "home"
ACCOUNT_ADAPTER = "app.core.signin.AccountAdapter"
# B110: the first-sign-in password change refuses the same password again.
_CHANGE_FORM = "app.core.signin.ChangePasswordForm"
ACCOUNT_FORMS = {"change_password": _CHANGE_FORM}  # pragma: allowlist secret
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
# SSO (B11b). BIDSUITE_SSO is app.config.signin.SsoSettings, or None when the sign-in mode
# is local; prod reads it from the install values. SOCIALACCOUNT_PROVIDERS follows it.
BIDSUITE_SSO: SsoSettings | None = None
SOCIALACCOUNT_PROVIDERS: dict[str, object] = {}
SOCIALACCOUNT_ADAPTER = "app.core.sso.SocialAccountAdapter"
SOCIALACCOUNT_AUTO_SIGNUP = True  # 11.1: SSO accounts are created on first sign-in
SOCIALACCOUNT_EMAIL_AUTHENTICATION = False  # never sign in to an account by matching e-mail
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = False
SOCIALACCOUNT_STORE_TOKENS = False
SOCIALACCOUNT_LOGIN_ON_GET = False
SESSION_COOKIE_HTTPONLY = True
SESSION_SAVE_EVERY_REQUEST = True
# B12a writes one JSON line per audit, change and download row on bidsuite.audit; B12b sends
# them to stdout (and, in prod, to BIDSUITE_LOG_FORWARD's syslog collector).
BIDSUITE_LOG_FORWARD_TARGET: ForwardTarget | None = None  # shown on the System page (B15d1)
LOGGING = audit_logging(None)

# BS-069: the takeoff grid saves up to 500 rows of 24 fields; Django's default is 1,000 fields.
DATA_UPLOAD_MAX_NUMBER_FIELDS = 15_000

# Files (B13a, design 4C, 4.4). Files live outside the containers; the scan container's
# clamd checks every upload. BIDSUITE_BID_FILES names the BidFilesHook class (bid access,
# data state, data approval): the Bid block's hook (B62a; bid creator or team may open).
BIDSUITE_FILES_ROOT = os.environ.get("BIDSUITE_FILES_ROOT", "/srv/bidsuite/files")
BIDSUITE_SCAN_ADDRESS = os.environ.get("BIDSUITE_SCAN_ADDRESS", "scan:3310")
BIDSUITE_SCAN_TIMEOUT_SECONDS = 120.0
BIDSUITE_BID_FILES = "app.estimating.bidfiles.EstimatingBidFiles"
# B87: AiConfig.ready() registers the production AI gateway (app.ai.production). Tests set
# False and register their own fake gateways. TODO(design): 10.1 names no request timeout.
BIDSUITE_AI_PRODUCTION_GATEWAY = True
# B88: in production every AI call runs in the worker (app.ai.relay); keys are read there only.
BIDSUITE_AI_IN_WORKER = False
TASKS = {"default": {"BACKEND": "django_tasks_db.DatabaseBackend"}}
# B88: how often the worker runs the scheduled jobs (app.core.jobs). TODO(design): 7.9c and
# 11.6 name no interval; every job is safe to rerun.
BIDSUITE_SCHEDULE_MINUTES = 5
# BS-089: an in-house model on a small computer can need longer than 120 seconds a sheet.
BIDSUITE_AI_TIMEOUT_SECONDS = int(os.environ.get("BIDSUITE_AI_TIMEOUT_SECONDS", "120"))
# B145 (BS-046): AI calls the worker makes side by side. TODO(design): 4.4 names no number.
BIDSUITE_AI_PARALLEL_CALLS = 8
