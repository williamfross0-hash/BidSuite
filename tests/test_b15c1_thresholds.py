"""B15c1: approval threshold tiers and the production-mode switch (design 4D.3, 4D.6). AT-C13.

SAMPLE accounts, SAMPLE units and SAMPLE amounts only.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from test_b11a_signin import _account, _full_sign_in

from app.core import companysettings as cs
from app.core import thresholds as th
from app.core.access import grant_designation
from app.core.contracts import Designation, Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    ChangeLog,
    CompanySettingChangeRefused,
    InstanceMode,
    RequestStatus,
    ThresholdTier,
    ThresholdTierSet,
    User,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
TIERS = "/administration/company/thresholds/"
MODE = "/administration/company/production-mode/"
BM, PA, AO = (
    Designation.BID_MANAGER.value,
    Designation.PRICING_APPROVER.value,
    Designation.AUTHORIZED_OFFICIAL.value,
)
Rows = list[tuple[str, str, str]]


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _unit(admin: User, code: str) -> None:
    cs.add_unit(admin, code, f"SAMPLE {code}", "SAMPLE City", "", "SAMPLE setup")


def _form(rows: Rows, reason: str = "SAMPLE limits") -> dict[str, str]:
    data = {"reason": reason}
    for n, (lower, upper, approver) in enumerate(rows, start=1):
        data |= {f"lower_{n}": lower, f"upper_{n}": upper, f"approver_{n}": approver}
    return data


THREE: Rows = [("0", "250000", BM), ("250000", "2000000", PA), ("2000000", "", AO)]


def _ask(client: Client, code: str, rows: Rows) -> int:
    return client.post(f"{TIERS}{code}/", _form(rows)).status_code


def _decide(client: Client, code: str, action: str, reason: str = "") -> int:
    found = ThresholdTierSet.objects.get(unit_id=code, status=RequestStatus.PENDING)
    url = f"{TIERS}requests/{found.pk}/{action}/"
    return client.post(url, {"reason": reason}).status_code


def test_at_c13_thresholds_before_production() -> None:
    """AT-C13: production mode cannot be switched on while any business unit lacks threshold
    tiers; the Administrator dashboard shows the blocking setup task until then."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    other, other_client = _signed_in("admin2", Role.ADMINISTRATOR)
    assert th.instance_mode().mode == "Test"  # seeded by migration 0010

    # No unit at all: refused, and the dashboard says why.
    assert "Add at least one business unit" in client.get("/administration/").content.decode()
    assert client.post(MODE, {"reason": "SAMPLE go live"}).status_code == 409
    _unit(admin, "SAMPLE-A")
    _unit(admin, "SAMPLE-B")
    page = client.get("/administration/").content.decode()
    assert "block production mode" in page and "SAMPLE-A, SAMPLE-B" in page

    # Tiers asked for but not yet approved do not count.
    assert _ask(client, "SAMPLE-A", THREE) == 302
    assert th.units_without_tiers() == ["SAMPLE-A", "SAMPLE-B"]
    assert _decide(other_client, "SAMPLE-A", "approve") == 302
    assert th.units_without_tiers() == ["SAMPLE-B"]
    response = client.post(MODE, {"reason": "SAMPLE go live"})
    assert response.status_code == 409 and "SAMPLE-B" in response.content.decode()
    assert th.instance_mode().mode == "Test"

    assert _ask(client, "SAMPLE-B", [("0", "", BM)]) == 302
    assert _decide(other_client, "SAMPLE-B", "approve") == 302
    assert th.blocking_tasks() == []  # B15c3a: a missing Authorized Official does not block
    assert client.post(MODE, {"reason": ""}).status_code == 400  # a reason is required
    assert other_client.post(MODE, {"reason": "SAMPLE go live"}).status_code == 302
    mode = th.instance_mode()
    assert (mode.mode, mode.version, mode.changed_by) == ("Production", 2, str(other.pk))
    assert client.post(MODE, {"reason": "again"}).status_code == 409  # already on
    assert AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION, detail__action="production mode switched on"
    ).exists()
    assert ChangeLog.objects.filter(
        record_type="core.InstanceMode", record_id=str(mode.pk), reason="SAMPLE go live"
    ).exists()

    # A unit added later shows as a setup task again (TODO(design): no rule for it).
    _unit(admin, "SAMPLE-C")
    assert th.blocking_tasks() == [
        "Enter approval threshold tiers (and have them approved) for: SAMPLE-C"
    ]


def test_tier_validation_4d3() -> None:
    """4D.3: ranges contiguous and non-overlapping per unit; the approver designation exists."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    bad: dict[str, Rows] = {
        "a gap": [("0", "100000", BM), ("150000", "", PA)],
        "an overlap": [("0", "100000", BM), ("90000", "", PA)],
        "not from 0": [("1000", "", BM)],
        "upper below lower": [("0", "0", BM)],
        "open tier not last": [("0", "", BM), ("100000", "", PA)],
        "unknown designation": [("0", "", "Chief Estimator")],
        "not an amount": [("0", "Unknown", BM)],
        "no tiers": [],
    }
    for case, rows in bad.items():
        assert _ask(client, "SAMPLE-A", rows) == 400, case
    assert client.post(f"{TIERS}SAMPLE-A/", _form(THREE, reason=" ")).status_code == 400
    assert client.post(f"{TIERS}SAMPLE-X/", _form(THREE)).status_code == 404
    assert not ThresholdTierSet.objects.exists()

    assert _ask(client, "SAMPLE-A", [("0", "1,000,000.50", BM), ("1000000.50", "", PA)]) == 302
    tiers = list(ThresholdTierSet.objects.get().tiers.order_by("tier_no"))
    low, up = th.bounds(tiers[0])
    assert (low.marker, low.reason) == (Marker.KNOWN_ZERO, th.FIRST_LOWER)
    assert (up.value, up.marker) == (Decimal("1000000.5000"), Marker.NONE)
    last = th.bounds(tiers[1])[1]
    assert (last.marker, last.reason) == (Marker.NOT_APPLICABLE, th.NO_UPPER)
    assert _ask(client, "SAMPLE-A", THREE) == 409  # one pending change per unit


def test_protected_change_needs_a_second_person() -> None:
    """Approval limits are a protected setting (Appendix B; plan Q3)."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    user, user_client = _signed_in("estimator")
    officer, officer_client = _signed_in("compliance")
    grant_designation(admin, officer, Designation.COMPLIANCE_OFFICER)

    assert user_client.get(TIERS).status_code == 403
    assert user_client.post(f"{TIERS}SAMPLE-A/", _form(THREE)).status_code == 403
    assert officer_client.get(TIERS).status_code == 200
    assert officer_client.post(f"{TIERS}SAMPLE-A/", _form(THREE)).status_code == 403  # asks: no
    assert client.get(MODE).status_code == 200 and officer_client.get(MODE).status_code == 403

    assert _ask(client, "SAMPLE-A", THREE) == 302
    assert th.tiers_in_effect("SAMPLE-A") == []  # not in effect until approved
    assert _decide(client, "SAMPLE-A", "approve") == 403  # not by the asker
    assert _decide(officer_client, "SAMPLE-A", "decline") == 400  # a decline needs a reason
    assert _decide(officer_client, "SAMPLE-A", "decline", "SAMPLE: tier 2 too high") == 302
    assert th.tiers_in_effect("SAMPLE-A") == []

    assert _ask(client, "SAMPLE-A", THREE) == 302
    assert _decide(officer_client, "SAMPLE-A", "withdraw") == 403  # only the asker withdraws
    assert _decide(client, "SAMPLE-A", "withdraw") == 302
    assert _ask(client, "SAMPLE-A", THREE) == 302
    assert _decide(officer_client, "SAMPLE-A", "approve") == 302
    first = th.current_set("SAMPLE-A")
    assert first is not None and first.decided_by == str(officer.pk)
    assert [t.approver_designation for t in th.tiers_in_effect("SAMPLE-A")] == [BM, PA, AO]
    tier = th.tier_for("SAMPLE-A", Decimal("250000"))
    assert tier is not None and tier.tier_no == 2  # lower bound inside (TODO(design))
    assert AuditEvent.objects.filter(detail__action="threshold tiers approved").count() == 1

    assert _ask(client, "SAMPLE-A", THREE) == 400  # the same tiers are already in effect
    assert _ask(client, "SAMPLE-A", [("0", "", PA)]) == 302
    assert _decide(officer_client, "SAMPLE-A", "approve") == 302
    first.refresh_from_db()
    assert first.superseded_at is not None
    assert th.current_set("SAMPLE-A", at=first.effective_from) == first  # history by moment
    assert [s.status for s in th.history("SAMPLE-A")] == [
        "Approved",
        "Approved",
        "Withdrawn",
        "Declined",
    ]
    logged = ChangeLog.objects.filter(record_type="core.ThresholdTierSet")
    assert logged.filter(field="status", new="Approved", person=str(officer.pk)).count() == 2
    assert logged.filter(field="decision_reason", new="SAMPLE: tier 2 too high").exists()
    assert ChangeLog.objects.filter(record_type="core.ThresholdTier", field="upper_amount_m")


def test_sets_tiers_and_modes_are_never_changed_or_deleted() -> None:
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _, other_client = _signed_in("admin2", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    assert _ask(client, "SAMPLE-A", THREE) == 302
    assert _decide(other_client, "SAMPLE-A", "approve") == 302
    found = ThresholdTierSet.objects.get()
    found.reason = "edited"
    with pytest.raises(CompanySettingChangeRefused):
        found.save()
    with pytest.raises(CompanySettingChangeRefused):
        found.delete()
    tier = ThresholdTier.objects.first()
    assert tier is not None
    tier.approver_designation = AO
    with pytest.raises(CompanySettingChangeRefused):
        tier.save()
    with pytest.raises(CompanySettingChangeRefused):
        tier.delete()
    mode = InstanceMode.objects.get()
    mode.mode = "Production"
    with pytest.raises(CompanySettingChangeRefused):
        mode.save()


def test_database_refuses_bad_tiers_and_sets() -> None:
    admin, _ = _signed_in("admin", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    pending = ThresholdTierSet.objects.create(unit_id="SAMPLE-A", reason="r", requested_by="1")

    def tier(lower: Tracked, upper: Tracked, designation: str = BM, no: int = 1) -> None:
        row = ThresholdTier(tier_set=pending, tier_no=no, approver_designation=designation)
        setattr(row, "lower_amount", lower)  # noqa: B010 (TrackedField property)
        setattr(row, "upper_amount", upper)  # noqa: B010
        with pytest.raises(IntegrityError), transaction.atomic():
            row.save()

    plain = Tracked(Decimal(100), Marker.NONE)
    tier(Tracked.unknown("SAMPLE"), plain)  # an Unknown bound
    tier(Tracked(Decimal(200), Marker.NONE), plain)  # upper below lower
    tier(Tracked.known_zero("SAMPLE"), Tracked.unknown("SAMPLE"))
    tier(Tracked.known_zero("SAMPLE"), plain, designation="Chief Estimator")
    for bad in (
        {"unit_id": "SAMPLE-X", "reason": "r", "requested_by": "1"},  # unknown unit
        {"unit_id": "SAMPLE-A", "reason": "", "requested_by": "2"},  # no reason
        {"unit_id": "SAMPLE-A", "reason": "r", "requested_by": "3"},  # a second pending set
        {
            "unit_id": "SAMPLE-A",
            "reason": "r",
            "requested_by": "4",
            "status": RequestStatus.APPROVED,
            "decided_by": "4",  # self-approved
        },
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            ThresholdTierSet.objects.create(**bad)
            connection.check_constraints()  # SQLite checks foreign keys at commit
    with pytest.raises(IntegrityError), transaction.atomic():
        InstanceMode.objects.create(version=2, mode="Live", changed_by="1", reason="r")
