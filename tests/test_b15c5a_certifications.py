"""B15c5a: Company settings -> Socioeconomic certifications (design 4D.3 group (2), AT-SB1).

SAMPLE accounts, SAMPLE certifying bodies and SAMPLE numbers only.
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

from app.core import certifications as certs
from app.core.companysettings import SettingRefused
from app.core.contracts import Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    CertificationType,
    CertificationVersion,
    ChangeLog,
    CompanyCertification,
    CompanySettingChangeRefused,
    User,
)
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
PAGE = "/administration/company/certifications/"
BODY = "SAMPLE certifying body"
EVIDENCE = b"%PDF-1.4 SAMPLE certificate\n"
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


def _save(user: User, cert_type: str = "HUBZone", **extra: object) -> CertificationVersion:
    args: dict[str, object] = {
        "certification_id": None,
        "effective_from": timezone.localdate(),
        "cert_type": cert_type,
        "type_name": "",
        "certifying_body": BODY,
        "number": "SAMPLE-0001",
        "issued_text": "",
        "expires_text": "",
        "reason": "SAMPLE setup",
        **extra,
    }
    return certs.save_certification(user, **args)  # type: ignore[arg-type]


def test_at_sb1_certification_recorded_and_read_expired_fails(files: Path) -> None:
    """AT-SB1 (company-settings certification part): a certification can be recorded and read;
    an expired one fails. Nothing recorded = Unknown; the state is judged against today or a
    bid date passed in; every change is logged.
    """
    today = timezone.localdate()
    none = certs.certification_state()
    assert none.unknown and none.describe().startswith("Unknown")
    admin, client = _signed_in("cert-admin1", Role.ADMINISTRATOR)
    response = client.post(
        PAGE,
        {
            "effective_from": today.isoformat(),
            "cert_type": "8(a)",
            "certifying_body": BODY,
            "number": "SAMPLE-8A",
            "issued": (today - timedelta(days=400)).isoformat(),
            "expires": (today + timedelta(days=30)).isoformat(),
            "evidence": SimpleUploadedFile("SAMPLE-8a.pdf", EVIDENCE),
            "attest": "yes",
            "reason": "SAMPLE certificate received",
        },
    )
    assert response.status_code == 302
    state = certs.certification_state()
    assert not state.unknown and len(state.rows) == 1 and not state.failed
    row = state.rows[0]
    assert row.cert_type == CertificationType.EIGHT_A and row.number == "SAMPLE-8A"
    assert row.state() == certs.CertState.NOT_EXPIRED
    assert row.evidence is not None and row.evidence.path().read_bytes() == EVIDENCE
    assert row.expires.source_ref == certs.SOURCE
    # A bid date after the expiry: the certification fails for that bid; today it does not.
    bid_day = today + timedelta(days=31)
    on_bid = certs.certification_state(on=bid_day)
    assert on_bid.failed == on_bid.rows and row.state(bid_day) == certs.CertState.FAILED
    assert "1 expired (fails)" in on_bid.describe()
    # A new version whose expiry has passed fails today, and keeps the evidence.
    _save(
        admin,
        "8(a)",
        certification_id=str(row.certification_id),
        expires_text=(today - timedelta(days=1)).isoformat(),
        reason="SAMPLE expiry corrected",
    )
    now = certs.certification_state()
    assert len(now.rows) == 1 and now.failed == now.rows
    assert now.rows[0].evidence == row.evidence
    page = client.get(PAGE).content.decode()
    assert "Expired – fails" in page and "SAMPLE-8A" in page
    assert ChangeLog.objects.filter(record_type="core.CertificationVersion").exists()
    events = AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION,
        detail__action__in=["certification recorded", "certification changed"],
    )
    assert events.count() == 2


def test_type_is_one_of_the_4d3_values_and_blank_reads_unknown(files: Path) -> None:
    admin = _admin("cert-admin2")
    with pytest.raises(SettingRefused, match="Type: choose one of"):
        _save(admin, "DBE")  # DBE is a name under "State or local" (plan Q3)
    with pytest.raises(SettingRefused, match="State or local"):
        _save(admin, "HUBZone", type_name="SAMPLE name")
    local = _save(admin, "State or local", type_name="DBE")
    blank = _save(admin, "", certifying_body="", number="", issued_text="2026-01-02")
    rows = {r.version.version_id: r for r in certs.certifications()}
    assert rows[local.version_id].label() == "State or local: DBE"
    unknown = rows[blank.version_id]
    assert unknown.cert_type == CertificationType.UNKNOWN
    assert unknown.certifying_body is None and unknown.number is None  # None = Unknown
    assert str(unknown.issued.value) == "2026-01-02"
    with pytest.raises(SettingRefused, match="at least one"):
        _save(admin, "", certifying_body="", number="")


def test_expiry_unknown_is_unknown_not_failed(files: Path) -> None:
    """Plan Q5: a blank expiry is Unknown, never a guessed date; neither passed nor failed."""
    admin = _admin("cert-admin3")
    _save(admin, "SDVOSB")
    state = certs.certification_state(on=date(2099, 1, 1))
    row = state.rows[0]
    assert row.expires.value is None and row.expires.marker == Marker.UNKNOWN
    assert row.state() == certs.CertState.UNKNOWN and not row.failed()
    assert state.expiry_unknown == [row] and not state.failed
    with pytest.raises(SettingRefused, match="YYYY-MM-DD"):
        _save(admin, "SDVOSB", expires_text="next year")


def test_latest_version_on_or_before_a_day_is_in_effect(files: Path) -> None:
    admin = _admin("cert-admin4")
    today = timezone.localdate()
    first = _save(admin, "WOSB", effective_from=today - timedelta(days=10), number="SAMPLE-A")
    cid = str(first.certification_id)
    _save(admin, "WOSB", certification_id=cid, number="SAMPLE-B")
    _save(
        admin,
        "WOSB",
        certification_id=cid,
        number="SAMPLE-C",
        effective_from=today + timedelta(days=5),
    )
    assert [r.number for r in certs.certifications()] == ["SAMPLE-B"]
    assert [r.number for r in certs.certifications(today - timedelta(days=5))] == ["SAMPLE-A"]
    assert [r.number for r in certs.certifications(today + timedelta(days=6))] == ["SAMPLE-C"]
    assert certs.certifications(today - timedelta(days=11)) == []
    assert len(certs.history()) == 3
    with pytest.raises(SettingRefused) as missing:
        _save(admin, "WOSB", certification_id="00000000-0000-0000-0000-000000000000")
    assert missing.value.status == 404


def test_evidence_file_uses_the_b15e_pattern(files: Path, settings: SettingsWrapper) -> None:
    """4C not-classified tick; clamd scan fail closed; SHA-256; read-only copy."""
    admin = _admin("cert-admin5")
    with pytest.raises(SettingRefused, match="not classified"):
        _save(admin, evidence_name="a.pdf", evidence_data=EVIDENCE)
    with pytest.raises(SettingRefused, match="malware scan"):
        _save(
            admin,
            evidence_name="a.pdf",
            evidence_data=b"SAMPLE " + b13a.EICAR,
            attested_unclassified=True,
        )
    version = _save(
        admin, evidence_name="SAMPLE.pdf", evidence_data=EVIDENCE, attested_unclassified=True
    )
    digest = hashlib.sha256(EVIDENCE).hexdigest()
    assert version.evidence_sha256 == digest and version.evidence_size == len(EVIDENCE)
    stored = files / certs.CERT_DIR / digest
    assert stored.read_bytes() == EVIDENCE and (os.stat(stored).st_mode & 0o777) == 0o440
    settings.BIDSUITE_SCAN_ADDRESS = "127.0.0.1:1"
    with pytest.raises(SettingRefused) as refused:
        _save(
            admin, evidence_name="b.pdf", evidence_data=b"SAMPLE other", attested_unclassified=True
        )
    assert refused.value.status == 503 and CertificationVersion.objects.count() == 1
    assert CompanyCertification.objects.count() == 1  # the refused save left no record


def test_page_is_for_administrators_only(files: Path) -> None:
    """No second approval; Administrators only; applies when saved (plan Q8)."""
    plain, user_client = _signed_in("cert-user")
    assert user_client.get(PAGE).status_code == 403
    assert user_client.post(PAGE, {"cert_type": "8(a)", "reason": "x"}).status_code == 403
    assert Client().get(PAGE).status_code == 302  # signed out -> sign-in
    with pytest.raises(SettingRefused) as refused:
        _save(plain)
    assert refused.value.status == 403
    _, admin_client = _signed_in("cert-admin6", Role.ADMINISTRATOR)
    assert "Socioeconomic certifications" in admin_client.get("/administration/").content.decode()
    assert "No certification recorded (Unknown)" in admin_client.get(PAGE).content.decode()
    bad = {"cert_type": "8(a)", "effective_from": date.today().isoformat(), "reason": ""}
    assert admin_client.post(PAGE, bad).status_code == 400
    assert (
        admin_client.post(PAGE, {**bad, "reason": "SAMPLE", "cert_type": "MBE"}).status_code == 400
    )
    assert (
        admin_client.post(PAGE, {**bad, "reason": "SAMPLE", "effective_from": "x"}).status_code
        == 400
    )
    assert not CertificationVersion.objects.exists()


def test_versions_never_changed_or_deleted_and_database_refuses_bad_rows(files: Path) -> None:
    admin = _admin("cert-admin7")
    version = _save(admin)
    with pytest.raises(CompanySettingChangeRefused):
        version.delete()
    version.number = "SAMPLE-X"
    with pytest.raises(CompanySettingChangeRefused):
        version.save()
    with pytest.raises(CompanySettingChangeRefused):
        version.certification.delete()
    good: dict[str, object] = {
        "certification": version.certification,
        "cert_type": "HUBZone",
        "issued_m": Marker.UNKNOWN,
        "expires_m": Marker.UNKNOWN,
        "effective_from": date.today(),
        "reason": "SAMPLE",
        "changed_by": "1",
    }
    bad_rows: list[dict[str, object]] = [
        {"reason": ""},
        {"changed_by": ""},
        {"cert_type": "DBE"},
        {"cert_type": "Unknown"},  # nothing entered at all
        {"evidence_name": "a.pdf"},  # evidence parts missing
    ]
    for change in bad_rows:
        with pytest.raises(IntegrityError), transaction.atomic():
            CertificationVersion.objects.create(**{**good, **change})
    with pytest.raises(IntegrityError), transaction.atomic():
        CompanyCertification.objects.create(created_by="")
