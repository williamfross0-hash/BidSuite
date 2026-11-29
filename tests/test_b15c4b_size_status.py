"""B15c4b: Company settings -> Size status by NAICS code (design 4D.3 group (1), 4D.6, AT-SB1).

SAMPLE accounts, SAMPLE NAICS codes and SAMPLE size standards only; nothing here is a real
SBA table value.
"""

import hashlib
import os
from datetime import date, timedelta
from pathlib import Path

import pytest
import test_b13a_upload as b13a
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b11a_signin import _account, _full_sign_in

from app.core import sizestatus as ss
from app.core.companysettings import SettingRefused
from app.core.contracts import Role
from app.core.models import (
    Applies,
    AuditEvent,
    AuditKind,
    ChangeLog,
    CompanySettingChangeRefused,
    SizeStatus,
    SizeStatusVersion,
    User,
)
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
PAGE = "/administration/company/size-status/"
NAICS = "SAMPLE-1"
STANDARD = "SAMPLE standard text (not a real SBA value)"
CITE = "SAMPLE citation"
EVIDENCE = b"%PDF-1.4 SAMPLE SAM.gov representation\n"
clamd = b13a.clamd


@pytest.fixture
def files(settings: SettingsWrapper, tmp_path: Path, clamd: b13a.FakeClamd) -> Path:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    settings.BIDSUITE_SCAN_ADDRESS = f"127.0.0.1:{clamd.port}"
    return tmp_path


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _admin(name: str) -> User:
    return _account(name, role=Role.ADMINISTRATOR, totp=False)[0]


def _save(user: User, status: str = "Small", **extra: object) -> SizeStatusVersion:
    args: dict[str, object] = {
        "naics_code": NAICS,
        "effective_from": timezone.localdate(),
        "status": status,
        "as_of_text": "",
        "size_standard": STANDARD,
        "citation": CITE,
        "reason": "SAMPLE setup",
        **extra,
    }
    return ss.save_size_status(user, **args)  # type: ignore[arg-type]


def test_at_sb1_size_status_recorded_and_read(files: Path) -> None:
    """AT-SB1 (company-settings part): a current status per NAICS code can be recorded and
    read. With nothing recorded the status is Unknown; an Administrator records Small with the
    size standard (a Not verified regulatory_check), the as-of date and the SAM.gov
    representation; the function the bid-start wizard and G-17 call reads it back."""
    admin, client = _signed_in("sb-admin", Role.ADMINISTRATOR)
    before = ss.size_status(NAICS)
    assert before.status == SizeStatus.UNKNOWN and not before.recorded
    assert before.as_of.marker == Marker.UNKNOWN and before.size_standard is None
    assert "No size status recorded (Unknown)" in client.get(PAGE).content.decode()

    as_of = timezone.localdate() - timedelta(days=3)
    form = {
        "naics_code": f"  {NAICS} ",
        "effective_from": timezone.localdate().isoformat(),
        "status": "Small",
        "as_of": as_of.isoformat(),
        "size_standard": STANDARD,
        "citation": CITE,
        "official_source": "SAMPLE source",
        "reason": "SAMPLE representation recorded",
        "attest": "yes",
        "evidence": SimpleUploadedFile("SAMPLE-rep.pdf", EVIDENCE, "application/pdf"),
    }
    assert client.post(PAGE, form).status_code == 302

    got = ss.size_status(NAICS)
    assert got.recorded and got.status == SizeStatus.SMALL
    assert got.as_of.value == as_of and got.as_of.source_ref == ss.SOURCE
    assert got.size_standard is not None
    assert got.size_standard.verified_value == STANDARD and got.size_standard.citation == CITE
    assert got.size_standard.applies == Applies.NOT_VERIFIED
    assert got.size_standard.subject_type == "Size standard"
    assert got.evidence is not None and got.evidence.name == "SAMPLE-rep.pdf"
    assert [r.naics_code for r in ss.size_statuses()] == [NAICS]
    assert ss.size_status("SAMPLE-2").status == SizeStatus.UNKNOWN  # other codes stay Unknown
    page = client.get(PAGE).content.decode()
    assert "Small" in page and STANDARD in page and "Applies: Not verified" in page

    version = got.version
    assert version is not None
    changes = ChangeLog.objects.filter(record_type="core.SizeStatusVersion")
    assert changes.filter(field="status", new="Small").exists()
    assert {c.person for c in changes} == {str(admin.pk)}
    assert {c.reason for c in changes} == {"SAMPLE representation recorded"}
    event = AuditEvent.objects.get(kind=AuditKind.ADMIN_ACTION, detail__action="size status saved")
    assert event.detail["naics_code"] == NAICS and event.detail["status"] == "Small"


def test_status_is_one_of_three_words_and_blank_reads_unknown(files: Path) -> None:
    """4D.3: Small, Other than small or Unknown; a blank value reads Unknown (B.3)."""
    admin = _admin("sb-admin2")
    assert set(SizeStatus.values) == {"Small", "Other than small", "Unknown"}
    assert _save(admin, "").status == SizeStatus.UNKNOWN
    assert not ss.size_status(NAICS).recorded
    assert _save(admin, "Other than small").status == SizeStatus.OTHER_THAN_SMALL
    with pytest.raises(SettingRefused, match="Status: choose one of"):
        _save(admin, "Medium")
    blank = _save(admin, "Small", as_of_text="")
    assert getattr(blank, "as_of").marker  # noqa: B009 (TrackedDateField property) == Marker.UNKNOWN
    with pytest.raises(SettingRefused, match="As-of date"):
        _save(admin, "Small", as_of_text="last week")


def test_size_standard_is_text_not_verified_with_citation(files: Path) -> None:
    """4D.3 "the size standard as the SBA table states it (a regulatory_check)": stored as
    text, never a number; needs its citation (4D.6 NOT NULL); applies = Not verified until a
    person records Yes or No, which records who checked and when."""
    admin = _admin("sb-admin3")
    with pytest.raises(SettingRefused, match="needs its citation"):
        _save(admin, citation=" ")
    with pytest.raises(SettingRefused, match="enter the size standard"):
        _save(admin, size_standard="", citation="", applies="Yes")
    unknown = _save(admin, size_standard="", citation="")
    assert unknown.size_standard == "" and ss.size_status(NAICS).size_standard is None
    text = _save(admin, size_standard="SAMPLE 1,234.5 units")
    assert text.size_standard == "SAMPLE 1,234.5 units" and text.applies == Applies.NOT_VERIFIED
    assert text.checked_by == "" and text.checked_date is None
    checked = _save(admin, applies="Yes", rationale="SAMPLE checked")
    assert checked.applies == Applies.YES and checked.checked_by == str(admin.pk)
    assert checked.checked_date == timezone.localdate()


def test_latest_version_on_or_before_a_day_is_in_effect(files: Path) -> None:
    """4D.3 "versioned (effective_from)"; a later version replaces an earlier one from its
    day; a version with no new evidence file keeps the evidence it replaces (plan Q8)."""
    admin = _admin("sb-admin4")
    today = timezone.localdate()
    first = _save(
        admin,
        effective_from=today - timedelta(days=10),
        evidence_name="SAMPLE.pdf",
        evidence_data=EVIDENCE,
        attested_unclassified=True,
    )
    _save(admin, "Other than small", effective_from=today + timedelta(days=5))
    assert ss.size_status(NAICS, today - timedelta(days=11)).status == SizeStatus.UNKNOWN
    assert ss.size_status(NAICS).status == SizeStatus.SMALL
    later = ss.size_status(NAICS, today + timedelta(days=5))
    assert later.status == SizeStatus.OTHER_THAN_SMALL
    assert later.evidence is not None and later.evidence.sha256 == first.evidence_sha256
    assert len(ss.history()) == 2


def test_evidence_file_uses_the_b15e_pattern(files: Path, settings: SettingsWrapper) -> None:
    """4C not-classified tick; clamd scan fail closed; SHA-256; read-only copy."""
    admin = _admin("sb-admin5")
    with pytest.raises(SettingRefused, match="not classified"):
        _save(admin, evidence_name="a.pdf", evidence_data=EVIDENCE)
    with pytest.raises(SettingRefused, match="malware scan"):
        _save(
            admin,
            evidence_name="a.pdf",
            evidence_data=b"SAMPLE " + b13a.EICAR,
            attested_unclassified=True,
        )
    with pytest.raises(SettingRefused, match="empty"):
        _save(admin, evidence_name="a.pdf", evidence_data=b"", attested_unclassified=True)
    settings.BIDSUITE_SCAN_ADDRESS = "127.0.0.1:1"
    with pytest.raises(SettingRefused) as refused:
        _save(admin, evidence_name="a.pdf", evidence_data=EVIDENCE, attested_unclassified=True)
    assert refused.value.status == 503 and not SizeStatusVersion.objects.exists()


def test_stored_evidence_is_hashed_and_read_only(files: Path) -> None:
    admin = _admin("sb-admin6")
    version = _save(
        admin, evidence_name="SAMPLE.pdf", evidence_data=EVIDENCE, attested_unclassified=True
    )
    digest = hashlib.sha256(EVIDENCE).hexdigest()
    assert version.evidence_sha256 == digest and version.evidence_size == len(EVIDENCE)
    stored = files / ss.SIZE_DIR / digest
    assert stored.read_bytes() == EVIDENCE and (os.stat(stored).st_mode & 0o777) == 0o440


def test_page_is_for_administrators_only(files: Path) -> None:
    """No second approval; Administrators only; applies when saved (plan Q9)."""
    plain, user_client = _signed_in("sb-user")
    assert user_client.get(PAGE).status_code == 403
    assert user_client.post(PAGE, {"naics_code": NAICS, "reason": "x"}).status_code == 403
    assert Client().get(PAGE).status_code == 302  # signed out -> sign-in
    with pytest.raises(SettingRefused) as refused:
        _save(plain)
    assert refused.value.status == 403
    _, admin_client = _signed_in("sb-admin7", Role.ADMINISTRATOR)
    assert "Size status by NAICS code" in admin_client.get("/administration/").content.decode()
    bad = {"naics_code": "", "effective_from": date.today().isoformat(), "reason": "SAMPLE"}
    assert admin_client.post(PAGE, bad).status_code == 400
    assert admin_client.post(PAGE, {**bad, "naics_code": NAICS, "reason": ""}).status_code == 400
    assert admin_client.post(PAGE, {**bad, "naics_code": "SAMPLE 1"}).status_code == 400
    assert not SizeStatusVersion.objects.exists()


def test_versions_never_changed_or_deleted_and_database_refuses_bad_rows(files: Path) -> None:
    admin = _admin("sb-admin8")
    version = _save(admin)
    with pytest.raises(CompanySettingChangeRefused):
        version.delete()
    version.status = SizeStatus.OTHER_THAN_SMALL
    with pytest.raises(CompanySettingChangeRefused):
        version.save()
    good: dict[str, object] = {
        "naics_code": NAICS,
        "status": "Small",
        "as_of_m": Marker.UNKNOWN,
        "effective_from": date.today(),
        "reason": "SAMPLE",
        "changed_by": "1",
    }
    bad_rows: list[dict[str, object]] = [
        {"reason": ""},
        {"naics_code": ""},
        {"status": "Medium"},
        {"applies": "Maybe"},
        {"size_standard": STANDARD, "citation": ""},
        {"size_standard": STANDARD, "citation": CITE, "applies": "Yes"},  # no checker
        {"evidence_name": "a.pdf"},  # evidence parts missing
    ]
    for change in bad_rows:
        with pytest.raises(IntegrityError), transaction.atomic():
            SizeStatusVersion.objects.create(**{**good, **change})
