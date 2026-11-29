"""B15c4a: state licences and registration per business unit (design 4D.3, 4D.6, Appendix B).

SAMPLE accounts, SAMPLE units and SAMPLE values only. UEI and CAGE values are invented.
"""

from datetime import date

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from test_b11a_signin import _account, _full_sign_in

from app.core import companysettings as cs
from app.core import licences as lc
from app.core.companysettings import SettingRefused
from app.core.contracts import Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    ChangeLog,
    CompanyLicense,
    CompanySettingChangeRefused,
    LicenseVersion,
    RegistrationVersion,
    User,
)
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
LICENCES = "/administration/company/licences/"
REGISTRATION = "/administration/company/registration/"
D1, D2, D3 = date(2026, 1, 1), date(2026, 7, 1), date(2027, 1, 1)
DATES_UNKNOWN = {"sam_expires_m": Marker.UNKNOWN, "last_checked_m": Marker.UNKNOWN}


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _admin() -> User:
    user, _ = _account("admin", role=Role.ADMINISTRATOR)
    return user


def _unit(admin: User, code: str) -> None:
    cs.add_unit(admin, code, f"SAMPLE {code}", "SAMPLE City", "", "SAMPLE setup")


def test_licences_optional_none_recorded_unknown_eligibility() -> None:
    """4D.3 "Licenses ... Optional | None recorded = Unknown eligibility"; B.3 "state licences"
    stay Unknown, never a guess; blank parts read Unknown (plan Q1, Q2, Q4)."""
    admin = _admin()
    state = lc.licence_state(D1)
    assert state.eligibility_unknown and state.rows == []
    assert state.describe() == lc.UNKNOWN_ELIGIBILITY
    lc.save_licence(admin, None, D1, "SAMPLE State", "SAMPLE Plumbing", "", "", "", "SAMPLE")
    row = lc.licence_state(D1).rows[0]
    assert row.state == "SAMPLE State" and row.number is None and row.holder is None
    assert row.expires.marker is Marker.UNKNOWN and row.expired(D3) is None  # not expired
    assert not lc.licence_state(D1).eligibility_unknown
    assert "1 with expiry Unknown" in lc.licence_state(D1).describe()
    with pytest.raises(SettingRefused, match="at least one"):
        lc.save_licence(admin, None, D1, " ", "", "", "", "", "SAMPLE empty")
    with pytest.raises(SettingRefused, match="Expiry"):
        lc.save_licence(admin, None, D1, "SAMPLE State", "", "", "", "next year", "SAMPLE")
    with pytest.raises(SettingRefused, match="reason"):
        lc.save_licence(admin, None, D1, "SAMPLE State", "", "", "", "", " ")


def test_expired_licence_flagged_against_today_or_bid_date() -> None:
    """4D.3 "An expired license is flagged": expired = expiry before the day asked (today, or
    the bid date when a bid asks); each save is a new version of the same licence (Q3, Q4)."""
    admin = _admin()
    first = lc.save_licence(
        admin,
        None,
        D1,
        "SAMPLE State",
        "SAMPLE Mechanical",
        "SAMPLE-0001",
        "SAMPLE Holder LLC",
        "2026-06-30",
        "SAMPLE licence",
    )
    state = lc.licence_state(D1, on=date(2026, 6, 30))
    assert state.expired == [] and state.rows[0].expires.source_ref == lc.LICENCE_SOURCE
    bid_day = lc.licence_state(D1, on=date(2026, 7, 1))  # a bid dated after the expiry
    assert [r.license_id for r in bid_day.expired] == [first.license_id]
    assert "1 expired (flagged)" in bid_day.describe()
    renewed = lc.save_licence(
        admin,
        str(first.license_id),
        D2,
        "SAMPLE State",
        "SAMPLE Mechanical",
        "SAMPLE-0001",
        "SAMPLE Holder LLC",
        "2028-06-30",
        "SAMPLE renewal",
    )
    assert renewed.license_id == first.license_id and CompanyLicense.objects.count() == 1
    assert lc.licence_state(D2, on=D3).expired == []
    assert lc.licence_state(D1, on=D3).expired[0].version == first  # older version in effect
    with pytest.raises(SettingRefused) as missing:
        lc.save_licence(admin, "not-a-licence", D2, "SAMPLE State", "", "", "", "", "SAMPLE")
    assert missing.value.status == 404


def test_registration_per_unit_default_unknown() -> None:
    """4D.3 "Registration ... Optional | Unknown"; one row set per business unit (4D.6 primary
    key business_unit), a ForeignKey to core.BusinessUnit; blank = Unknown (plan Q5)."""
    admin = _admin()
    _unit(admin, "SAMPLE-A")
    _unit(admin, "SAMPLE-B")
    nothing = lc.registration_in_effect("SAMPLE-A", D1)
    assert nothing.version is None and nothing.legal_name is None and nothing.uei is None
    assert nothing.sam_expires.marker is Marker.UNKNOWN
    assert nothing.last_checked.marker is Marker.UNKNOWN
    lc.save_registration(
        admin,
        "SAMPLE-A",
        D1,
        "SAMPLE Legal Name Inc.",
        "SAMPLEUEI0001",
        "",
        "2027-03-31",
        "2026-01-02",
        "SAMPLE registration",
    )
    a = lc.registration_in_effect("SAMPLE-A", D2)
    assert a.legal_name == "SAMPLE Legal Name Inc." and a.cage is None
    assert a.last_checked.value == date(2026, 1, 2)
    assert a.last_checked.source_ref == lc.REGISTRATION_SOURCE
    assert a.sam_expired(D3) is False and a.sam_expired(date(2027, 4, 1)) is True
    assert lc.registration_in_effect("SAMPLE-B", D2).version is None  # per unit
    assert {r.unit for r in lc.registrations(D2)} == {"SAMPLE-A", "SAMPLE-B"}
    with pytest.raises(SettingRefused, match="not in company settings"):
        lc.save_registration(admin, "SAMPLE-X", D1, "", "", "", "", "", "SAMPLE")
    with pytest.raises(IntegrityError), transaction.atomic():
        RegistrationVersion.objects.create(
            unit_id="SAMPLE-X", effective_from=D1, reason="x", changed_by="1", **DATES_UNKNOWN
        )
        transaction.get_connection().check_constraints()


def test_last_checked_older_than_bid_date_requires_recheck() -> None:
    """4D.3 "Last checked date older than the bid date requires a re-check"; Unknown also
    needs one (recheck_needed for T12 checks 7-8, plan Q6)."""
    admin = _admin()
    _unit(admin, "SAMPLE-A")
    assert lc.recheck_needed("SAMPLE-A", D2)  # nothing saved = Unknown
    lc.save_registration(admin, "SAMPLE-A", D1, "SAMPLE Inc.", "", "", "", "", "SAMPLE")
    assert lc.recheck_needed("SAMPLE-A", D2, day=D1)  # last checked left blank = Unknown
    lc.save_registration(
        admin, "SAMPLE-A", D2, "SAMPLE Inc.", "", "", "", "2026-07-01", "SAMPLE checked"
    )
    assert not lc.recheck_needed("SAMPLE-A", date(2026, 7, 1), day=D2)  # same day: current
    assert lc.recheck_needed("SAMPLE-A", date(2026, 7, 2), day=D2)  # older than the bid date


def test_pages_administrators_only_units_from_settings_and_logged() -> None:
    """Administrators only; the unit list comes from business_unit_choices(); every change
    writes change-log rows (person, reason) and an "Administrator action" event (plan Q7)."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _, user_client = _signed_in("user")
    _unit(admin, "SAMPLE-A")
    for url in (LICENCES, REGISTRATION):
        assert user_client.get(url).status_code == 403
    assert lc.UNKNOWN_ELIGIBILITY in client.get(LICENCES).content.decode()
    licence = {
        "license_id": "",
        "effective_from": "2026-01-01",
        "state": "SAMPLE State",
        "license_type": "SAMPLE Plumbing",
        "number": "SAMPLE-0002",
        "holder": "",
        "expires": "2020-01-01",
        "reason": "SAMPLE licence",
    }
    assert user_client.post(LICENCES, licence).status_code == 403
    assert client.post(LICENCES, licence | {"effective_from": "soon"}).status_code == 400
    assert client.post(LICENCES, licence).status_code == 302
    saved = LicenseVersion.objects.get()
    assert saved.changed_by == str(admin.pk)
    assert ChangeLog.objects.filter(
        record_type="core.LicenseVersion", record_id=str(saved.pk), reason="SAMPLE licence"
    ).exists()
    assert AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION, detail__action="licence recorded"
    ).exists()
    page = client.get(LICENCES).content.decode()
    assert "<strong>Expired</strong>" in page and "SAMPLE-0002" in page and "Unknown" in page

    page = client.get(REGISTRATION).content.decode()
    assert "SAMPLE SAMPLE-A (SAMPLE-A)" in page and "Unknown" in page
    registration = {
        "unit": "SAMPLE-A",
        "effective_from": "2026-01-01",
        "legal_name": "SAMPLE Inc.",
        "uei": "",
        "cage": "SAMPLE1",
        "sam_expires": "",
        "last_checked": "2026-01-02",
        "reason": "SAMPLE registration",
    }
    assert client.post(REGISTRATION, registration | {"last_checked": "x"}).status_code == 400
    assert client.post(REGISTRATION, registration).status_code == 302
    reg = RegistrationVersion.objects.get()
    assert reg.unit_id == "SAMPLE-A"
    assert ChangeLog.objects.filter(
        record_type="core.RegistrationVersion", record_id=str(reg.pk), reason="SAMPLE registration"
    ).exists()
    assert AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION, detail__action="registration saved"
    ).exists()
    administration = client.get("/administration/").content.decode()
    assert LICENCES in administration and REGISTRATION in administration


def test_defaults_page_state_licences_row() -> None:
    """Appendix B B.3 "state licences": the Defaults page row reads Unknown eligibility until
    a licence is recorded, then shows the licence state and links to the page (plan Q8)."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    page = client.get("/administration/company/defaults/").content.decode()
    assert lc.UNKNOWN_ELIGIBILITY in page and LICENCES in page
    lc.save_licence(admin, None, D1, "SAMPLE State", "", "", "", "2020-01-01", "SAMPLE")
    page = client.get("/administration/company/defaults/").content.decode()
    assert "1 recorded, 1 expired (flagged)" in page


def test_licence_and_registration_rows_never_changed_or_deleted() -> None:
    admin = _admin()
    _unit(admin, "SAMPLE-A")
    version = lc.save_licence(admin, None, D1, "SAMPLE State", "", "", "", "", "SAMPLE")
    reg = lc.save_registration(admin, "SAMPLE-A", D1, "", "", "", "", "", "SAMPLE")
    for row in (version, version.license, reg):
        with pytest.raises(CompanySettingChangeRefused):
            row.save()
        with pytest.raises(CompanySettingChangeRefused):
            row.delete()
    with pytest.raises(SettingRefused) as refused:
        lc.save_registration(_account("user")[0], "SAMPLE-A", D1, "", "", "", "", "", "SAMPLE")
    assert refused.value.status == 403
    with pytest.raises(IntegrityError), transaction.atomic():
        LicenseVersion.objects.create(
            license=version.license,
            effective_from=D1,
            reason="x",
            changed_by="1",
            expires_m=Marker.UNKNOWN,
        )  # nothing entered at all
    with pytest.raises(IntegrityError), transaction.atomic():
        RegistrationVersion.objects.create(
            unit_id="SAMPLE-A", effective_from=D1, reason="", changed_by="1", **DATES_UNKNOWN
        )
