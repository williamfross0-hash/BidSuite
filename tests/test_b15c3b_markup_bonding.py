"""B15c3b: standard markup bases and bonding (design 4D.3, 7.4b Lists, Appendix B B.3).

SAMPLE accounts, SAMPLE units and SAMPLE values only.
"""

from datetime import date
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from test_b11a_signin import _account, _full_sign_in

from app.core import companysettings as cs
from app.core import markupbonding as mb
from app.core.companysettings import SettingRefused
from app.core.contracts import Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    BondingVersion,
    ChangeLog,
    CompanySettingChangeRefused,
    MarkupBase,
    User,
)
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
MARKUPS = "/administration/company/markup-bases/"
BONDING = "/administration/company/bonding/"
D1, D2, D3 = date(2026, 1, 1), date(2026, 7, 1), date(2027, 1, 1)
# Valid Tracked columns, so only the rule under test fails.
RATE_UNKNOWN = {"rate_m": Marker.UNKNOWN}
BOND_UNKNOWN = {"single_capacity_m": Marker.UNKNOWN, "aggregate_capacity_m": Marker.UNKNOWN}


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


def test_markup_basis_from_lists_column_m() -> None:
    """4D.3 "Basis from Lists M": only Fixed, % of Cost and Per Duration; a rate needs a basis;
    categories are the Lists L names Overhead, Fee and Insurance (plan Q2, Q3, Q5)."""
    admin = _admin()
    assert mb.BASES == ("Fixed", "% of Cost", "Per Duration")  # 7.4b Lists M, exactly
    assert mb.CATEGORIES == ("Overhead", "Fee", "Insurance")  # 7.4b Lists L names
    for basis in mb.BASES:
        mb.save_markup(admin, "Fee", None, D1, basis, "10", "SAMPLE")
    with pytest.raises(SettingRefused, match="Lists"):
        mb.save_markup(admin, "Fee", None, D1, "Markup on Cost", "10", "SAMPLE")  # Lists N
    with pytest.raises(SettingRefused, match="basis"):
        mb.save_markup(admin, "Fee", None, D1, "", "10", "SAMPLE")
    with pytest.raises(SettingRefused) as refused:
        mb.save_markup(admin, "Contingency", None, D1, "Fixed", "10", "SAMPLE")  # T6, not 4D.3
    assert refused.value.status == 404
    with pytest.raises(IntegrityError), transaction.atomic():  # the CHECK, not only the service
        MarkupBase.objects.create(
            category="Fee",
            basis="Lump",
            effective_from=D1,
            reason="x",
            changed_by="1",
            **RATE_UNKNOWN,
        )


def test_markup_rates_percent_fraction_and_dollars() -> None:
    """% of Cost entered as a percent, stored as a fraction 0 to 1; Fixed and Per Duration in
    dollars; never negative; an entered 0 is Known zero with the reason (plan Q4)."""
    admin = _admin()
    mb.save_markup(admin, "Overhead", None, D1, "% of Cost", "12.5", "SAMPLE")
    overhead = mb.markup_in_effect("Overhead", None, D1)
    assert overhead.basis == "% of Cost" and overhead.rate.value == Decimal("0.125")
    assert overhead.rate.source_ref == mb.MARKUP_SOURCE and overhead.rate.as_of == D1
    mb.save_markup(admin, "Insurance", None, D1, "Per Duration", "$1,250.50", "SAMPLE")
    assert mb.markup_in_effect("Insurance", None, D1).rate.value == Decimal("1250.50")
    mb.save_markup(admin, "Fee", None, D1, "Fixed", "0", "SAMPLE no fee")
    fee = mb.markup_in_effect("Fee", None, D1).rate
    assert fee.marker is Marker.KNOWN_ZERO and fee.reason == "SAMPLE no fee"
    for bad in ("-5", "101", "ten"):
        with pytest.raises(SettingRefused):
            mb.save_markup(admin, "Fee", None, D2, "% of Cost", bad, "SAMPLE")
    with pytest.raises(SettingRefused):
        mb.save_markup(admin, "Fee", None, D2, "Fixed", "-1", "SAMPLE")
    with pytest.raises(IntegrityError), transaction.atomic():  # fraction above 1 refused
        MarkupBase.objects.create(
            category="Fee",
            basis="% of Cost",
            rate_value=Decimal("1.5"),
            effective_from=D1,
            reason="x",
            changed_by="1",
        )
    with pytest.raises(IntegrityError), transaction.atomic():  # a rate with no basis refused
        MarkupBase.objects.create(
            category="Fee", rate_value=Decimal("1"), effective_from=D1, reason="x", changed_by="1"
        )
    MarkupBase.objects.create(  # the same row with a basis is stored
        category="Fee",
        basis="Fixed",
        rate_value=Decimal("1"),
        effective_from=D1,
        reason="x",
        changed_by="1",
    )


def test_markup_blank_reads_unknown_never_zero() -> None:
    """4D.3 "Optional | Unknown": no version, a blank basis and rate, or a basis with a blank
    rate all read Unknown, never zero (plan Q5)."""
    admin = _admin()
    nothing = mb.markup_in_effect("Overhead", None)
    assert not nothing.known and nothing.basis is None
    assert nothing.rate.marker is Marker.UNKNOWN and nothing.rate.value is None
    mb.save_markup(admin, "Overhead", None, D1, "", "", "SAMPLE not known yet")
    blank = mb.markup_in_effect("Overhead", None, D1)
    assert blank.version is not None and blank.basis is None
    assert blank.rate.marker is Marker.UNKNOWN and not blank.known
    mb.save_markup(admin, "Overhead", None, D2, "Fixed", "", "SAMPLE basis only")
    basis_only = mb.markup_in_effect("Overhead", None, D2)
    assert basis_only.basis == "Fixed" and basis_only.rate.marker is Marker.UNKNOWN
    assert not basis_only.known


def test_markup_unit_row_wins_and_versions_by_effective_from() -> None:
    """By BU: a unit's own row wins over the all-units row, even when blank; the latest
    effective_from on or before a day is in effect (plan Q1, Q8)."""
    admin = _admin()
    _unit(admin, "SAMPLE-A")
    _unit(admin, "SAMPLE-B")
    mb.save_markup(admin, "Fee", None, D1, "% of Cost", "8", "SAMPLE")
    mb.save_markup(admin, "Fee", "SAMPLE-A", D2, "% of Cost", "6", "SAMPLE")
    assert mb.markup_in_effect("Fee", "SAMPLE-A", D1).rate.value == Decimal("0.08")
    a = mb.markup_in_effect("Fee", "SAMPLE-A", D3)
    assert a.rate.value == Decimal("0.06") and not a.inherited
    b = mb.markup_in_effect("Fee", "SAMPLE-B", D3)
    assert b.rate.value == Decimal("0.08") and b.inherited
    mb.save_markup(admin, "Fee", "SAMPLE-A", D3, "", "", "SAMPLE unit cleared")
    assert not mb.markup_in_effect("Fee", "SAMPLE-A", D3).known  # unit row wins, even blank
    assert [v.effective_from for v in mb.markup_history("Fee", "SAMPLE-A")] == [D3, D2]
    with pytest.raises(SettingRefused):
        mb.save_markup(admin, "Fee", "SAMPLE-Z", D1, "Fixed", "1", "SAMPLE")  # unknown unit
    with pytest.raises(IntegrityError), transaction.atomic():  # business_unit is a ForeignKey
        MarkupBase.objects.create(
            category="Fee",
            unit_id="SAMPLE-Z",
            effective_from=D1,
            reason="x",
            changed_by="1",
            **RATE_UNKNOWN,
        )
        transaction.get_connection().check_constraints()


def test_bonding_optional_default_unknown() -> None:
    """4D.3 "Bonding ... Optional | Unknown"; B.3 "bonding capacity" stays Unknown, never zero;
    company-wide versions; capacities never negative (plan Q7, Q8)."""
    admin = _admin()
    nothing = mb.bonding_in_effect()
    assert nothing.version is None and not nothing.known and nothing.surety_contact is None
    for value in (nothing.single_capacity, nothing.aggregate_capacity):
        assert value.marker is Marker.UNKNOWN and value.value is None
    mb.save_bonding(admin, D1, "5,000,000", "", "", "SAMPLE single only")
    part = mb.bonding_in_effect(D1)
    assert part.single_capacity.value == Decimal("5000000")
    assert part.single_capacity.source_ref == mb.BONDING_SOURCE
    assert part.aggregate_capacity.marker is Marker.UNKNOWN and part.surety_contact is None
    assert not part.known
    mb.save_bonding(admin, D2, "5000000", "20000000", "SAMPLE Surety Co.", "SAMPLE renewal")
    assert mb.bonding_in_effect(D1).aggregate_capacity.marker is Marker.UNKNOWN  # older version
    full = mb.bonding_in_effect(D3)
    assert full.known and full.aggregate_capacity.value == Decimal("20000000")
    assert full.surety_contact == "SAMPLE Surety Co."
    mb.save_bonding(admin, D3, "0", "", "", "SAMPLE no bonding line")
    zero = mb.bonding_in_effect(D3).single_capacity
    assert zero.marker is Marker.KNOWN_ZERO and zero.reason == "SAMPLE no bonding line"
    with pytest.raises(SettingRefused):
        mb.save_bonding(admin, D3, "-1", "", "", "SAMPLE")
    with pytest.raises(SettingRefused, match="reason"):
        mb.save_bonding(admin, D3, "1", "", "", " ")
    with pytest.raises(IntegrityError), transaction.atomic():
        BondingVersion.objects.create(
            single_capacity_value=Decimal("-1"),
            single_capacity_m=Marker.NONE,
            aggregate_capacity_m=Marker.UNKNOWN,
            effective_from=D1,
            reason="x",
            changed_by="1",
        )


def test_pages_administrators_only_units_from_settings_and_logged() -> None:
    """Administrators only; the unit list comes from business_unit_choices(); every change
    writes change-log rows (person, reason) and an "Administrator action" event."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    user, user_client = _signed_in("user")
    _unit(admin, "SAMPLE-A")
    assert user_client.get(MARKUPS).status_code == 403
    assert user_client.get(BONDING).status_code == 403
    page = client.get(MARKUPS).content.decode()
    assert "SAMPLE SAMPLE-A (SAMPLE-A)" in page and "Unknown" in page
    form = {
        "category": "Overhead",
        "unit": "SAMPLE-A",
        "effective_from": "2026-01-01",
        "basis": "% of Cost",
        "rate": "15",
        "reason": "SAMPLE",
    }
    assert client.post(MARKUPS, form | {"basis": ""}).status_code == 400
    assert client.post(MARKUPS, form | {"effective_from": "soon"}).status_code == 400
    assert user_client.post(MARKUPS, form).status_code == 403
    assert client.post(MARKUPS, form).status_code == 302
    markup = MarkupBase.objects.get()
    assert markup.unit_id == "SAMPLE-A" and markup.changed_by == str(admin.pk)
    assert ChangeLog.objects.filter(
        record_type="core.MarkupBase", record_id=str(markup.pk), reason="SAMPLE"
    ).exists()
    assert AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION, detail__action="standard markup base Overhead saved"
    ).exists()
    assert "15 %" in client.get(MARKUPS).content.decode()

    assert "<strong>Unknown</strong>" in client.get(BONDING).content.decode()
    bonding = {
        "effective_from": "2026-01-01",
        "single_capacity": "2500000",
        "aggregate_capacity": "",
        "surety_contact": "SAMPLE Surety Co.",
        "reason": "SAMPLE bonding",
    }
    assert client.post(BONDING, bonding).status_code == 302
    saved = BondingVersion.objects.get()
    assert ChangeLog.objects.filter(
        record_type="core.BondingVersion", record_id=str(saved.pk), reason="SAMPLE bonding"
    ).exists()
    assert AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION, detail__action="bonding saved"
    ).exists()
    shown = client.get(BONDING).content.decode()
    assert "$2,500,000.00" in shown and "SAMPLE Surety Co." in shown and "Unknown" in shown
    assert "$0" not in shown  # the blank aggregate capacity is never shown as zero
    administration = client.get("/administration/").content.decode()
    assert MARKUPS in administration and BONDING in administration


def test_defaults_page_bonding_capacity_row() -> None:
    """Appendix B B.3 "bonding capacity": the Defaults page row reads Unknown until entered,
    then shows the bonding in effect and links to the Bonding page (plan Q10)."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    page = client.get("/administration/company/defaults/").content.decode()
    assert "single capacity Unknown; aggregate capacity Unknown; surety contact Unknown" in page
    assert BONDING in page
    mb.save_bonding(admin, D1, "1000000", "4000000", "", "SAMPLE")
    page = client.get("/administration/company/defaults/").content.decode()
    assert "single capacity $1000000; aggregate capacity $4000000" in page


def test_markup_and_bonding_rows_never_changed_or_deleted() -> None:
    admin = _admin()
    markup = mb.save_markup(admin, "Fee", None, D1, "Fixed", "100", "SAMPLE")
    bonding = mb.save_bonding(admin, D1, "1", "2", "", "SAMPLE")
    for row in (markup, bonding):
        row.reason = "changed"
        with pytest.raises(CompanySettingChangeRefused):
            row.save()
        with pytest.raises(CompanySettingChangeRefused):
            row.delete()
    with pytest.raises(SettingRefused) as refused:
        mb.save_markup(_account("user")[0], "Fee", None, D1, "Fixed", "1", "SAMPLE")
    assert refused.value.status == 403
    with pytest.raises(IntegrityError), transaction.atomic():
        BondingVersion.objects.create(effective_from=D1, reason="", changed_by="1", **BOND_UNKNOWN)
