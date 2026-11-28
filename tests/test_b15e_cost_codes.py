"""B15e: Company settings -> Cost-code system (design 4B, 4D.3, 6.2, 11.5 item 12).

SAMPLE accounts and SAMPLE cost codes only; no CSI MasterFormat numbers or titles.
"""

import os
from pathlib import Path

import pytest
import test_b13a_upload as b13a
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import Client
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b11a_signin import _account, _full_sign_in

from app.core import costcodes
from app.core.companysettings import SettingRefused
from app.core.contracts import Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    ChangeLog,
    CompanySettingChangeRefused,
    CostCode,
    CostCodeList,
    CostCodeSystem,
    CostCodeSystemVersion,
    User,
)

pytestmark = pytest.mark.django_db
PAGE = "/administration/company/cost-codes/"
SAMPLE_CSV = b"code,title\nSAMPLE-01,SAMPLE General\nsample 02 , SAMPLE Piping\n"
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


def _post(client: Client, system: str, data: bytes | None = None, **extra: str) -> int:
    form: dict[str, object] = {"system": system, "reason": "SAMPLE setup", **extra}
    if data is not None:
        form["file"] = SimpleUploadedFile("SAMPLE-codes.csv", data, content_type="text/csv")
    return client.post(PAGE, form).status_code


def test_cost_code_system_choose_upload_versioned_logged(files: Path) -> None:
    """Done when: until a choice is saved the system reads "CSI divisions, marked assumed"
    with no list; an Administrator chooses CSI MasterFormat or uploads a company list; the
    setting is versioned (effective_from) and every change is logged."""
    admin, client = _signed_in("cc-admin", Role.ADMINISTRATOR)
    state = costcodes.cost_code_system()
    assert state.assumed and state.code_list is None and costcodes.cost_codes() == []
    assert state.describe() == "CSI divisions, marked assumed – no code list loaded"
    assert "CSI divisions, marked assumed" in client.get(PAGE).content.decode()
    with pytest.raises(SettingRefused, match="no cost-code system is saved"):
        costcodes.require_cost_code_system()

    assert _post(client, CostCodeSystem.MASTERFORMAT) == 302
    v1 = costcodes.require_cost_code_system()
    assert v1.system == CostCodeSystem.MASTERFORMAT and v1.code_list is None
    assert "licence required (11.5 item 12)" in v1.describe()

    assert _post(client, CostCodeSystem.COMPANY, SAMPLE_CSV, attest="yes") == 302
    v2 = costcodes.cost_code_system()
    assert v2.system == CostCodeSystem.COMPANY and v2.code_list is not None
    assert [(c.code, c.title) for c in costcodes.cost_codes()] == [
        ("SAMPLE-01", "SAMPLE General"),
        ("SAMPLE 02", "SAMPLE Piping"),
    ]
    assert costcodes.require_cost_code(" sample  02").title == "SAMPLE Piping"
    with pytest.raises(SettingRefused, match="not in the company list"):
        costcodes.require_cost_code("SAMPLE-99")

    # Versioned: v1 superseded when v2 took effect; the earlier moment still reads v1.
    first, second = CostCodeSystemVersion.objects.order_by("version")
    assert first.superseded_at == second.effective_from and second.superseded_at is None
    assert costcodes.cost_code_system(first.effective_from).system == CostCodeSystem.MASTERFORMAT
    # The file is kept read-only under its hash.
    stored = files / costcodes.COSTCODE_DIR / v2.code_list.sha256
    assert stored.read_bytes() == SAMPLE_CSV and (os.stat(stored).st_mode & 0o777) == 0o440

    # Logged: change-log rows with person and reason, and an Administrator action each time.
    rows = ChangeLog.objects.filter(
        record_type="core.CostCodeSystemVersion", record_id__in=[first.pk, second.pk]
    )
    assert rows.exists() and {(r.person, r.reason) for r in rows} == {
        (str(admin.pk), "SAMPLE setup")
    }
    assert ChangeLog.objects.filter(record_type="core.CostCode").count() >= 2
    events = AuditEvent.objects.filter(kind=AuditKind.ADMIN_ACTION, person=str(admin.pk))
    assert [e.detail.get("system") for e in events.order_by("at")] == [
        CostCodeSystem.MASTERFORMAT,
        CostCodeSystem.COMPANY,
    ]
    page = client.get(PAGE).content.decode()
    assert "SAMPLE Piping" in page and "SAMPLE-codes.csv" in page
    assert "Company list" in client.get("/administration/company/defaults/").content.decode()


def test_codes_in_a_list_are_unique(files: Path) -> None:
    """4D.3 validation "Unique codes": a repeat after trimming and upper-casing refuses the
    whole file, with line numbers; nothing is loaded. The database refuses one too."""
    _, client = _signed_in("cc-admin2", Role.ADMINISTRATOR)
    dup = b"code,title\nSAMPLE-01,SAMPLE A\nsample-01 ,SAMPLE B\n"
    assert _post(client, CostCodeSystem.COMPANY, dup, attest="yes") == 400
    assert (
        "line 3: code SAMPLE-01 repeats line 2"
        in client.post(
            PAGE,
            {
                "system": CostCodeSystem.COMPANY,
                "reason": "SAMPLE",
                "attest": "yes",
                "file": SimpleUploadedFile("d.csv", dup),
            },
        ).content.decode()
    )
    assert not CostCodeList.objects.exists() and costcodes.cost_code_system().assumed
    _post(client, CostCodeSystem.COMPANY, SAMPLE_CSV, attest="yes")
    code_list = CostCodeList.objects.get()
    with pytest.raises(IntegrityError), transaction.atomic():
        CostCode.objects.create(code_list=code_list, line=9, code="SAMPLE-01", title="SAMPLE")


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"number,name\nA,B\n", 'header "code,title"'),
        (b"code,title\nSAMPLE/01,SAMPLE\n", "line 2: code must be"),
        (b"code,title\nSAMPLE-01,\n", "line 2: title is empty"),
        (b"code,title\nSAMPLE-01,SAMPLE,extra\n", "exactly two columns"),
        (b"code,title\n", "no codes"),
        (b"\xff\xfe", "not UTF-8"),
    ],
)
def test_parse_list_refuses_bad_files(data: bytes, message: str) -> None:
    with pytest.raises(SettingRefused, match=message):
        costcodes.parse_list(data)


def test_parse_list_size_limit_and_bom() -> None:
    assert costcodes.parse_list(b"\xef\xbb\xbf" + SAMPLE_CSV)[0][1] == "SAMPLE-01"
    with pytest.raises(SettingRefused, match="larger than"):
        costcodes.parse_list(b"code,title\n" + b"x" * costcodes.MAX_BYTES)


def test_upload_needs_attestation_licence_and_clean_scan(files: Path) -> None:
    """4C: not-classified tick; 11.5 item 12: MasterFormat list needs the licence tick;
    a malware hit or no scanner refuses the file (fail closed)."""
    admin, _ = _account("cc-admin3", role=Role.ADMINISTRATOR, totp=False)
    with pytest.raises(SettingRefused, match="not classified"):
        costcodes.upload_list(
            admin,
            CostCodeSystem.COMPANY,
            "a.csv",
            SAMPLE_CSV,
            "SAMPLE",
            attested_unclassified=False,
        )
    with pytest.raises(SettingRefused, match="MasterFormat licence"):
        costcodes.upload_list(
            admin,
            CostCodeSystem.MASTERFORMAT,
            "a.csv",
            SAMPLE_CSV,
            "SAMPLE",
            attested_unclassified=True,
        )
    infected = b"code,title\nSAMPLE-01," + b13a.EICAR + b"\n"
    with pytest.raises(SettingRefused, match="malware scan"):
        costcodes.upload_list(
            admin, CostCodeSystem.COMPANY, "a.csv", infected, "SAMPLE", attested_unclassified=True
        )
    with pytest.raises(SettingRefused, match="a change needs a reason"):
        costcodes.choose_masterformat(admin, "  ")
    assert not CostCodeList.objects.exists()

    licensed = costcodes.upload_list(
        admin,
        CostCodeSystem.MASTERFORMAT,
        "SAMPLE-licensed.csv",
        SAMPLE_CSV,
        "SAMPLE",
        attested_unclassified=True,
        licence_attested=True,
    )
    assert licensed.code_list is not None and licensed.code_list.licence_attested


def test_scanner_unavailable_refuses(files: Path, settings: SettingsWrapper) -> None:
    settings.BIDSUITE_SCAN_ADDRESS = "127.0.0.1:1"
    admin, _ = _account("cc-admin4", role=Role.ADMINISTRATOR, totp=False)
    with pytest.raises(SettingRefused) as refused:
        costcodes.upload_list(
            admin, CostCodeSystem.COMPANY, "a.csv", SAMPLE_CSV, "SAMPLE", attested_unclassified=True
        )
    assert refused.value.status == 503 and not CostCodeList.objects.exists()


def test_page_is_for_administrators_only(files: Path) -> None:
    _, user_client = _signed_in("cc-user")
    assert user_client.get(PAGE).status_code == 403
    assert _post(user_client, CostCodeSystem.MASTERFORMAT) == 403
    assert Client().get(PAGE).status_code == 302  # signed out -> sign-in
    _, admin_client = _signed_in("cc-admin5", Role.ADMINISTRATOR)
    assert "Cost-code system" in admin_client.get("/administration/").content.decode()
    assert _post(admin_client, CostCodeSystem.COMPANY) == 400  # a company list needs a file
    assert _post(admin_client, "SAMPLE") == 400
    assert not CostCodeSystemVersion.objects.exists()


def test_versions_lists_and_codes_are_never_changed_or_deleted(files: Path) -> None:
    admin, _ = _account("cc-admin6", role=Role.ADMINISTRATOR, totp=False)
    version = costcodes.upload_list(
        admin, CostCodeSystem.COMPANY, "a.csv", SAMPLE_CSV, "SAMPLE", attested_unclassified=True
    )
    assert version.code_list is not None
    code = version.code_list.codes.first()
    assert code is not None
    for row in (version, version.code_list, code):
        with pytest.raises(CompanySettingChangeRefused):
            row.delete()
    version.reason = "changed"
    code.title = "changed"
    for row in (version, version.code_list, code):
        with pytest.raises(CompanySettingChangeRefused):
            row.save()


def test_database_refuses_bad_versions(files: Path) -> None:
    """A company-list version without a list, a missing reason, and a MasterFormat list
    without the licence tick are refused by the database."""
    with pytest.raises(IntegrityError), transaction.atomic():
        CostCodeSystemVersion.objects.create(
            version=1, system=CostCodeSystem.COMPANY, changed_by="1", reason="SAMPLE"
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        CostCodeSystemVersion.objects.create(
            version=1, system=CostCodeSystem.MASTERFORMAT, changed_by="1", reason=""
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        CostCodeList.objects.create(
            system=CostCodeSystem.MASTERFORMAT,
            name="a",
            sha256="0" * 64,
            size=1,
            code_count=1,
            uploaded_by="1",
        )
