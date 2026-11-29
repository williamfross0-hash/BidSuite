"""B15c5b: Company settings -> CMMC detail per business unit (design 4D.3 group (3), 4D.4 E).

AT-CY1 company-side part. SAMPLE accounts, SAMPLE units, SAMPLE identifiers and SAMPLE
citations only; no real CMMC identifier, regulation reading or interval is asserted.
"""

from datetime import date, timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.utils import timezone
from test_b11a_signin import _account, _full_sign_in

from app.core import cmmc
from app.core import companysettings as cs
from app.core.companysettings import SettingRefused
from app.core.contracts import Role
from app.core.models import (
    Applies,
    AuditEvent,
    AuditKind,
    ChangeLog,
    CmmcLevel,
    CmmcStatusKind,
    CmmcVersion,
    CompanySettingChangeRefused,
    User,
)
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
PAGE = "/administration/company/cmmc/"
CITATION = "SAMPLE citation 1.2.3"


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _admin(name: str, *units: str) -> User:
    admin = _account(name, role=Role.ADMINISTRATOR, totp=False)[0]
    for code in units:
        cs.add_unit(admin, code, f"SAMPLE {code}", "SAMPLE City", "", "SAMPLE setup")
    return admin


def _save(user: User, unit: str = "SAMPLE-A", **extra: object) -> CmmcVersion:
    args: dict[str, object] = {
        "unit": unit,
        "effective_from": timezone.localdate(),
        "status_kind": "Final",
        "level": "Level 2 (Self)",
        "identifiers": "SAMPLE-ID-1",
        "status_date_text": "",
        "expires_text": "",
        "last_affirmed_text": "",
        "close_by_text": "",
        "reason": "SAMPLE setup",
        **extra,
    }
    return cmmc.save_cmmc(user, **args)  # type: ignore[arg-type]


def test_cmmc_detail_per_unit_recorded_and_read_unknown_when_none() -> None:
    """Done when: one row set per business unit from business_unit_choices(); nothing recorded
    = Unknown; the page saves a version that reads back; every change is logged.
    """
    _admin("cmmc-setup1", "SAMPLE-A", "SAMPLE-B")
    none = cmmc.cmmc_status("SAMPLE-A")
    assert not none.recorded and none.status_kind == CmmcStatusKind.UNKNOWN
    assert none.level == CmmcLevel.UNKNOWN and none.status_lapsed() is None
    assert none.affirmation_lapsed() is None and "status type" in none.unknown_parts
    assert none.describe().startswith("SAMPLE-A: Unknown")
    admin, client = _signed_in("cmmc-admin1", Role.ADMINISTRATOR)
    page = client.get(PAGE)
    assert page.status_code == 200
    assert b"SAMPLE-A" in page.content and b"SAMPLE-B" in page.content
    today = timezone.localdate()
    response = client.post(
        PAGE,
        {
            "unit": "SAMPLE-B",
            "effective_from": today.isoformat(),
            "status_kind": "Conditional",
            "level": "Level 2 (C3PAO)",
            "identifiers": "SAMPLE-ID-1\n\n  SAMPLE-ID-2 \nSAMPLE-ID-1",
            "status_date": (today - timedelta(days=30)).isoformat(),
            "expires": (today + timedelta(days=300)).isoformat(),
            "last_affirmed": (today - timedelta(days=30)).isoformat(),
            "close_by": (today + timedelta(days=100)).isoformat(),
            "reason": "SAMPLE record",
        },
    )
    assert response.status_code == 302, response.content
    b = cmmc.cmmc_status("SAMPLE-B")
    assert b.recorded and b.status_kind == CmmcStatusKind.CONDITIONAL
    assert b.level == CmmcLevel.LEVEL_2_C3PAO
    assert b.identifiers == ("SAMPLE-ID-1", "SAMPLE-ID-2")
    assert b.status_lapsed() is False and b.expires.source_ref == cmmc.SOURCE
    assert b.unknown_parts == ("affirmation interval",)  # no interval entered
    assert not cmmc.cmmc_status("SAMPLE-A").recorded  # the other unit stays Unknown
    rows = ChangeLog.objects.filter(record_type="core.CmmcVersion")
    assert rows.exists() and {r.reason for r in rows} == {"SAMPLE record"}
    assert {r.person for r in rows} == {str(admin.pk)}
    assert AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION, detail__action="CMMC detail saved", detail__unit="SAMPLE-B"
    ).exists()
    refused = client.post(
        PAGE,
        {
            "unit": "SAMPLE-X",
            "effective_from": today.isoformat(),
            "level": "Level 1 (Self)",
            "reason": "SAMPLE",
        },
    )
    assert refused.status_code == 400 and b"not in company settings" in refused.content


def test_status_type_and_level_are_4d4e_values_blank_reads_unknown() -> None:
    admin = _admin("cmmc-admin2", "SAMPLE-A")
    for bad in ({"level": "Level 2"}, {"status_kind": "Provisional"}):
        with pytest.raises(SettingRefused):
            _save(admin, **bad)
    with pytest.raises(SettingRefused, match="Final status has no open-items"):
        _save(admin, close_by_text="2027-01-01")
    with pytest.raises(SettingRefused, match="at least one"):
        _save(admin, status_kind="", level="", identifiers="  \n")
    with pytest.raises(SettingRefused, match="YYYY-MM-DD"):
        _save(admin, expires_text="next year")
    _save(admin)
    row = cmmc.cmmc_status("SAMPLE-A")
    assert (
        row.close_by.marker == Marker.NOT_APPLICABLE
        and cmmc.shown(row.close_by) == "Not applicable"
    )
    assert "open-items close date" not in row.unknown_parts
    _save(admin, status_kind="", level="", identifiers="SAMPLE-ID-9")
    blank = cmmc.cmmc_status("SAMPLE-A")
    assert blank.status_kind == CmmcStatusKind.UNKNOWN and blank.level == CmmcLevel.UNKNOWN
    assert blank.expires.marker == Marker.UNKNOWN and blank.expires.value is None
    assert {"status type", "level and assessor type", "expiry date"} <= set(blank.unknown_parts)
    assert blank.status_lapsed() is None


def test_affirmation_interval_is_text_with_citation_not_verified_until_applies() -> None:
    admin = _admin("cmmc-admin3", "SAMPLE-A")
    today = timezone.localdate()
    with pytest.raises(SettingRefused, match="citation"):
        _save(admin, interval="365")
    with pytest.raises(SettingRefused, match="before recording"):
        _save(admin, applies="Yes")
    affirmed = (today - timedelta(days=400)).isoformat()
    _save(admin, interval="365", interval_citation=CITATION, last_affirmed_text=affirmed)
    pending = cmmc.cmmc_status("SAMPLE-A")
    assert pending.interval is not None and pending.interval.applies == Applies.NOT_VERIFIED
    assert pending.interval.citation == CITATION and pending.interval.checked_by is None
    assert pending.affirmation_lapsed() is None and "affirmation interval" in pending.unknown_parts
    version = _save(
        admin,
        interval="365",
        interval_citation=CITATION,
        applies="Yes",
        last_affirmed_text=affirmed,
    )
    assert version.checked_by == str(admin.pk) and version.checked_date == today
    verified = cmmc.cmmc_status("SAMPLE-A")
    assert (
        verified.affirmation_lapsed() is True
        and "affirmation interval" not in verified.unknown_parts
    )
    _save(
        admin,
        interval="annually",
        interval_citation=CITATION,
        applies="Yes",
        last_affirmed_text=affirmed,
    )
    words = cmmc.cmmc_status("SAMPLE-A")
    assert words.affirmation_lapsed() is None  # not a verified number of days: Unknown
    assert words.interval is not None and words.interval.days().marker == Marker.UNKNOWN


def test_lapse_judged_against_today_or_a_bid_date() -> None:
    admin = _admin("cmmc-admin4", "SAMPLE-A")
    today = timezone.localdate()
    expires = today + timedelta(days=10)
    _save(
        admin,
        expires_text=expires.isoformat(),
        last_affirmed_text=today.isoformat(),
        interval="30",
        interval_citation=CITATION,
        applies="Yes",
    )
    assert cmmc.cmmc_status("SAMPLE-A").status_lapsed() is False
    assert cmmc.cmmc_status("SAMPLE-A", on=expires).status_lapsed() is False  # due day in time
    later = cmmc.cmmc_status("SAMPLE-A", on=expires + timedelta(days=1))
    assert later.status_lapsed() is True
    assert cmmc.cmmc_status("SAMPLE-A", on=today + timedelta(days=30)).affirmation_lapsed() is False
    assert cmmc.cmmc_status("SAMPLE-A", on=today + timedelta(days=31)).affirmation_lapsed() is True
    close = today + timedelta(days=5)
    _save(
        admin,
        status_kind="Conditional",
        expires_text=(today + timedelta(days=300)).isoformat(),
        close_by_text=close.isoformat(),
    )
    conditional = cmmc.cmmc_status("SAMPLE-A", on=close + timedelta(days=1))
    assert conditional.status_lapsed() is True  # open items past their close date
    _save(admin, status_kind="Conditional", expires_text=(today + timedelta(days=300)).isoformat())
    assert cmmc.cmmc_status("SAMPLE-A").status_lapsed() is None  # close date Unknown


def test_at_cy1_level_order_and_check9_company_side() -> None:
    """AT-CY1 (company side): Level 2 (C3PAO) required fails against a recorded Level 2 (Self);
    a lapsed affirmation fails. The release check itself and the subcontractor part are the
    Bid and purchasing blocks'.
    """
    assert [lv.value for lv in cmmc.LEVEL_ORDER] == [
        "Level 1 (Self)",
        "Level 2 (Self)",
        "Level 2 (C3PAO)",
        "Level 3 (DIBCAC)",
    ]
    assert cmmc.meets("Level 2 (Self)", "Level 2 (C3PAO)") is False
    assert cmmc.meets("Level 2 (C3PAO)", "Level 2 (Self)") is True
    assert cmmc.meets("Level 3 (DIBCAC)", "Level 1 (Self)") is True
    assert cmmc.meets("Unknown", "Level 1 (Self)") is None
    assert cmmc.meets("Unknown", "None") is True
    assert cmmc.meets("Level 3 (DIBCAC)", "Not verified") is None
    with pytest.raises(ValueError):
        cmmc.meets("Level 2 (Self)", "Level 2")
    admin = _admin("cmmc-admin5", "SAMPLE-A")
    today = timezone.localdate()
    good = {
        "status_date_text": (today - timedelta(days=10)).isoformat(),
        "expires_text": (today + timedelta(days=300)).isoformat(),
        "last_affirmed_text": (today - timedelta(days=10)).isoformat(),
        "interval": "365",
        "interval_citation": CITATION,
        "applies": "Yes",
    }
    _save(admin, **good)
    unit = cmmc.cmmc_status("SAMPLE-A")
    assert unit.check9_failures("Level 2 (Self)") == [] and unit.check9_failures("None") == []
    assert unit.check9_failures("Level 2 (C3PAO)") == [
        "recorded Level 2 (Self) does not meet the required Level 2 (C3PAO)"
    ]
    assert unit.check9_failures("Not verified")
    _save(admin, **{**good, "last_affirmed_text": (today - timedelta(days=400)).isoformat()})
    lapsed = cmmc.cmmc_status("SAMPLE-A")
    assert lapsed.check9_failures("Level 2 (Self)") == ["the affirmation has lapsed"]
    nothing = cmmc.cmmc_status("SAMPLE-A", day=today - timedelta(days=1))
    assert not nothing.recorded and nothing.check9_failures("Level 1 (Self)")


def test_latest_version_on_or_before_a_day_is_in_effect() -> None:
    admin = _admin("cmmc-admin6", "SAMPLE-A")
    today = timezone.localdate()
    _save(admin, effective_from=today - timedelta(days=20), level="Level 1 (Self)")
    _save(admin, effective_from=today + timedelta(days=20), level="Level 3 (DIBCAC)")
    assert cmmc.cmmc_status("SAMPLE-A").level == CmmcLevel.LEVEL_1_SELF
    assert cmmc.cmmc_status("SAMPLE-A", day=today + timedelta(days=20)).level == (
        CmmcLevel.LEVEL_3_DIBCAC
    )
    assert not cmmc.cmmc_status("SAMPLE-A", day=today - timedelta(days=21)).recorded
    assert len(cmmc.history()) == 2


def test_page_is_for_administrators_only() -> None:
    _admin("cmmc-setup7", "SAMPLE-A")
    user, client = _signed_in("cmmc-user7")
    assert client.get(PAGE).status_code == 403
    assert client.post(PAGE, {"unit": "SAMPLE-A", "reason": "SAMPLE"}).status_code == 403
    with pytest.raises(SettingRefused):
        _save(user)
    admin = _admin("cmmc-admin7")
    with pytest.raises(SettingRefused, match="reason"):
        _save(admin, reason="  ")
    assert not CmmcVersion.objects.exists()
    admin_client = _signed_in("cmmc-admin7b", Role.ADMINISTRATOR)[1]
    assert b"/administration/company/cmmc/" in admin_client.get("/administration/").content


def test_versions_never_changed_or_deleted_and_database_refuses_bad_rows() -> None:
    admin = _admin("cmmc-admin8", "SAMPLE-A")
    version = _save(admin)
    with pytest.raises(CompanySettingChangeRefused):
        version.delete()
    version.level = "Level 3 (DIBCAC)"
    with pytest.raises(CompanySettingChangeRefused):
        version.save()
    good: dict[str, object] = {
        "unit_id": "SAMPLE-A",
        "status_kind": "Conditional",
        "level": "Level 1 (Self)",
        "status_date_m": Marker.UNKNOWN,
        "expires_m": Marker.UNKNOWN,
        "last_affirmed_m": Marker.UNKNOWN,
        "close_by_m": Marker.UNKNOWN,
        "effective_from": date.today(),
        "reason": "SAMPLE",
        "changed_by": "1",
    }
    CmmcVersion.objects.create(**good)
    bad_rows: list[dict[str, object]] = [
        {"reason": ""},
        {"changed_by": ""},
        {"status_kind": "Provisional"},
        {"level": "Level 2"},
        {"applies": "Maybe"},
        {"interval": "365"},  # no citation
        {"interval": "365", "interval_citation": CITATION, "applies": "Yes"},  # no checker
        {"status_kind": "Final"},  # Final needs close_by Not applicable
        {"close_by_m": Marker.NOT_APPLICABLE, "close_by_reason": "SAMPLE"},  # only on Final
        {"status_kind": "Unknown", "level": "Unknown"},  # nothing entered
        {"expires_m": "Bad marker"},
    ]
    for change in bad_rows:
        with pytest.raises(IntegrityError), transaction.atomic():
            CmmcVersion.objects.create(**{**good, **change})
    with pytest.raises(IntegrityError), transaction.atomic():
        CmmcVersion.objects.create(**{**good, "unit_id": "SAMPLE-NONE"})
        connection.check_constraints()
