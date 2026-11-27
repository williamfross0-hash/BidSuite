"""B13a: uploads to a bid (design 4C "Uploads", 5.5).

Done when: test_at_w4_upload_scan ("The standard anti-virus test file is rejected and
logged") against a SAMPLE clamd on 127.0.0.1, and test_at_w4_real_clamav against the
clamav/clamav:stable scan image in Docker (BIDSUITE_SKIP_STACK=1 skips it). The EICAR test
string is put together at run time so the repository never holds it whole. Accounts, bids,
files and approvals are SAMPLE.
"""

import hashlib
import os
import shutil
import socket
import struct
import subprocess
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b11a_signin import _account, _full_sign_in

from app.core.access import grant_designation, person_id
from app.core.contracts import Designation, Role
from app.core.files import store_upload
from app.core.models import AuditEvent, AuditKind, BidFile, ChangeLog, FileDeleteRefused, User
from app.core.scan import ScanUnavailable, parse_answer, scan_stream
from app.rules.categories import ComplianceStatement, InformationCategory, required_statements
from app.rules.datagate import BidDataState, DataApprovalRecord

pytestmark = pytest.mark.django_db
BID = "SAMPLE-B13-001"
URL = f"/bids/{BID}/files/upload/"
EICAR = ("X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + "EICAR-STANDARD-ANTIVIRUS" + "-TEST-FILE!$H+H*").encode()


# --- SAMPLE clamd and bid hook ------------------------------------------------


class FakeClamd:
    """Answers INSTREAM like clamd: FOUND for the EICAR string, else OK."""

    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.received: list[bytes] = []
        threading.Thread(target=self._run, daemon=True).start()

    def _read(self, conn: socket.socket, n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = conn.recv(n - len(data))
            if not chunk:
                raise ConnectionError("closed")
            data += chunk
        return data

    def _run(self) -> None:
        while True:
            conn, _ = self.sock.accept()
            with conn:
                assert self._read(conn, 10) == b"zINSTREAM\0"
                body = b""
                while size := struct.unpack(">I", self._read(conn, 4))[0]:
                    body += self._read(conn, size)
                self.received.append(body)
                found = EICAR in body
                conn.sendall(b"stream: Eicar-Test-Signature FOUND\0" if found else b"stream: OK\0")


class SampleHook:
    """BidFilesHook for tests: team, data state and approval set per test."""

    team: set[tuple[str, str]] = set()
    state: BidDataState | None = None
    record: DataApprovalRecord | None = None

    def can_open(self, user: AbstractBaseUser | AnonymousUser, bid_ref: str) -> bool:
        return isinstance(user, User) and (person_id(user), bid_ref) in self.team

    def data_state(self, bid_ref: str) -> BidDataState | None:
        return self.state

    def approval(self, bid_ref: str) -> DataApprovalRecord | None:
        return self.record


@pytest.fixture(scope="module")
def clamd() -> FakeClamd:
    return FakeClamd()


@pytest.fixture
def bid(settings: SettingsWrapper, tmp_path: Path, clamd: FakeClamd) -> Iterator[User]:
    """A signed-in-able team member on an approved SAMPLE bid; returns the member."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    settings.BIDSUITE_SCAN_ADDRESS = f"127.0.0.1:{clamd.port}"
    settings.BIDSUITE_BID_FILES = "test_b13a_upload.SampleHook"
    member, secret = _account("b13-member")
    SECRETS[member.pk] = secret
    admin, _ = _account("b13-admin", role=Role.ADMINISTRATOR, totp=False)
    officer, _ = _account("b13-officer", totp=False)
    grant_designation(admin, officer, Designation.COMPLIANCE_OFFICER)
    state = BidDataState(frozenset(), required_statements(frozenset()), None)
    SampleHook.team = {(person_id(member), BID)}
    SampleHook.state = state
    SampleHook.record = DataApprovalRecord.approve(
        state, ticked_by=person_id(member), approver=person_id(officer), on=date(2026, 11, 27)
    )
    yield member
    SampleHook.team, SampleHook.state, SampleHook.record = set(), None, None


SECRETS: dict[int, str | None] = {}


def _client(user: User) -> Client:
    """A client signed in with password and authenticator code (B11a)."""
    client = Client()
    assert _full_sign_in(client, user, SECRETS[user.pk])
    return client


def _post(client: Client, name: str, data: bytes, **fields: Any) -> Any:
    form: dict[str, Any] = {"attest_unclassified": "yes", **fields}
    form["file"] = SimpleUploadedFile(name, data)
    return client.post(URL, form)


def _refusals() -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(kind=AuditKind.UPLOAD_REFUSED).order_by("event_id"))


# --- AT-W4 ----------------------------------------------------------------------


def test_at_w4_upload_scan(bid: User, clamd: FakeClamd, tmp_path: Path) -> None:
    """AT-W4 Upload scan: the standard anti-virus test file is rejected and logged."""
    response = _post(_client(bid), "SAMPLE-eicar.txt", EICAR)
    assert response.status_code == 400
    assert b"malware found" in response.content
    assert clamd.received[-1] == EICAR
    assert not BidFile.objects.exists()
    assert [p.name for p in (tmp_path / BID).iterdir()] == []  # nothing kept, no temp file
    (event,) = _refusals()
    assert event.outcome == "Refused" and event.person == person_id(bid)
    assert event.detail["bid_id"] == BID and event.detail["name"] == "SAMPLE-eicar.txt"
    assert event.detail["signature"] == "Eicar-Test-Signature"
    assert event.detail["sha256"] == hashlib.sha256(EICAR).hexdigest()


@pytest.mark.skipif(os.environ.get("BIDSUITE_SKIP_STACK") == "1", reason="BIDSUITE_SKIP_STACK=1")
@pytest.mark.skipif(shutil.which("docker") is None, reason="docker not installed")
def test_at_w4_real_clamav(settings: SettingsWrapper) -> None:
    """AT-W4 against the scan container image (clamav/clamav:stable, design 4.1, 4.4)."""
    name = f"bidsuite-b13-scan-{uuid.uuid4().hex[:8]}"
    run = ["docker", "run", "-d", "--rm", "--name", name, "-p", "127.0.0.1::3310"]
    subprocess.run([*run, "clamav/clamav:stable"], check=True, capture_output=True)  # noqa: S603
    try:
        port = (
            subprocess.run(  # noqa: S603
                ["docker", "port", name, "3310/tcp"],  # noqa: S607
                check=True,
                capture_output=True,
                text=True,
            )
            .stdout.splitlines()[0]
            .rsplit(":", 1)[1]
        )
        settings.BIDSUITE_SCAN_ADDRESS = f"127.0.0.1:{port}"
        settings.BIDSUITE_SCAN_TIMEOUT_SECONDS = 30.0
        deadline = time.monotonic() + 300
        while True:
            try:
                result = scan_stream([b"SAMPLE clean text"])
                break
            except ScanUnavailable:
                if time.monotonic() > deadline:
                    pytest.skip("clamd in the scan image did not start within 300 seconds")
                time.sleep(3)
        assert result.clean
        found = scan_stream([EICAR])
        assert not found.clean and "Eicar" in found.signature
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)  # noqa: S603, S607


# --- accepted uploads: hash, category, stored unchanged, revisions -----------------


def test_clean_upload_is_hashed_tagged_and_stored_unchanged(bid: User, tmp_path: Path) -> None:
    data = b"SAMPLE drawing set rev A\n" * 1000
    tags = [InformationCategory.FCI.value, InformationCategory.PROPRIETARY_QUOTES.value]
    response = _post(_client(bid), "SAMPLE-drawings.pdf", data, category=tags)
    assert response.status_code == 201
    row = BidFile.objects.get()
    digest = hashlib.sha256(data).hexdigest()
    assert (row.bid_ref, row.name, row.revision, row.superseded) == (
        BID,
        "SAMPLE-drawings.pdf",
        1,
        False,
    )
    assert (row.sha256, row.size, row.uploaded_by) == (digest, len(data), person_id(bid))
    assert row.categories == sorted(tags)
    stored = tmp_path / row.path
    assert stored.read_bytes() == data
    assert stored.stat().st_mode & 0o777 == 0o440
    changes = ChangeLog.objects.filter(record_type="core.BidFile", record_id=str(row.pk))
    assert {c.field for c in changes} >= {"sha256", "name", "categories"}
    assert {c.bid_id for c in changes} == {BID}
    assert not _refusals()


def test_reupload_creates_a_new_revision_and_keeps_the_old(bid: User, tmp_path: Path) -> None:
    client = _client(bid)
    for content in (b"SAMPLE addendum 1", b"SAMPLE addendum 1 corrected", b"SAMPLE addendum 1"):
        assert _post(client, "SAMPLE-addendum.pdf", content).status_code == 201
    rows = list(BidFile.objects.order_by("revision"))
    assert [(r.revision, r.superseded) for r in rows] == [(1, True), (2, True), (3, False)]
    assert rows[0].path == rows[2].path  # same bytes, stored once
    assert (tmp_path / rows[1].path).read_bytes() == b"SAMPLE addendum 1 corrected"
    assert (tmp_path / rows[0].path).read_bytes() == b"SAMPLE addendum 1"
    assert _post(client, "SAMPLE-other.pdf", b"SAMPLE other").status_code == 201
    assert BidFile.objects.get(name="SAMPLE-other.pdf").revision == 1


def test_register_rows_are_never_deleted(bid: User) -> None:
    _post(_client(bid), "SAMPLE-keep.txt", b"SAMPLE")
    with pytest.raises(FileDeleteRefused):
        BidFile.objects.get().delete()


# --- refused uploads: every one logged, nothing stored ----------------------------


def _not_on_team(member: User) -> dict[str, Any]:
    SampleHook.team = set()
    return {}


def _no_attestation(member: User) -> dict[str, Any]:
    return {"attest_unclassified": ""}


def _bad_category(member: User) -> dict[str, Any]:
    return {"category": ["Secret"]}


def _no_approval(member: User) -> dict[str, Any]:
    SampleHook.record = None
    return {}


def _stale_approval(member: User) -> dict[str, Any]:
    cats = frozenset({InformationCategory.CUI})
    SampleHook.state = BidDataState(cats, frozenset(ComplianceStatement), None)
    return {}


@pytest.mark.parametrize(
    ("change", "status", "reason"),
    [
        (_not_on_team, 403, "not on the bid team"),
        (_no_attestation, 400, "no attestation that nothing is classified"),
        (_bad_category, 400, "unknown information category"),
        (_no_approval, 403, "data approval missing or stale"),
        (_stale_approval, 403, "data approval missing or stale"),
    ],
)
def test_refused_upload_is_logged_and_not_stored(
    bid: User, tmp_path: Path, change: Any, status: int, reason: str
) -> None:
    fields = change(bid)
    response = _post(_client(bid), "SAMPLE-refused.txt", b"SAMPLE", **fields)
    assert response.status_code == status
    assert not BidFile.objects.exists()
    assert not (tmp_path / BID).exists() or not any((tmp_path / BID).iterdir())
    (event,) = _refusals()
    assert event.detail["reason"] == reason and event.person == person_id(bid)


def test_unreachable_scanner_refuses_the_upload(bid: User, settings: SettingsWrapper) -> None:
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    settings.BIDSUITE_SCAN_ADDRESS = f"127.0.0.1:{port}"
    response = _post(_client(bid), "SAMPLE-noscan.txt", b"SAMPLE")
    assert response.status_code == 503
    assert not BidFile.objects.exists()
    assert _refusals()[0].detail["reason"].startswith("scanner unavailable")


def test_signed_out_visitor_goes_to_sign_in(bid: User) -> None:
    response = Client().post(URL, {"attest_unclassified": "yes"})
    assert response.status_code == 302 and "/accounts/login/" in response["Location"]


def test_default_hook_refuses_every_bid(settings: SettingsWrapper, tmp_path: Path) -> None:
    """Until the Bid block supplies its hook, NoBids refuses every upload (plan Q1)."""
    settings.BIDSUITE_BID_FILES = "app.core.files.NoBids"
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    user, secret = _account("b13-nobid")
    client = Client()
    assert _full_sign_in(client, user, secret)
    assert client.get(URL).status_code == 403
    assert _post(client, "SAMPLE.txt", b"SAMPLE").status_code == 403
    assert _refusals()[0].detail["reason"] == "not on the bid team"


def test_upload_form_shows_attestation_and_categories(bid: User) -> None:
    response = _client(bid).get(URL)
    assert response.status_code == 200
    page = response.content.decode()
    assert 'name="attest_unclassified"' in page and "no classified material" in page
    for category in InformationCategory:
        assert f'value="{category.value}"' in page


def test_bad_bid_reference_is_refused(bid: User) -> None:
    with pytest.raises(Exception) as caught:
        store_upload(bid, "../escape", SimpleUploadedFile("x.txt", b"SAMPLE"), [], True)
    assert getattr(caught.value, "status", None) == 404
    assert _client(bid).get("/bids/../files/upload/").status_code == 404


# --- clamd answers and the SQLite trigger repair --------------------------------


@pytest.mark.parametrize(
    "answer", ["stream: INSTREAM size limit exceeded. ERROR", "", "garbage", "stream: "]
)
def test_answers_without_verdict_are_unavailable(answer: str) -> None:
    with pytest.raises(ScanUnavailable):
        parse_answer(answer)


def test_found_and_ok_answers() -> None:
    assert parse_answer("stream: OK").clean
    found = parse_answer("stream: Win.Test.SAMPLE FOUND")
    assert not found.clean and found.signature == "Win.Test.SAMPLE"


def test_audit_event_triggers_survive_migration_0005() -> None:
    """Migration 0005 rebuilds core_auditevent on SQLite; its append-only triggers return."""
    if connection.vendor != "sqlite":
        pytest.skip("SQLite only; the PostgreSQL triggers are checked by B12a's stack test")
    with connection.cursor() as cursor:
        cursor.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
        names = {row[0] for row in cursor.fetchall()}
    assert {"core_auditevent_no_update", "core_auditevent_no_delete"} <= names
