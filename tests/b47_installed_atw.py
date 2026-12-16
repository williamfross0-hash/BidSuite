"""B47: AT-W1 to AT-W4 on an installed BidSuite stack (design 11.3 AT-W, 4A, 4C).

The AT-W tests of B10, B13a, B13b and B14 run on the test database with stand-ins (SQLite,
a SAMPLE clamd, a SAMPLE bid hook). This script runs the same four pass conditions on an
installed stack: its PostgreSQL 18, its scan container (real ClamAV), the files folder
under /srv/bidsuite/files, the real bid hook and the production settings. It is fed to
`python manage.py shell` in the installed web container (test_b05b_start's AT-I1 run sets
BIDSUITE_B47_RUN=1 and BIDSUITE_B47_HOST) and prints one line per test: "AT-Wn PASS" or
"AT-Wn FAIL: <why>". tests/test_b47_platform.py imports it and runs the same checks on the
test database. Accounts, the business unit, the practice bid and every file are SAMPLE.

Pages are opened with Django's test client inside the web container, after a full local
sign-in (password and authenticator code), so the sign-in policy, the role checks and the
download log run as installed; Caddy and Gunicorn are left out of these four checks
(AT-I1 already opens the sign-in page through them).
TODO(design): 4C uploads on a real bid stay refused until the data-gate block supplies the
bid's data state (app/estimating/bidfiles.py), so AT-W4 is run through the other scanned
upload, an Administrator's Master Library publish (B14: "Upload refused" event).
"""

from __future__ import annotations

import hashlib
import os
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from allauth.mfa.totp.internal.auth import (
    TOTP,
    format_hotp_value,
    generate_totp_secret,
    hotp_value,
)
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from app.core.access import DbRoleTable, grant_designation, person_id
from app.core.companysettings import add_unit, business_units
from app.core.contracts import Designation, NotPermitted, Role
from app.core.files import files_root
from app.core.library import LibraryRefused, copy_into_bid, publish_version
from app.core.models import (
    AccountKind,
    AuditEvent,
    AuditKind,
    DownloadLog,
    LibraryCopy,
    LibraryEntry,
    Outcome,
    User,
)
from app.estimating import practice
from app.rules.approvals import ApprovalRecord, has_authority

# SAMPLE password, made up for these checks only (11.1 rule: 16+ characters, four kinds).
PASSWORD = "Sample-B47-Passw0rd-1!"  # noqa: S105  # pragma: allowlist secret
# The standard anti-virus test file (EICAR), built in parts as in tests/test_b13a_upload.py.
EICAR = ("X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + "EICAR-STANDARD-ANTIVIRUS" + "-TEST-FILE!$H+H*").encode()


@dataclass
class Run:
    """One run's SAMPLE accounts and bid; names carry a random part so reruns never clash."""

    host: str
    tag: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    secrets: dict[int, str] = field(default_factory=dict)
    admin: User | None = None
    member: User | None = None
    bid_ref: str = ""
    copy: LibraryCopy | None = None

    def account(self, name: str, role: Role = Role.USER) -> User:
        user = User.objects.create_user(
            username=f"sample-b47-{name}-{self.tag}",
            password=PASSWORD,
            role=role.value,
            account_kind=AccountKind.LOCAL,
        )
        secret = generate_totp_secret()
        TOTP.activate(user, secret)
        self.secrets[user.pk] = secret
        return user

    def signed_in(self, user: User) -> Client:
        """A full local sign-in: password step, then the authenticator code (11.1)."""
        client = Client(HTTP_HOST=self.host, HTTP_X_FORWARDED_PROTO="https")
        response = client.post(
            reverse("account_login"), {"login": user.username, "password": PASSWORD}
        )
        if response.status_code == 302 and response["Location"] == reverse("mfa_authenticate"):
            client.post(reverse("mfa_authenticate"), {"code": _code(self.secrets[user.pk])})
        assert "_auth_user_id" in client.session, f"{user.username} could not sign in"
        return client


def _code(secret: str) -> str:
    """The current authenticator code (as tests/test_b11a_signin.py: a code is used once,
    and one made in the last seconds of a 30-second period waits for the next)."""
    cache.clear()
    if 30 - time.time() % 30 < 5:
        time.sleep(30 - time.time() % 30 + 0.1)
    return str(format_hotp_value(hotp_value(secret, int(time.time()) // 30)))


def _body(response: object) -> bytes:
    return b"".join(response.streaming_content)  # type: ignore[attr-defined]


def at_w1(run: Run) -> None:
    """AT-W1: Users cannot open Administration; Administrators cannot approve without a
    designation."""
    run.admin = admin = run.account("admin", Role.ADMINISTRATOR)
    user = run.account("user")
    assert run.signed_in(user).get("/administration/").status_code == 403
    assert run.signed_in(admin).get("/administration/").status_code == 200
    table = DbRoleTable()
    assert not any(table.holds(person_id(admin), d) for d in Designation)
    try:
        grant_designation(admin, admin, Designation.PRICING_APPROVER)
    except NotPermitted:
        pass
    else:
        raise AssertionError("an Administrator was granted a designation")
    record = ApprovalRecord(
        action="SAMPLE price approval",
        person=person_id(admin),
        official_name="SAMPLE Official",
        designation=Designation.PRICING_APPROVER.value,
        on=date(2026, 12, 16),
        evidence_file="SAMPLE-evidence.pdf",
    )
    assert not has_authority(record, table)


def _bid(run: Run) -> str:
    """A SAMPLE practice bid started by a User (the real bid hook: creator and team)."""
    assert run.admin is not None
    if not business_units():
        add_unit(run.admin, "SAMPLE-B47", "SAMPLE unit", "SAMPLE town", "SB", "SAMPLE B47")
    run.member = run.account("member")
    return str(practice.start(run.member, "SAMPLE-1").bid_id)


def at_w3(run: Run) -> None:
    """AT-W3: Copying into a bid leaves the master unchanged and stamps the version."""
    run.bid_ref = _bid(run)
    entry = LibraryEntry.objects.order_by("entry_id").first()
    assert entry is not None, "the Master Library has no entry to copy"
    version = entry.latest()
    assert version is not None
    master = files_root() / version.path
    before = (master.read_bytes(), master.stat().st_mode, version.version, version.sha256)
    assert run.member is not None
    run.copy = copy = copy_into_bid(run.member, run.bid_ref, entry.entry_id)
    version.refresh_from_db()
    after = (master.read_bytes(), master.stat().st_mode, version.version, version.sha256)
    assert after == before, "the master changed"
    assert hashlib.sha256(after[0]).hexdigest() == version.sha256
    assert entry.latest() == version, "copying made a new master version"
    assert copy.bid_ref == run.bid_ref and copy.version_id == version.pk
    assert copy.copied_by == person_id(run.member) and copy.copied_at is not None
    assert copy.bid_file.sha256 == version.sha256 and copy.bid_file.name == entry.name


def at_w2(run: Run) -> None:
    """AT-W2: A user outside a bid team receives 403 on that bid's files; the attempt is
    logged."""
    assert run.copy is not None and run.member is not None, "AT-W3 made no bid file"
    ref, row = run.bid_ref, run.copy.bid_file
    file_url, zip_url = f"/bids/{ref}/files/{row.file_id}/", f"/bids/{ref}/documents/zip/"
    outsider = run.account("outsider")
    client = run.signed_in(outsider)
    single, whole = client.get(file_url), client.get(zip_url)
    assert (single.status_code, whole.status_code) == (403, 403)
    logged = DownloadLog.objects.filter(person=person_id(outsider)).order_by("download_id")
    assert [(r.file_ref, r.outcome) for r in logged] == [
        (f"bid-file:{row.file_id}", Outcome.REFUSED),
        (f"bid-zip:{ref}", Outcome.REFUSED),
    ]
    assert all(r.bid_id == ref and r.detail["reason"] == "not on the bid team" for r in logged)
    allowed = run.signed_in(run.member).get(file_url)
    stored = (files_root() / ref / row.sha256).read_bytes()
    assert allowed.status_code == 200 and _body(allowed) == stored


def at_w4(run: Run) -> None:
    """AT-W4: The standard anti-virus test file is rejected and logged."""
    assert run.admin is not None
    name = f"SAMPLE-b47-eicar-{run.tag}.txt"
    try:
        publish_version(run.admin, "Reference", SimpleUploadedFile(name, EICAR), True)
    except LibraryRefused as refused:
        assert "malware found" in str(refused), str(refused)
    else:
        raise AssertionError("the anti-virus test file was accepted")
    assert not LibraryEntry.objects.filter(name=name).exists()
    event = AuditEvent.objects.filter(kind=AuditKind.UPLOAD_REFUSED.value).order_by("pk").last()
    assert event is not None and event.outcome == Outcome.REFUSED
    assert event.person == person_id(run.admin)
    assert event.detail["name"] == name and event.detail["reason"] == "malware found"


CHECKS: tuple[tuple[str, Callable[[Run], None]], ...] = (
    ("AT-W1", at_w1),
    ("AT-W3", at_w3),  # makes the bid file that AT-W2 tries to download
    ("AT-W2", at_w2),
    ("AT-W4", at_w4),
)


def run_all(host: str) -> dict[str, str]:
    """Run the four checks in order; returns {test ID: "PASS" or "FAIL: <why>"}."""
    run, results = Run(host), {}
    for test_id, check in CHECKS:
        try:
            check(run)
            results[test_id] = "PASS"
        except Exception as error:  # noqa: BLE001  (each failure is reported, then the next runs)
            last = traceback.format_exception_only(error)[-1].strip()
            results[test_id] = f"FAIL: {last}"
    return results


if os.environ.get("BIDSUITE_B47_RUN") == "1":  # fed to manage.py shell on an installed stack
    for test_id, outcome in sorted(run_all(os.environ["BIDSUITE_B47_HOST"]).items()):
        print(f"{test_id} {outcome}")
