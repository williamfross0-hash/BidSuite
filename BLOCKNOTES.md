# BLOCKNOTES

One entry per finished block, 15 lines or fewer.

## B01a
Built: uv project (Python 3.14, hashed uv.lock: Django 6.1.3, Gunicorn 27.0.1; dev: mypy 2.4.1 + django-stubs 6.1.2, Ruff 0.17.6, pytest 9.2.0, pytest-django 4.14.0, detect-secrets 1.5.0, pre-commit 4.7.0).
Settings: app.config.settings.{base,dev,test,prod}. read_secret(NAME) reads NAME_FILE, then NAME. Prod refuses to start without DJANGO_SECRET_KEY, DJANGO_ALLOWED_HOSTS or POSTGRES_PASSWORD; sets secure cookies and the proxy TLS header.
URL: GET /healthz returns "ok" (no sign-in, no data). WSGI: app.config.wsgi:application (defaults to prod settings).
CI: .github/workflows/ci.yml runs uv lock --check, detect-secrets on every tracked file, Ruff lint and format, mypy (strict) and pytest.
Pre-commit: .pre-commit-config.yaml (local hooks through uv run); enable with `uv run pre-commit install`. Baseline .secrets.baseline holds only the SAMPLE strings in test code.
Tests: tests/test_b01a_skeleton.py (8 pass). Run: `uv run pytest`.
Layout note: app/__init__.py added so modules are app.<name> (outside B01a's allowed folders; needed for the package).
Gaps: B01b adds the nine empty apps and their contracts.py. The PostgreSQL driver comes with B02. actions/checkout@v4 is a tag, not a SHA.
TODO(design): task backend package (4.1 "package choice Not verified"; needed by B02, B27), decision deferred by the design owner 2026-11-26.
TODO(design): PDF writer and PDF form-filling library (4.1 "block B01 raises the choice"; needed by B31, B63).
TODO(design): session timeouts and HSTS values (11.1); set in B11, not here.
Decided 2026-11-26 by the design owner: static type checker = mypy with django-stubs.
