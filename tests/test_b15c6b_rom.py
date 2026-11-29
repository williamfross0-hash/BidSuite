"""B15c6b: ROM settings (design 4D.3, 7.4g, Appendix B PD-11). AT-ROM10 settings part.

SAMPLE accounts, SAMPLE trades, SAMPLE classes and SAMPLE percentages only.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from test_b11a_signin import _account, _full_sign_in

from app.core import rom
from app.core.access import grant_designation
from app.core.contracts import Designation, Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    ChangeLog,
    CompanySettingChangeRefused,
    RequestStatus,
    RomBand,
    RomClass,
    RomOhpAllowance,
    RomRequirement,
    RomScope,
    User,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
PAGE = "/administration/company/rom/"
R1, R2, R3 = RomClass.values


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _decide(client: Client, part: str, action: str, reason: str = "") -> int:
    model = rom.PARTS[part]
    found = model.objects.get(status=RequestStatus.PENDING)  # type: ignore[attr-defined]
    return client.post(
        f"{PAGE}requests/{part}/{found.pk}/{action}/", {"reason": reason}
    ).status_code


def _band(**data: str) -> dict[str, str]:
    return {"part": "band", "rom_class": R1, "reason": "SAMPLE band"} | data


def test_at_rom10_mapped_class_reads_unknown_until_set() -> None:
    """AT-ROM10 (settings part): with no mapping set the class reads Unknown; once a mapping
    is approved it is the value the ROM block prints."""
    admin, a_client = _signed_in("rom10-admin", Role.ADMINISTRATOR)
    _, b_client = _signed_in("rom10-admin2", Role.ADMINISTRATOR)
    for c in RomClass.values:
        assert rom.mapped_class(c) == "Unknown"
    assert f"<td>{R1}</td><td>Unknown</td>" in a_client.get(PAGE).content.decode()

    post = _band(mapped_class="SAMPLE Class 4")
    assert a_client.post(PAGE, post).status_code == 302
    assert rom.mapped_class(R1) == "Unknown"  # waits for the second person
    assert _decide(b_client, "band", "approve") == 302
    assert rom.mapped_class(R1) == "SAMPLE Class 4"
    assert rom.mapped_class(R2) == "Unknown"
    band = rom.rom_settings().band(R1)
    assert band.low.marker is Marker.UNKNOWN and band.high.marker is Marker.UNKNOWN


def test_band_unknown_never_zero_until_entered_and_low_le_0_le_high() -> None:
    admin, a_client = _signed_in("band-admin", Role.ADMINISTRATOR)
    _, b_client = _signed_in("band-admin2", Role.ADMINISTRATOR)
    for band in rom.rom_settings().bands.values():
        assert band.low.value is None and band.low.marker is Marker.UNKNOWN
        assert band.high.value is None and band.high.marker is Marker.UNKNOWN
    assert rom.bands_state().count("band Unknown") == 3

    for low, high in [("5", "30"), ("-20", "-1"), ("-20", ""), ("", "30"), ("x", "30")]:
        response = a_client.post(PAGE, _band(low=low, high=high))
        assert response.status_code == 400, (low, high)
    assert a_client.post(PAGE, _band(low="-20", high="30", reason="")).status_code == 400
    assert not RomBand.objects.exists()

    assert a_client.post(PAGE, _band(rom_class=R3, low="0", high="25.5")).status_code == 302
    assert _decide(b_client, "band", "approve") == 302
    band = rom.rom_settings().band(R3)
    assert band.low.marker is Marker.KNOWN_ZERO and band.low.reason == "SAMPLE band"
    assert band.high == Tracked(Decimal("25.5"), Marker.NONE, rom.SOURCE, band.high.as_of)
    assert band.high.source_ref == rom.SOURCE and band.high.as_of is not None
    assert rom.rom_settings().band(R1).low.marker is Marker.UNKNOWN

    with pytest.raises(IntegrityError), transaction.atomic():  # database: low <= 0 <= high
        row = RomBand(rom_class=R2, reason="SAMPLE", requested_by=str(admin.pk))
        setattr(row, "low_pct", Tracked(Decimal(5), Marker.NONE))  # noqa: B010
        setattr(row, "high_pct", Tracked(Decimal(30), Marker.NONE))  # noqa: B010
        row.save()
    with pytest.raises(IntegrityError), transaction.atomic():  # database: both bounds or neither
        row = RomBand(rom_class=R2, reason="SAMPLE", requested_by=str(admin.pk))
        setattr(row, "low_pct", Tracked(Decimal(-5), Marker.NONE))  # noqa: B010
        setattr(row, "high_pct", Tracked.unknown("SAMPLE"))  # noqa: B010
        row.save()


def test_sub_ohp_allowance_by_trade_reads_unknown_until_entered() -> None:
    admin, a_client = _signed_in("ohp-admin", Role.ADMINISTRATOR)
    _, b_client = _signed_in("ohp-admin2", Role.ADMINISTRATOR)
    assert rom.rom_settings().allowance("SAMPLE Insulation").marker is Marker.UNKNOWN
    post = {"part": "allowance", "trade": "SAMPLE Insulation", "pct": "12.5", "reason": "SAMPLE"}
    assert a_client.post(PAGE, post | {"pct": "-1"}).status_code == 400
    assert a_client.post(PAGE, post | {"trade": " "}).status_code == 400
    assert a_client.post(PAGE, post).status_code == 302
    assert a_client.post(PAGE, post | {"trade": "sample insulation"}).status_code == 409
    assert rom.rom_settings().allowance("SAMPLE Insulation").marker is Marker.UNKNOWN
    assert _decide(b_client, "allowance", "approve") == 302

    now = rom.rom_settings()
    assert now.allowance("sample insulation").value == Decimal("12.5")
    assert now.allowance("SAMPLE Controls").marker is Marker.UNKNOWN  # another trade: Unknown

    assert a_client.post(PAGE, post | {"pct": "15"}).status_code == 302
    assert _decide(b_client, "allowance", "approve") == 302
    assert rom.rom_settings().allowance("SAMPLE Insulation").value == Decimal(15)
    rows = RomOhpAllowance.objects.order_by("change_id")
    assert [r.superseded_at is not None for r in rows] == [True, False]
    assert rom.rom_settings(rows[1].requested_at).allowance("SAMPLE Insulation").value == Decimal(
        "12.5"
    )  # versioned: the earlier value applies before the later approval


def test_rom_required_all_packages_until_changed_to_above_a_value() -> None:
    _, a_client = _signed_in("req-admin", Role.ADMINISTRATOR)
    _, b_client = _signed_in("req-admin2", Role.ADMINISTRATOR)
    now = rom.rom_settings()
    assert now.required == RomScope.ALL and now.describe_required() == (
        "ROM required for all packages"
    )
    post = {"part": "required", "scope": RomScope.ABOVE.value, "reason": "SAMPLE"}
    for amount in ["", "0", "-5", "abc"]:
        assert a_client.post(PAGE, post | {"amount": amount}).status_code == 400, amount
    assert a_client.post(PAGE, post | {"amount": "50,000"}).status_code == 302
    assert rom.rom_settings().required == RomScope.ALL
    assert _decide(b_client, "required", "approve") == 302
    now = rom.rom_settings()
    assert now.required == RomScope.ABOVE and now.above.value == Decimal(50000)
    assert now.describe_required() == "ROM required only above $50,000.00"

    back = {"part": "required", "scope": RomScope.ALL.value, "reason": "SAMPLE back"}
    assert a_client.post(PAGE, back).status_code == 302
    assert _decide(b_client, "required", "approve") == 302
    assert rom.rom_settings().required == RomScope.ALL
    assert rom.rom_settings().above.marker is Marker.NOT_APPLICABLE
    assert RomRequirement.objects.filter(superseded_at__isnull=False).count() == 1


def test_pd11_change_applies_only_after_a_second_person_approves() -> None:
    """PD-11 is a protected setting (Appendix B): request, second approval, both logged."""
    admin, a_client = _signed_in("pd11-admin", Role.ADMINISTRATOR)
    officer, o_client = _signed_in("pd11-officer")
    _, user_client = _signed_in("pd11-user")
    grant_designation(admin, officer, Designation.COMPLIANCE_OFFICER)
    assert user_client.get(PAGE).status_code == 403
    assert o_client.get(PAGE).status_code == 200
    asked = _band(low="-15", high="20", reason="SAMPLE published practice")
    assert o_client.post(PAGE, asked).status_code == 403  # only an Administrator asks

    assert a_client.post(PAGE, asked).status_code == 302
    assert a_client.post(PAGE, asked).status_code == 409  # one pending per class
    assert _decide(a_client, "band", "approve") == 403  # the asker cannot decide
    assert _decide(user_client, "band", "approve") == 403
    assert _decide(o_client, "band", "decline") == 400  # a decline needs a reason
    assert rom.rom_settings().band(R1).low.marker is Marker.UNKNOWN
    assert _decide(o_client, "band", "decline", "SAMPLE not this source") == 302
    assert rom.rom_settings().band(R1).low.marker is Marker.UNKNOWN

    assert a_client.post(PAGE, asked).status_code == 302
    assert _decide(o_client, "band", "withdraw") == 403
    assert _decide(a_client, "band", "withdraw") == 302
    assert a_client.post(PAGE, asked).status_code == 302
    assert _decide(o_client, "band", "approve") == 302
    assert rom.rom_settings().band(R1).low.value == Decimal(-15)

    approved = RomBand.objects.get(status=RequestStatus.APPROVED)
    assert approved.requested_by == str(admin.pk) and approved.decided_by == str(officer.pk)
    event = AuditEvent.objects.get(
        kind=AuditKind.ADMIN_ACTION, detail__action="ROM setting approved"
    )
    assert event.person == str(officer.pk)
    changes = ChangeLog.objects.filter(record_type="core.RomBand")
    assert changes.filter(person=str(admin.pk), reason="SAMPLE published practice").exists()
    assert changes.filter(person=str(officer.pk), field="status", new="Approved").exists()

    with pytest.raises(CompanySettingChangeRefused):
        approved.mapped_class = "SAMPLE edited"
        approved.save()
    with pytest.raises(CompanySettingChangeRefused):
        approved.delete()
    with pytest.raises(IntegrityError), transaction.atomic():  # database: decider != asker
        RomBand.objects.filter(pk=approved.pk).update(decided_by=str(admin.pk))


def test_defaults_page_b3_row_shows_band_state() -> None:
    _, a_client = _signed_in("b3-admin", Role.ADMINISTRATOR)
    body = a_client.get("/administration/company/defaults/").content.decode()
    assert f"{R1}: band Unknown (mapped class: Unknown)" in body
    assert 'href="/administration/company/rom/"' in body
    assert (
        'href="/administration/company/rom/"' in a_client.get("/administration/").content.decode()
    )
