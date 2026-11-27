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

## B01b
Built: nine empty apps app.rules, app.core, app.estimating, app.forms, app.servicequote, app.takeoff, app.purchasing, app.ai, app.exports, registered in base settings INSTALLED_APPS (labels = folder names).
Each has __init__.py (docstring citing its 12.2 design sections) and contracts.py (docstring only: no imports, classes or functions). No apps.py: Django's default AppConfig is used. No models, so no migrations.
Tests: tests/test_b01b_apps.py (29 pass; 37 in the suite): apps load, docstrings cite 12.2 sections, contracts.py holds only a docstring, system check, no missing migrations. Run: `uv run pytest`.
Also: untracked 8 __pycache__/*.pyc files that the revision 29 design commit had added by mistake (.gitignore already excludes them).
Size: 19 small files, above the ~6-file guide; accepted because the design owner's B01 split made B01b exactly this scope.
Built locally with no GitHub push or pull request (design owner, 2026-11-26); CI ran as local commands.
Gaps: the full-repository secret scan (CI step) runs past 5 minutes locally because of docs/; only changed files were scanned here.
TODO(design): none raised; 12.2 now names every app's sections.

## B02
Built: Dockerfile (one image for web and worker: python:3.14-slim-trixie, uv 0.11.32, deps from hashed uv.lock, non-root uid 10001, Gunicorn on :8000); deploy/compose.yaml (proxy caddy:2.11, web, worker, db postgres:18, scan clamav/clamav:stable); deploy/Caddyfile; .dockerignore. Added psycopg[binary] 3.3.9 (pyproject.toml, uv.lock).
Run: BIDSUITE_HOSTNAME=<name> BIDSUITE_SECRETS_DIR=<folder with django_secret_key, postgres_password> docker compose -f deploy/compose.yaml up -d --wait
Mounts (4.4): /srv/bidsuite/files (web, worker), /srv/bidsuite/backups (worker), /srv/bidsuite/db (db). Certificates and signatures in named volumes proxy_certificates, scan_signatures. Only proxy publishes 80/443.
Health checks: proxy (Caddy admin API), web (GET /healthz), worker (manage.py check --database default), db (pg_isready), scan (clamdcheck.sh). Intervals and timeouts are build choices, not design values.
Tests: tests/test_b02_stack.py (9 pass; stack test needs a Docker daemon, uses tests/compose.test.yaml, temporary folders, SAMPLE secrets; BIDSUITE_SKIP_STACK=1 skips it). Behind a TLS-re-signing proxy set BIDSUITE_EXTRA_CA=<CA file> (optional build secret, never stored in the image).
Versions seen 2026-11-26: Caddy 2.11.9, PostgreSQL 18.7, ClamAV 1.5.5, Python 3.14.10, Docker 29.9.3, Compose v5.7.1. ClamAV signature updates from this workspace: Not verified.
Gaps: worker idles until db_worker is installed; host secrets folder, file ownership of /srv/bidsuite, second backup location are the installer's.
TODO(design): 4.4 "security headers, upload size limit": header list and limit not given; not set.
TODO(design): 4.4 "Certificates": production certificate source not given; localhost uses Caddy's local CA.
TODO(design): worker command; django-tasks-db db_worker (4.1) arrives with the background-jobs block.
TODO(design): image pinning by tag or digest (4.3, not read in B02).
TODO(design): where secret files live on the host (4.4 silent; installer block).
