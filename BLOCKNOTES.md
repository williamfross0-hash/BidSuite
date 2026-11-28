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

## B03
Built: deploy/release_manifest.py (standard library only): `build` (components.json + uv.lock + `--digest NAME=sha256:…` → release-manifest.json), `check` (AT-I2: refuses a component whose supported-until date is before today's UTC date, or whose date, exact version or sha256 digest is missing; exit 1 lists each), `images` (third-party image refs). Fields per 4.3: name, kind, version, image_digest, supported_until (+ its source).
deploy/components.json: the 4 images, Python, Django, Gunicorn, psycopg. Package versions come from uv.lock; every other version and every supported-until date is "Not verified", so `build` refuses until a person enters each with its source. No date was filled from memory.
.github/workflows/release.yml: on v* tags (or by hand on a tag): reuses ci.yml (now has workflow_call; mypy also checks the tool), builds amd64+arm64 app image to ghcr.io/<owner>/bidsuite-app, resolves third-party digests, builds and checks the manifest, then cosign keyless signs the image by digest and the manifest (bundle), copies Sigstore's trusted_root.json, and attaches manifest, bundle and trusted root to the GitHub Release. Signer identity: …/.github/workflows/release.yml@refs/tags/<tag>.
Tests: tests/test_b03_release.py (21 pass; 67 in the suite) incl. test_at_i2_end_of_life_refusal and workflow structure (keyless, check before sign/publish). actionlint 1.7.12 + shellcheck: 0 errors (run with uvx, not a project dependency).
Not verified until the first tagged run on GitHub: keyless signing, the imagetools digest format, the trusted_root.json cache path, cosign-installer version, arm64 image build.
Decisions (design owner, 2026-11-26, B03 plan): only BidSuite's image is pushed and signed; third-party images are pinned by digest in the signed manifest.
Gaps for B04: run `check` and offline `cosign verify`/`verify-blob` before anything runs; python3 on a minimized Ubuntu install is Not verified; install-side uv lock --check; compose still pulls by tag (pull by manifest digest).
TODO(design): 4.3 "weekly and on any security advisory", lockfile refresh, vulnerability scan, SBOM: tools not named; deferred to a later block (B03b).
TODO(design): 4.3 "supported-until date" for BidSuite's own image: the company's support policy is Unknown.
TODO(design): 4.5 "offline bundle attached to each GitHub Release": not built here (installer blocks).
TODO(design): pin actions to commit SHAs at review (as B01a).

## B04
Built: installer/install.sh (steps 1-4 of 4.2; `--stop-after preflight|packages|release|images`, default images). Preflight: root, Ubuntu 26.04/24.04 (ID, VERSION_ID), amd64/arm64, ports 80/443 from /proc, timedatectl NTPSynchronized=yes, disk and memory reported only, missing base packages listed (ca-certificates curl tzdata python3-minimal gpg cosign unattended-upgrades). Packages: apt upgrade, 20auto-upgrades, conflicting Docker packages removed, Docker key fingerprint checked, Docker Engine + Compose from download.docker.com. Release: downloads manifest, release_manifest.py, their bundles and the trusted root; cosign verify-blob --offline pinned to identity and issuer; `release_manifest.py check`; kept in /etc/bidsuite/release/<tag> (0700). Images: cosign verify on BidSuite's image, then docker pull ref@digest for every image. Never wget; refuses if not stamped.
installer/stamp.sh writes tag, download URL, app image and signer identity into install.sh. release.yml (allowed for B04 by the design owner) stamps install.sh, signs install.sh, release_manifest.py and the manifest with --new-bundle-format, attaches all with <file>.sigstore.json bundles (manifest bundle renamed; B03 test updated).
Tests: tests/test_b04_install.py (15 pass; 82 in the suite): barebones ubuntu:26.04 container reaches image pull; refusals (bad signature, expired component, app image signature, not Ubuntu, not root, clock, port 443). SAMPLE stubs tests/b04/stubs (cosign, systemctl, timedatectl); SAMPLE HTTPS release and registry via host-gateway. Takes ~2 min; BIDSUITE_SKIP_INSTALL=1 skips.
Seen 2026-11-26: Docker repo has resolute and noble suites; Ubuntu 26.04 has cosign 2.6.2-1, python3-minimal 3.14.3. Docker key primary fingerprint 9DC8 5822 9FC7 DD38 854A E2D8 8D81 803C 0EBF CD88 as served; not published by Docker: Not verified.
Not verified: a real minimized Ubuntu Server VM (person runs: stamp with SAMPLE values, then `sudo bash install.sh --stop-after packages`; steps 3-4 need the first real release); real cosign verification and the new-bundle format both sides; python3 present on a minimized install (installed if missing).
Gaps: Ubuntu 24.04 has no cosign package: the installer stops at step 2 before changing anything. Compose still pulls by tag (step 7 block). Offline bundle not built.
TODO(design): 4.2/4.5 where the installer gets cosign on 24.04. 4.5 "private GitHub repository": token for release downloads and ghcr.io pulls.
TODO(design): 4.5 trusted root ships in the release it verifies (hash pin outside the release undecided). 4.2 "Ubuntu Server" vs other flavours not checkable. 4.2 disk and memory minimums Unknown.

## B07
Built: app/rules/contracts.py (frozen: Marker, CALC, STORE, CENT, NotApplicableFactor, COMPANION_SUFFIXES, VALUE_ATTR_SUFFIX="_value", MARKER_MAX_LENGTH=14; Protocols TrackedValue, TotalResult, TotalFunction[T], TrackedDateValue[T], TrackedFieldGroup). app/rules/tracked.py: the 5.1 code verbatim (token-compared with 5.1.md; only formatting differs): Tracked, Total, total(), TrackedDate. Import classes from app.rules.tracked.
app/rules/fields.py: TrackedField() and TrackedDateField(*, with_time=False). Field <name> creates column <name> (numeric(18,4) / date / timestamptz; model attribute <name>_value for queries), <name>_m varchar(14) ("" = none), _source text, _asof date, _reason text (companions nullable), and CHECK "<app>_<model>_<name>_tracked". Attribute <name> reads/writes Tracked or TrackedDate only (bare values refused); stored values are rounded half-up to 4 places first (Django rounds half-even). Also tracked_check(name), tracked_date_check(name).
Tests: tests/test_b07_tracked.py (test_at_x5_tracked_rules; every operator × marker pair: Unknown never becomes zero), tests/test_b07_fields.py + tests/b07/ (CHECK refuses every invalid pair, round trip, half-up storage, migration state keeps the CHECK) on SQLite and on postgres:18 in Docker (BIDSUITE_SKIP_STACK=1 skips). tests/test_b01b_apps.py: rules left out of the empty-contracts test. 199 pass in the suite.
No migrations (no models). Size: 3 app files, 575 lines incl. docstrings (above the ~400 guide; tracked.py is the 5.1 code itself).
Decisions (design owner, 2026-11-26, B07 plan approved with the proposals): contracts hold types/signatures, 5.1 classes in tracked.py; companion column types as above; TrackedDate CHECK mirrors its __post_init__; row version not built here.
Gaps: tracked fields are refused on abstract models (Django would drop the CHECK on children). Constraint names over 63 characters would be truncated by PostgreSQL.
TODO(design): 11.6 "Every editable record carries a row version. A save against a stale version is refused": no block builds it yet; app/rules/contracts.py is now frozen, so it needs its own contract block or a home in another module.
TODO(design): 5.1 states the CHECK only for Tracked ("a NULL value carries the Unknown or Not applicable marker…"); TrackedDate's CHECK mirrors TrackedDate.__post_init__.
TODO(design): 5.1 code refuses floats but not bool ("not isinstance(self.value, bool)"): Tracked(True, Marker.NONE) is accepted as written.
TODO(design): 5.1 "a duration in working days needs the calendar the source names": no calendar defined; not built.

## B08
Built (pure rules, no models, no migrations; contracts.py untouched): app/rules/evidence.py EvidenceClass (5.2 names), EvidenceTag (Judgment needs basis, owner, approver), ai_output() → NotVerified, accept(tag, *, person, cited_source, as_class), ConditionalFlag (must list missing evidence). app/rules/approvals.py ApprovalRecord (action, person, official_name, designation, on, evidence_file; value object), AuthorityLookup Protocol (role table, app.core implements), has_authority(), AUTHORIZED_OFFICIAL.
app/rules/status.py BidStatus, TakeoffStatus, PoStatus, SubmittalStatus (5.3 names), Machine, EvidenceKind, EvidenceFile, TransitionEvidence; check_transition(machine, current, target, evidence, authority) → TransitionResult(allowed, reasons); require_transition() raises TransitionRefused. Owning modules call it before every status change. app/rules/material.py is_material(factors, *, cost/schedule impact and threshold, post_award) → MaterialResult(True/False/None, reasons, threshold_needed).
Tests: tests/test_b08_status.py (test_at_x2_status_evidence; every state pair of each machine), tests/test_b08_evidence_material.py. 220 pass, 1 skipped. Also ruff's import-order fix in tests/b07/pg_check.py (I001 was on main).
Size: 4 app files, 346 code lines (515 with docstrings).
Decisions (design owner, B08 plan 2026-11-27): ApprovalRecord DB model, person, designation and file records come with app.core; WITHDRAWN from any non-final state; READY → HOLD allowed, SUBMITTED never goes back; takeoff READY not reversible; WITHDRAWN needs an Authorized Official record on bid, PO, submittal (AT-X2), withdrawal file on bids only (5.3); "beyond" threshold = strictly greater; separate cost and schedule thresholds from the caller; evidence files are references the caller supplies.
TODO(design): 5.3 no condition for PO/submittal CLOSED or submittal READY FOR AUTHORIZED RELEASE; none enforced.
TODO(design): 5.3 submittal "(+ normalized filter status)" and "approval only from a reviewer action record" not built.
TODO(design): 5.3 "Any open material item forces HOLD" is stated for the bid only; applied to the bid only.
TODO(design): 5.4 "Human-only actions (Guide §8)": action names not read; plain strings from the caller. 4D.3/4D.4 A threshold names and units not read.
TODO(design): 5.2 field rules for VerifiedSource, Calculation, OpenItem not stated; only Judgment's enforced. New public types live outside the frozen contracts.py (as B07's tracked.py); whether they need a contract block is undecided.
Gaps: B02 stack test and B04 tests errored in 2 of 3 full runs on block/B08 (each passed alone). In the fresh-clone run the B02 error was Docker Hub "429 Too Many Requests" on the python:3.14-slim-trixie manifest lookup (the build checks it even when cached); the other two errors' cause was not captured: Unknown.

## B09
Built: app/rules/categories.py: InformationCategory (Proprietary quotes, FCI, CUI, Export-controlled), ComplianceStatement C1–C7 (ids only; wording is a company setting), RESTRICTED, required_statements() (C1–C5 always, C6 for CUI/export-controlled, C7 for export-controlled), search_restricted(), SEARCH_RESTRICTED_LABEL, approval_fingerprint(categories, connector_id, ticks) (SHA-256 of sorted JSON; build choice).
app/rules/datagate.py: InstallAiPolicy (allow list), ConnectorView Protocol (connector_id, cui_itar_mark), BidDataState, DataApprovalRecord (+ approve(); approver must hold "Compliance Officer" in the role table via B08 AuthorityLookup), check_ai_call()/require_ai_allowed() → GateDecision listing every BlockReason, check_upload()/require_upload_allowed() (stale or missing approval blocks upload), require_web_search_allowed(), require_supplier_scope(), require_not_classified(). Errors: AiCallBlocked, SearchRestrictedError, ConfidentialQuoteError, ClassifiedImportRefused.
Tests: tests/test_b09_datagate.py (test_b09_ai_call_blocked_without_data_approval = Done when; test_at_ai2_cui_mark_and_approval_staleness), tests/test_b09_categories.py. No models, no migrations; contracts.py unchanged. App code 2 files, 246 code lines.
Decisions (design owner, 2026-11-27, "Approve" of the plan with its proposals): C1–C5 on every bid; own record with approver and date, no evidence file; ticker and approver may be the same person; a record is needed even for inputs with no category; the connector mark is checked on the bid's categories and the inputs together (AT-AI2 "a CUI bid").
Callers must: AiGateway calls require_ai_allowed() before every bid AI call and require_web_search_allowed() per field; upload code calls require_upload_allowed(). B09 cannot enforce that on code that does not exist yet.
TODO(design): new public types live outside the frozen contracts.py (as B08); contract block needed? TODO(design): 5.5 "install-time policy": its 4D.3 shape not read; plain allow list from the caller.
TODO(design): 5.5 "A bid-team member ticks them": no team table; ticked_by is recorded, not checked. C1–C7 wording changes do not make a record stale (only ids are fingerprinted).
TODO(design): 5.5 supplier quotes "never included in AI requests about another supplier": a request about no single supplier is refused every quote (most restrictive reading).
TODO(design): AT-AI2 "the Standard profile shows no mark" (10.0 screen rule); 8.1 step 2 per-drawing marking tick (takeoff); CHAT-02 runs without a data approval (10.6a, gateway); a bid with no connector can still be approved and upload.

## B10
Built: app/core/contracts.py (frozen): Role (User, Administrator), Designation (the 8 of 4A, spelled as 4A), NotPermitted, Protocols RoleTable and BidTeamLookup. Person ID = account primary key as a decimal string.
Models (migration core 0001): core.User (AUTH_USER_MODEL; AbstractUser + role, CHECK role valid); DesignationGrant (user, designation, granted_by/at, revoked_by/at; CHECKs: valid designation, revoked pair; one active grant per user and designation). Revoke marks, never deletes.
app/core/access.py: person_id(), is_administrator(), is_user(), DbRoleTable (holds/role_of/designations_of; satisfies rules AuthorityLookup), grant_designation(), revoke_designation(), can_open_bid(user, creator, bid_ref, teams), administrator_required.
Rules: only an active Administrator grants or revokes; designations go to active User accounts only; holds() is False for Administrator accounts, disabled accounts, revoked grants and unknown persons/designations. is_staff/is_superuser are not used for access.
URL: GET /administration/ (Administrators only; everyone else, signed-out included, gets 403).
Tests: tests/test_b10_accounts.py (test_at_w1_role_separation = "Done when"; 10 tests). Migration also applied and constraints checked on a throwaway PostgreSQL 18 container.
Decisions (design owner, 2026-11-27, "use your proposals"): custom user model; person ID = primary key; bid team table built by the Bid block (only the BidTeamLookup Protocol here); designations company-wide; signed-out 403 until B11.
TODO(design): 4A "Authorized Official designation on that bid" reads per-bid; holds() is company-wide (no bid argument).
TODO(design): 4A Administrator "View any bid read-only for support (every view logged); reassign a bid's owner; reopen an archived bid": needs the Bid record and audit log. can_open_bid() is False for Administrators.
TODO(design): 4A "SSO mapping department groups ... to designations" and sign-in pages, lockout, MFA (B11). 4A "Manage users (create, disable, reset password and MFA ...)" screens: later core block.
TODO(design): "Every write ... is logged": grants and revokes are not yet audit-logged (no audit log yet). 4A Bid Manager report access (7.9b): later.

## B11a
Built (split of B11, design owner 2026-11-27): django-allauth 65.23.0 [mfa,socialaccount] added to pyproject/uv.lock (allowed for B11a); account + mfa (authenticator app only) on; socialaccount not yet installed (B11b).
app/config/signin.py: SignInPolicy, load_policy(env). Install values BIDSUITE_SECURITY_PROFILE, _SIGNIN_MODE, _PASSWORD_MIN_LENGTH (>=16, default 16), _LOCKOUT_FAILURES, _SESSION_IDLE_MINUTES, _SESSION_END_MINUTES, _SSP_LOCAL_ACCOUNTS_CONFIRMED; prod refuses to start if missing or invalid, and on Enclave with local/both unless confirmed (4B). settings.BIDSUITE_SIGNIN; test/dev use SAMPLE values.
Models (migration core 0002): User.account_kind (Local/SSO), break_glass (CHECK: local Administrator only), failed_sign_ins, locked_at.
app/core/signin.py: PasswordRuleValidator, password_sign_in_allowed(), LocalAccountBackend, AccountAdapter (no sign-up, lockout count incl. wrong codes, break-glass WARNING on logger bidsuite.security), unlock_account(admin, user), SignInPolicyMiddleware (unused allauth pages 404, idle/end timeouts, enrolment before any page).
URLs: /accounts/login/, /accounts/logout/, /accounts/2fa/ (authenticate, TOTP activate). /administration/ now redirects signed-out visitors to sign-in.
Tests: tests/test_b11a_signin.py (test_at_g5_local_clauses; full AT-G5 is B11b). B01a, B10 tests and tests/compose.test.yaml updated for SAMPLE sign-in values and TOTP.
Gaps: deploy/compose.yaml does not pass the BIDSUITE_* sign-in values to web/worker (outside B11a folders): a real stack's web will refuse to start until the installer/compose block adds them. TOTP secrets stored unencrypted by allauth's default MFA adapter. No admin screens for users, unlock, MFA reset.
TODO(design): 11.1 "idle session lock" treated as session end. 11.1 "special character" undefined (any non-letter, non-number). First authenticator enrolment at first password sign-in (not designed).
TODO(design): 11.1 break-glass "alert and an audit entry": log line only (alert channel undesigned; audit log B12). Sign-in/failure events also only logged.
TODO(design): 11.1 Standard "two local Administrator accounts recommended": may they sign in in SSO-only mode? Here no. Lockout unlock by Administrator only (no timed unlock).
TODO(design): 11.1 "flagged after a set period without sign-in", account-review report, never-changing account kind: later blocks. Login redirect target (no home page): mfa_index.
## B11b
Built: SSO through OpenID Connect on allauth's openid_connect provider (allauth.socialaccount on; settings-only app, provider_id "sso": /accounts/oidc/sso/login/ and .../login/callback/, served only in sso and both modes). Claims come from the ID token only (fetch_userinfo off).
app/config/signin.py: SsoSettings, load_sso(env, mode), provider_settings(), Department, ProviderType. Install values BIDSUITE_SSO_PROVIDER, _ISSUER (https), _CLIENT_ID, _CLIENT_SECRET_FILE, _GROUPS_CLAIM, _ADMIN_GROUP, _GROUP_<DEPT> and _DESIGNATIONS_<DEPT> (optional), _MFA_CLAIM (or none) and _MFA_VALUE; prod refuses to start in sso/both mode if one is missing or invalid. SignInPolicy.sso_sign_in, .password_form_shown.
app/core/sso.py: SocialAccountAdapter (refuses: wrong issuer, missing MFA claim value, local or disabled account, no group, Administrators + department group), access_from_groups(), mfa_claim_present(), sync_designations(), disable_account(), sso_username() ("sso-" + hash of the subject; e-mail not stored). Role and designations re-synced at every SSO sign-in; leaving the groups disables (never deletes) and revokes group grants.
Model (migration core 0003): DesignationGrant.source (Administrator / SSO groups), granted_by nullable, CHECKs core_grant_source_granted_by and core_grant_revoked_pair_by_source. access.py: grant_designation refuses SSO accounts, revoke_designation refuses SSO-group grants. Login page: SSO button and password form per mode (signin_context).
Tests: tests/test_b11b_sso.py (40; test_at_g5_sign_in_modes = Done when, full AT-G5) with a SAMPLE fake provider (in-memory discovery and token answers). Migrations checked by hand on postgres:18 (all bad grant rows refused).
Decisions (design owner, 2026-11-27, "approved" plan Q1–Q9): issuer from the install, provider type recorded only; department designations are install values, no default; Administrators + department group refused; no group: refused / disabled, stays disabled on rejoining; SSO designations only from groups; MFA claim optional on both profiles.
Gaps: deploy/compose.yaml passes no BIDSUITE_SSO_* value or secret file (outside B11b folders). No sign-out at the provider (openid_connect_logout 404). allauth does not check the signature of an ID token fetched directly from the token endpoint (its code cites OpenID Connect Core). No screen to re-enable a disabled SSO account.
TODO(design): 11.1 GCC High endpoints and the MFA claim mechanism Not verified: both are install values; Entra group claim content (IDs, many-group overage) Not verified.
TODO(design): 11.1 "ends their BidSuite access at next sign-in": groups read only at sign-in; an open session runs to its idle or end time (no provider sync).
TODO(design): 4A "SSO mapping department groups ... to designations": which department gets which designation is not designed. 11.1 "flagged after a set period without sign-in": not built. SSO events only on bidsuite.security (B12).

## B12a
Built (split of B12, design owner 2026-11-27; B12b = log forwarding and export): models (migration core 0004) ChangeLog (6.1 columns + person), AuditEvent (kind, person, outcome, detail), DownloadLog (person, bid_id, file_ref, outcome, detail). Append-only: save of an existing row and delete() raise LogRowChanged; triggers refuse UPDATE/DELETE (SQLite, PostgreSQL) and TRUNCATE (PostgreSQL).
app/core/audit.py: model signals write one change row per changed field for every app.* model plus mfa.Authenticator and socialaccount.SocialAccount (password, TOTP data, SSO extra_data redacted; last_login, failed_sign_ins left out). audit_context(person, source, reason), is_logged(), record_event(kind, message, ...), record_download(person, file_ref, allowed=..., bid_id=...). Optional model attribute audit_bid_ref fills bid_id.
AuditMiddleware (after AuthenticationMiddleware): one transaction per request, source "web", person = signed-in account; views marked transaction.non_atomic_requests (/healthz) skip it. app/core/apps.py connects the signals.
Every log row is also one JSON line on logger bidsuite.audit after commit (for B12b). B11a/B11b bidsuite.security lines are now audit events (sign-in, failed sign-in, lockout, break-glass, session end, SSO refusal, SSO account changes); the human log line stays. Grant, revoke, unlock: "Administrator action" events, change rows name the Administrator.
Tests: tests/test_b12a_audit.py (13; test_every_write_and_download_logged = Done when; PostgreSQL 18 migrate + trigger check in Docker, BIDSUITE_SKIP_STACK=1 skips; source scan for bulk/raw writes).
Size: 9 app files incl. new audit.py (261 lines with docstrings) and apps.py; ~500 app lines in all, above the ~400 guide.
Decisions (design owner, 2026-11-27, "Approved" plan Q1–Q8): as above; source values web, sign-in flows (person), "SSO groups", system.
Gaps: the DB owner role can still drop triggers (separate DB role: installer/compose block). Nothing calls record_download yet (files block B13) or ADMIN_VIEW (Bid block). Background jobs must set audit_context and a transaction (jobs block).
TODO(design): 6.1 "checked per record type (9.2b)" not built (9.2b not read). Bulk writes bypass signals: forbidden by test, only failed_sign_ins counter uses update().
TODO(design): 11.1 break-glass "alert": channel undesigned. 11.1 "exportable" and "log collector" transport: B12b. Retention of log rows (11.6, 25 years) not read; rows are never deleted.

## B12b
Built (second part of B12; plan approved by the design owner 2026-11-27, Q1–Q6): app/config/logforward.py: load_forward(env), ForwardTarget, audit_logging(target) (the LOGGING setting), StdoutLineHandler, JsonSyslogHandler.
Forwarding: bidsuite.audit JSON lines (one per change, audit and download row, written by B12a after commit) now go to stdout, not stderr, and no longer propagate. Install value BIDSUITE_LOG_FORWARD (prod only): syslog://host:port = UDP, syslog+tcp://host:port = TCP; a malformed value refuses to start. Message "<14>bidsuite: {json}" (stdlib RFC 3164, facility user, info); TCP ends each message with a newline, UDP with the stdlib NUL.
Syslog is best effort: no error at start if the collector is down; a failed send writes one stderr line, closes the socket (reconnects for the next line), nothing is queued or resent. stdout carries every line.
app/core/export.py: GET /administration/audit/export/?log=change|audit|download&from=YYYY-MM-DD&to=YYYY-MM-DD (name audit_export). Administrators only; streamed CSV, every column, oldest first; dates inclusive, whole UTC days (change log on timestamp, others on at); detail as JSON text; cells starting = + - @ tab CR get a leading '. The export never contains its own row.
Each export is logged with record_download() (file_ref audit-export:<log>:<from>..<to>, detail log/from/to/rows) before the response; refused attempts are logged as refused downloads (signed out: redirect to sign-in, person ""; not an Administrator: 403; bad parameters: 400). Administration page has the export form.
Tests: tests/test_b12b_forward_export.py (27; Done when = test_every_log_row_forwarded_as_one_json_line [udp, tcp] and test_administrator_exports_each_log_by_date_range [3 logs]). Collectors are SAMPLE sockets on 127.0.0.1.
Size: 2 new app files (logforward.py 125 lines, export.py 124, with docstrings), 4 changed (settings base/prod, urls, administration.html): about 270 lines.
Gaps: deploy/compose.yaml does not pass BIDSUITE_LOG_FORWARD to web and worker (outside B12b folders; B05/compose block). No syslog over TLS (needs a package not chosen). Lines lost while a collector is down are not resent; UDP delivery is never confirmed. Rows written before B12b are not re-sent.
TODO(design): 11.1 "logging to the SIEM" / "the enclave's log collector": receiver, TLS, message format (RFC 5424?) and resending are not designed.
TODO(design): 11.1 "exportable": time zone for date ranges (UTC here; no company time zone designed); export of approval records and the AI call log (11.1 Audit lists them) belongs to the blocks that build those tables.
TODO(design): 11.1 "quarterly account-review report ... exportable for the SSP" is not this export (later core block).

## B13a
Built (split of B13, design owner 2026-11-27, "approved" plan Q1–Q12; B13b = Documents page, checked downloads, zip, AT-W2): model BidFile (migration core 0005: bid_ref, name, revision, superseded, sha256, size, categories, uploaded_by/at, path; one current revision per bid and name; delete() raises FileDeleteRefused) = the 4C document register. New audit kind "Upload refused".
app/core/scan.py: scan_stream(chunks) → ScanResult (clamd INSTREAM at BIDSUITE_SCAN_ADDRESS, default scan:3310), parse_answer(); unreachable, timeout or no verdict → ScanUnavailable, upload refused (fail closed).
app/core/files.py: store_upload(user, bid_ref, file, categories, attested) → BidFile. Order: can_open, require_not_classified, categories (zero or more 5.5 values), require_upload_allowed (B09, DbRoleTable), then one pass through SHA-256, a temp file and clamd. Clean file stored once, read-only, at <BIDSUITE_FILES_ROOT>/<bid_ref>/<sha256>; same name re-uploaded = next revision, earlier marked superseded. Each refusal: record_event(UPLOAD_REFUSED, detail bid_id, name, reason, + signature/sha256 or gate reasons), UploadRefused(status 400/403/404/503).
Hook (Q1): BIDSUITE_BID_FILES names a BidFilesHook class (can_open, data_state, approval); default NoBids refuses every bid. The Bid block must supply the real one.
URL: /bids/<bid_ref>/files/upload/ (name bid_file_upload; GET form with attestation and category ticks, POST stores; signed out → sign-in).
Tests: tests/test_b13a_upload.py (21). Done when = test_at_w4_upload_scan (SAMPLE clamd) and test_at_w4_real_clamav (clamav/clamav:stable in Docker: bundled signatures reject EICAR on port 3310; freshclam cannot update from the workspace; BIDSUITE_SKIP_STACK=1 skips).
Found: on SQLite, changing a log table's constraint rebuilds it and drops B12a's append-only triggers; 0005 recreates core_auditevent's. Any later migration that alters a log table must do the same.
Size: 4 new app files (files.py 226 lines, scan.py 76, documents.py 48, upload.html), 3 changed (models, urls, settings base): about 410 lines with docstrings.
Gaps: a file is written before the register row commits; a rolled-back request leaves an unregistered stored file (same name = its hash, harmless, not cleaned). Generated outputs are not registered yet (B13b / generating blocks).
TODO(design): 4C "registered in the document register (T2)": table only; the T2 sheet is the exports block's. 4C "drag-and-drop on any bid page": plain form until bid pages exist.
TODO(design): 4C sets no upload size limit (clamd StreamMaxLength, Not verified). Hash method SHA-256 is a build choice (Q4). A file's categories are not checked against the bid's categories (5.5 silent).
TODO(design): BidFilesHook is outside the frozen contracts (as B08, B09); contract block needed?

## B13b
Built (second part of B13; plan approved by the design owner 2026-11-27, Q1–Q9, with B13a plan Q12): app/core/downloads.py: access_refusal(user, bid_ref), bid_documents(bid_ref), marking(row), send_file(user, bid_ref, file_id), send_zip(user, bid_ref), DownloadRefused. No model change, no migration.
URLs: /bids/<bid_ref>/documents/ (bid_documents: every revision, newest first per name, version, date, size, categories, Current/Superseded), /bids/<bid_ref>/files/<file_id>/ (bid_file_download: any revision), /bids/<bid_ref>/documents/zip/ (bid_documents_zip: current revision of every file).
Checks, in order: bid reference (404), signed out (redirect to sign-in, person ""), Administrator (403 until the 4A read-only view), BidFilesHook.can_open (403, AT-W2), unknown file or empty zip (404), stored file missing or SHA-256 differs from the register (500). The same handle is hashed, then sent.
Every download, allowed or refused, is one record_download() row before the response: file_ref bid-file:<file_id> (detail file_id, name, revision, sha256, categories) or bid-zip:<bid_ref> (detail files list); refusals add reason (zip: failed file ids). Opening the Documents page is not logged (Q8).
Sent unchanged as attachments: application/octet-stream (zip: application/zip, <bid_ref>_documents.zip, entries ZIP_STORED under their names, dated by upload), X-Content-Type-Options nosniff. The zip is built in a temporary file.
Marking banner (Q3, Q4): CUI and FCI (4C names CUI, CLAUDE.md 5 names CUI/FCI); one on each tagged row and one per category at the top of the page; export-controlled gets none. The file itself is not marked.
Tests: tests/test_b13b_downloads.py (12; Done when = test_at_w2_download_control: single file and zip, 403, refused rows). Reuses B13a's fixtures (bid, clamd).
Size: 2 new app files (downloads.py 200 lines, documents.html 45), 2 changed (documents.py +61, urls +16): about 320 lines with docstrings.
Gaps: no confirmation page before a CUI/FCI download (Q4). A zip of very large files is spooled to a temporary file in full before sending. Nothing registers generated outputs yet.
TODO(design): 4C "CUI-tagged files show a marking banner": banner wording; whether FCI and export-controlled need it (FCI included, export-controlled not).
TODO(design): 4C "every output (workbooks, filled forms, basis of estimate, ...) is generated as a file, listed on the bid's Documents page": the generating blocks must register outputs as BidFile rows (or a contract for it).
TODO(design): 4A Administrator read-only bid view: until it exists Administrators get 403 on bid files (Q12); the Bid block supplies the real BidFilesHook.

## B14
Built (plan approved by the design owner 2026-11-27, Q1–Q10): models LibraryFolder (the nine 4C folders), LibraryEntry (folder, name, example), LibraryVersion (version 1.., sha256, size, published_by "" = seeded, path), LibraryCopy (bid_ref, bid_file, version, copied_by/at = the 4C stamp, Q4); versions and stamps raise LibraryChangeRefused on change or delete. Migration core 0006 (no log table touched).
app/core/library.py: seed_library(example_pack, source) reads library/manifest.json (folder, name, file, version, sha256, example), checks every hash first, stores masters read-only at <files root>/_library/<sha256>, seeding again adds nothing; publish_version(user, folder, upload, attested) (Administrators; attestation, clamd, hash; same name = next version, new name = new master); copy_into_bid(user, bid_ref, entry_id) (bid team via BidFilesHook, Administrators 403; byte-identical copy of the latest version, hash checked while copying, registered as the next BidFile revision, Q8); newer_versions(bid_ref); library_listing().
Command: manage.py seed_library [--example-pack] [--source DIR] (audit source "system"). library/manifest.json ships empty (Q3).
URLs (app/core/urls.py, included from app/config/urls.py, Q2): /library/ (library: read-only, any signed-in account, no master download, Q7), /bids/<bid_ref>/library/ (bid_library), POST /bids/<bid_ref>/library/<entry_id>/copy/ (bid_library_copy → Documents page), /administration/library/publish/ (library_publish). The Documents page shows "version N is available" with a Copy button.
Logging: writes by B12a's change log; a refused publish is an "Upload refused" event (detail library: true). Copy refusals are not logged (nothing is written; no new audit kind, AuditEvent has a CHECK on kind).
Tests: tests/test_b14_library.py (20). Done when = test_at_w3_template_copy and test_at_g4_library_part (skip = no EXAMPLE entries; load = EXAMPLE-labelled entries).
Size: about 660 lines of app code with docstrings and templates (library.py 342, models +118, pages 75): above the ~400 guide.
Gaps: full AT-G4 (catalog, assemblies, units, sample bids) waits for the blocks that build them; the last of those writes test_at_g4_example_pack (Q1). The bid-start wizard calls copy_into_bid() when it is built.
TODO(design): 4C contents: blank T1–T12/T5-S, takeoff and purchasing workbooks, service catalog, assembly templates and Reference files do not exist as files; owning blocks add manifest entries (forms and LT01–LT20 are B31's register) (Q3).
TODO(design): the Dockerfile copies only app/; library/ must be in the image for seeding at install (Dockerfile's block or B05) (Q10).
TODO(design): 1A "a work type that is off hides ... its templates": no work-type setting yet (Q9).
Outside the allowed folders: one line in app/config/urls.py (approved, Q2).

## B05a
Built (split of B05, design owner 2026-11-27, "approved" plan Q1–Q15; B05b = step 7, start and seed, AT-I1): install.sh steps 5 (config) and 6 (secrets); default --stop-after secrets; --answers FILE. Step 3 now also downloads and cosign-checks answers.py, compose.yaml and Caddyfile (release.yml signs and attaches them, Q3). Tests source install.sh with BIDSUITE_INSTALL_SOURCED=1.
installer/answers.py (stdlib, python3 -I): check | wizard (asks on /dev/tty; curl | bash uses stdin) | env | secrets. Answers file = flat `key: value` lines (Q7); unknown, repeated or not-applicable keys refused. Asked (Q6): site_address, tls_mode (+ files), security_profile, signin_mode, ssp_local_accounts_confirmed, password_min_length, lockout_failures, session_idle/end_minutes, sso_* (B11b names), first_admin_username/name/email/password_file (not in sso mode, Q9), example_pack, log_forward.
Host files: /etc/bidsuite (0700) answers, bidsuite.env (compose --env-file: hostname, secrets dir, TLS, images ref@digest), app.env (web/worker env_file: BIDSUITE_* sign-in, SSO, log forward), all 0600; deploy/ (compose.yaml, Caddyfile); tls/. Secrets (Q4) in /etc/bidsuite/secrets 0700: django_secret_key and postgres_password (owner 10001), db_postgres_password (owner 999, same password), sso_client_secret (10001, sso/both), first_admin_password (root), each 0400; generated secrets are kept on a rerun. Nothing secret is printed or written to settings.
compose.yaml: BIDSUITE_IMAGE_APP/_PROXY/_DB/_SCAN (defaults = old tags), app env_file, secrets db_postgres_password and sso_client_secret (/dev/null in local mode), proxy TLS env and /etc/caddy/tls mount (default deploy/tls). Caddyfile: tls-<mode> snippets (self-signed = tls internal, public = automatic ACME, internal-ca = company ACME URL + root, uploaded = files; Q13).
Enclave (AT-G1 installer part): stops before writing settings or secrets unless lockout, session times, password minimum ≥16 are set, and local/both only with ssp_local_accounts_confirmed: yes; defaults to sso.
Tests: tests/test_b05a_wizard.py (31; Done when = test_at_g1_install_part). Checks every answer against the app's own load_policy/load_sso/load_forward; steps 5-6 as root in python:3.14-slim-trixie; barebones ubuntu:26.04 through step 6 on B04's SAMPLE release. B02 (new secrets) and B04 (6 signed files; Env.run options) tests updated.
Size: answers.py 572 lines formatted (326 statements), install.sh +76, compose +29, Caddyfile +29, release.yml +8: about 710 lines, above the plan's estimate and the ~400 guide.
Gaps: ci.yml does not type-check installer/answers.py (outside folders; run mypy on it by hand). Image digests are written only for manifest names bidsuite-app, caddy, postgres, clamav; B05b must require all four before start. A refused interactive run can leave entered secrets in the root-only secrets folder.
TODO(design): 4B "First Administrator ... MFA enrolment": enrolled at first sign-in (B11a), not by the installer (Q8). 4.2 step 6 AI connector keys and 4B AI connectors, data-handling approval, business units, thresholds, rates, bonding, ERP, SMTP, backups, retention, work types: no table yet; owning blocks.
TODO(design): 4B "First Administrator ... required" vs SSO-only mode: no local first Administrator in sso mode (Q9). 4B "internal CA" read as the company CA's ACME address and root (Q13). Self-signed flag on the admin dashboard: later block.
