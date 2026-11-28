"""B15b: Company settings -> Business units and Work types (design 1A, 4B, 4D.3). AT-G3.

SAMPLE accounts and SAMPLE units only.
"""

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from test_b11a_signin import _account, _full_sign_in

from app.core import companysettings as cs
from app.core.contracts import Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    BusinessUnit,
    BusinessUnitVersion,
    ChangeLog,
    CompanySettingChangeRefused,
    User,
    WorkType,
    WorkTypeSetting,
)

pytestmark = pytest.mark.django_db
UNITS = "/administration/company/business-units/"
WORK_TYPES = "/administration/company/work-types/"


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _add(client: Client, code: str, name: str, **extra: str) -> int:
    data = {"code": code, "name": name, "location": "SAMPLE City", "reason": "SAMPLE setup"}
    data.update(extra)
    return client.post(UNITS, data).status_code


def _logged(record_type: str, ids: list[str]) -> list[ChangeLog]:
    return list(ChangeLog.objects.filter(record_type=record_type, record_id__in=ids))


def test_at_g3_business_units_from_settings() -> None:
    """AT-G3: units, locations and Item ID prefixes entered in company settings appear in
    every business_unit list; a unit code not in company settings is refused."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    assert _add(client, "SAMPLE-A", "SAMPLE Unit A") == 302
    assert (
        _add(client, "SAMPLE-B", "SAMPLE Unit B", location="SAMPLE Town", item_id_prefix="SQ")
        == 302
    )

    assert cs.business_unit_choices() == [
        ("SAMPLE-A", "SAMPLE Unit A (SAMPLE-A)"),
        ("SAMPLE-B", "SAMPLE Unit B (SAMPLE-B)"),
    ]
    a, b = cs.business_units()
    assert (a.location, a.item_id_prefix) == ("SAMPLE City", cs.SERVICE_PREFIX)  # SVC default
    assert (b.location, b.item_id_prefix) == ("SAMPLE Town", "SQ")
    page = client.get(UNITS).content.decode()
    assert "SAMPLE Unit A" in page and "SAMPLE Town" in page and "SQ-" in page

    # A code not in company settings is refused, by the service and by the database.
    assert cs.require_business_unit("SAMPLE-A").name == "SAMPLE Unit A"
    with pytest.raises(cs.SettingRefused, match="not in company settings"):
        cs.require_business_unit("SAMPLE-X")
    with pytest.raises(IntegrityError), transaction.atomic():
        BusinessUnitVersion.objects.create(
            unit_id="SAMPLE-X",
            version=1,
            name="x",
            location="",
            item_id_prefix="SVC",
            changed_by=str(admin.pk),
            reason="SAMPLE",
        )
        connection.check_constraints()

    # An inactive unit leaves new lists and is refused for new records; it is never deleted.
    detail = f"{UNITS}SAMPLE-B/"
    change = {
        "name": "SAMPLE Unit B",
        "location": "SAMPLE Town",
        "item_id_prefix": "SQ",
        "reason": "SAMPLE unit closed",
    }
    assert client.post(detail, change).status_code == 302  # no "active" box = inactive
    assert [c for c, _ in cs.business_unit_choices()] == ["SAMPLE-A"]
    with pytest.raises(cs.SettingRefused, match="inactive"):
        cs.require_business_unit("SAMPLE-B")
    assert [v.active for v in cs.unit_history("SAMPLE-B")] == [False, True]
    with pytest.raises(CompanySettingChangeRefused):
        BusinessUnit.objects.get(code="SAMPLE-B").delete()


def test_business_unit_changes_are_versioned_and_logged() -> None:
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    assert _add(client, "SAMPLE-A", "SAMPLE Unit A") == 302
    detail = f"{UNITS}SAMPLE-A/"
    change = {
        "name": "SAMPLE Unit A",
        "location": "SAMPLE Port",
        "item_id_prefix": "SVC",
        "active": "yes",
        "reason": "SAMPLE move",
    }
    assert client.post(detail, change).status_code == 302
    v2, v1 = cs.unit_history("SAMPLE-A")
    assert (v1.version, v1.location, v1.superseded_at is not None) == (1, "SAMPLE City", True)
    assert (v2.version, v2.location, v2.superseded_at) == (2, "SAMPLE Port", None)
    assert "SAMPLE move" in client.get(detail).content.decode()

    # Every change is logged with the person and reason.
    rows = _logged("core.BusinessUnitVersion", [str(v1.pk), str(v2.pk)])
    assert {r.person for r in rows} == {str(admin.pk)}
    assert any(r.field == "location" and r.new == "SAMPLE Port" for r in rows)
    assert any(r.field == "superseded_at" for r in rows)
    assert {r.reason for r in rows} >= {"SAMPLE setup", "SAMPLE move"}
    assert _logged("core.BusinessUnit", ["SAMPLE-A"])

    # A version is never edited in place or deleted.
    v2.location = "SAMPLE Elsewhere"
    with pytest.raises(CompanySettingChangeRefused):
        v2.save()
    with pytest.raises(CompanySettingChangeRefused):
        v1.delete()


@pytest.mark.parametrize(
    ("data", "status"),
    [
        ({"code": "sample-a", "name": "x"}, 400),  # lower case
        ({"code": "SAMPLE-UNIT-TOO-LONG", "name": "x"}, 400),
        ({"code": "SAMPLE-A", "name": ""}, 400),
        ({"code": "SAMPLE-A", "name": "x", "item_id_prefix": "S-Q"}, 400),
        ({"code": "SAMPLE-A", "name": "x", "reason": ""}, 400),
    ],
)
def test_business_unit_entries_are_checked(data: dict[str, str], status: int) -> None:
    _, client = _signed_in("admin", Role.ADMINISTRATOR)
    assert _add(client, **data) == status
    assert not BusinessUnit.objects.exists()


def test_duplicate_and_unchanged_units_refused() -> None:
    _, client = _signed_in("admin", Role.ADMINISTRATOR)
    assert _add(client, "SAMPLE-A", "SAMPLE Unit A") == 302
    assert _add(client, "SAMPLE-A", "SAMPLE Unit A again") == 409
    same = {
        "name": "SAMPLE Unit A",
        "location": "SAMPLE City",
        "item_id_prefix": "SVC-",
        "active": "yes",
        "reason": "SAMPLE",
    }
    assert client.post(f"{UNITS}SAMPLE-A/", same).status_code == 400
    assert client.get(f"{UNITS}SAMPLE-Z/").status_code == 404


def test_work_type_switch_needs_administrator_and_leaves_audit_entry() -> None:
    """1A / AT-G2 Administrator part: both on at install; switching needs an Administrator
    and leaves an audit entry; the last work type on cannot be switched off."""
    assert cs.work_type_enabled(WorkType.CONSTRUCTION)
    assert cs.work_type_enabled(WorkType.SERVICE)
    assert all(not r.changed_by for r in WorkTypeSetting.objects.all())

    _, user_client = _signed_in("user")
    off = {"work_type": WorkType.SERVICE.value, "enabled": "no", "reason": "SAMPLE"}
    assert user_client.post(WORK_TYPES, off).status_code == 403
    assert cs.work_type_enabled(WorkType.SERVICE)

    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    assert client.post(WORK_TYPES, {**off, "reason": ""}).status_code == 400
    assert client.post(WORK_TYPES, off).status_code == 302
    assert not cs.work_type_enabled(WorkType.SERVICE)
    last = {"work_type": WorkType.CONSTRUCTION.value, "enabled": "no", "reason": "SAMPLE"}
    assert client.post(WORK_TYPES, last).status_code == 409
    on = {"work_type": WorkType.SERVICE.value, "enabled": "yes", "reason": "SAMPLE back on"}
    assert client.post(WORK_TYPES, on).status_code == 302
    assert cs.work_type_enabled(WorkType.SERVICE)

    events = AuditEvent.objects.filter(kind=AuditKind.ADMIN_ACTION, person=str(admin.pk))
    switched = [e.detail for e in events if e.detail.get("action") == "work type switched"]
    assert switched == [
        {"action": "work type switched", "work_type": "Service quotes", "enabled": False},
        {"action": "work type switched", "work_type": "Service quotes", "enabled": True},
    ]
    history = cs.work_type_history(WorkType.SERVICE)
    assert [(v.version, v.enabled) for v in history] == [(3, True), (2, False), (1, True)]
    rows = _logged("core.WorkTypeSetting", [str(v.pk) for v in history])
    assert {r.reason for r in rows if r.person} == {"SAMPLE", "SAMPLE back on"}
    page = client.get(WORK_TYPES).content.decode()
    assert "Install default (both on)" in page and "SAMPLE back on" in page


def test_pages_are_for_administrators_only() -> None:
    _, user_client = _signed_in("user")
    for url in (UNITS, f"{UNITS}SAMPLE-A/", WORK_TYPES):
        assert user_client.get(url).status_code == 403
        assert Client().get(url).status_code == 302  # signed out: to sign-in
    assert (
        user_client.post(UNITS, {"code": "SAMPLE-A", "name": "x", "reason": "x"}).status_code == 403
    )
    assert not BusinessUnit.objects.exists()
    with pytest.raises(cs.SettingRefused):
        cs.add_unit(User.objects.get(username="sample-user"), "SAMPLE-A", "x", "", "", "x")
