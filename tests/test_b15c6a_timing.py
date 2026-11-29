"""B15c6a: SAM.gov re-check window, late-change window and the company-side missing inputs
(design 4D.3 group (4), 7.3, 9.8 check 3, AT-P26 settings part, Appendix B B.3).

SAMPLE accounts, SAMPLE units and SAMPLE values only.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone
from test_b11a_signin import _account, _full_sign_in

from app.core import companysettings as cs
from app.core import costcodes, timing
from app.core import ratecards as rc
from app.core import thresholds as th
from app.core.companysettings import SettingRefused
from app.core.contracts import Designation, Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    ChangeLog,
    CompanySettingChangeRefused,
    TimingKey,
    TimingSetting,
    User,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
PAGE = "/administration/company/timing/"
DEFAULTS = "/administration/company/defaults/"
SAM, LATE = TimingKey.SAM_RECHECK.value, TimingKey.LATE_CHANGE.value


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _unit(admin: User, code: str) -> None:
    cs.add_unit(admin, code, f"SAMPLE {code}", "SAMPLE City", "", "SAMPLE setup")


def _texts() -> list[str]:
    return [m.text for m in timing.missing_inputs()]


def test_at_p26_sam_recheck_window_setting() -> None:
    """AT-P26 settings part (4D.3, 9.8 check 3): with the window unset it reads Unknown, never
    zero, check 3 is told "company setting missing", and Missing Inputs lists it until set."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    window = timing.sam_recheck_window()
    assert window.value is None and window.marker == Marker.UNKNOWN  # never zero
    assert timing.check3_setting() == "company setting missing"
    assert timing.setting(SAM).describe() == "Unknown"
    sam_lines = [m for m in timing.missing_inputs() if "SAM.gov" in m.text]
    assert len(sam_lines) == 1 and sam_lines[0].url == PAGE
    assert "SAM.gov re-check window" in client.get("/administration/").content.decode()

    # Only a whole number of days, with a reason (plan Q2).
    for bad in ("", "1.5", "-1", "thirty", "30 days"):
        response = client.post(PAGE, {"key": SAM, "value": bad, "reason": "SAMPLE"})
        assert response.status_code == 400, bad
    assert client.post(PAGE, {"key": SAM, "value": "30", "reason": ""}).status_code == 400
    assert client.post(PAGE, {"key": "Other", "value": "30", "reason": "x"}).status_code == 404
    assert not TimingSetting.objects.filter(key=SAM).exists()
    assert timing.check3_setting() == "company setting missing"

    assert (
        client.post(PAGE, {"key": SAM, "value": "30", "reason": "SAMPLE policy"}).status_code == 302
    )
    window = timing.sam_recheck_window()
    assert window.value == Decimal(30) and window.marker == Marker.NONE
    assert window.source_ref == timing.SOURCE and window.as_of == timezone.localdate()
    assert timing.check3_setting() == 30
    assert not any("SAM.gov" in t for t in _texts())
    # Read for an earlier day (a bid date passed later): it was not yet set.
    assert (
        timing.check3_setting(timezone.localdate() - timedelta(days=1)) == "company setting missing"
    )
    # 0 is Known zero with the reason (TODO(design), plan Q2).
    timing.save_setting(admin, SAM, "0", "SAMPLE same-day re-check")
    window = timing.sam_recheck_window()
    assert window.marker == Marker.KNOWN_ZERO and window.reason == "SAMPLE same-day re-check"
    assert timing.check3_setting() == 0


def test_late_change_window_seeded_and_changed_with_reason() -> None:
    """7.3 "default 72 hours before the deadline": seeded; an Administrator changes it with a
    reason; every change is logged; versions are never edited or deleted (plan Q3, Q4)."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _, user_client = _signed_in("user")
    window = timing.late_change_window()
    assert window.value == Decimal(72) and window.marker == Marker.NONE
    assert timing.setting(LATE).describe() == "72 hours"
    (seed,) = timing.history(LATE)
    assert seed.changed_by == "" and seed.effective_from == date(2026, 11, 24)

    assert user_client.get(PAGE).status_code == 403
    assert user_client.post(PAGE, {"key": LATE, "value": "48", "reason": "x"}).status_code == 403
    with pytest.raises(SettingRefused) as refused:
        timing.save_setting(admin, LATE, "48", "  ")
    assert refused.value.status == 400
    assert timing.late_change_window().value == Decimal(72)

    response = client.post(PAGE, {"key": LATE, "value": "48", "reason": "SAMPLE shorter window"})
    assert response.status_code == 302
    assert timing.late_change_window().value == Decimal(48)
    assert "48 hours" in client.get(PAGE).content.decode()
    new = timing.history(LATE)[0]
    rows = ChangeLog.objects.filter(record_type="core.TimingSetting", record_id=str(new.pk))
    assert rows.exists() and {r.person for r in rows} == {str(admin.pk)}
    assert {r.reason for r in rows} == {"SAMPLE shorter window"}
    event = AuditEvent.objects.filter(kind=AuditKind.ADMIN_ACTION).latest("pk")
    assert event.detail["action"] == "timing setting saved"
    assert event.detail["value"] == "48 hours" and event.detail["key"] == LATE

    # The seeded version is kept; versions are never changed or deleted.
    assert [v.pk for v in timing.history(LATE)] == [new.pk, seed.pk]
    with pytest.raises(CompanySettingChangeRefused):
        seed.save()
    with pytest.raises(CompanySettingChangeRefused):
        new.delete()


def test_timing_constraints() -> None:
    """The CHECKs refuse rows the service would refuse (plan Q1)."""
    good = {"effective_from": date(2026, 1, 1), "reason": "SAMPLE", "changed_by": "1"}
    bad_rows = [
        {"key": "Other", "value_value": Decimal(1), **good},
        {"key": SAM, "value_value": Decimal(1), **good, "reason": ""},
        {"key": SAM, "value_value": Decimal(-1), **good},
        {"key": SAM, "value_value": None, "value_m": Marker.UNKNOWN, **good},
        {"key": LATE, "value_value": Decimal(1), **good, "changed_by": ""},  # second seed
    ]
    for row in bad_rows:
        with pytest.raises(IntegrityError), transaction.atomic():
            TimingSetting.objects.create(**row)
    TimingSetting.objects.create(key=SAM, value_value=Decimal(14), **good)


def test_missing_inputs_list_required_settings_until_set() -> None:
    """4D.3 "A required setting with no value shows in the Missing Inputs panel from install
    until set": threshold tiers, the Authorized Official, the cost-code system, the re-check
    window; the retention period (Q33) has its 25-year default (plan Q5, Q6)."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    found = timing.missing_inputs()
    urls = {m.url for m in found}
    assert urls == {
        "/administration/company/thresholds/",
        "/administration/company/role-defaults/",
        "/administration/company/cost-codes/",
        PAGE,
    }
    assert found[0].text in th.setup_tasks()  # extends B15c1's setup_tasks()
    assert not any("retention" in t for t in _texts())
    body = client.get("/administration/").content.decode()
    for m in found:
        assert f'<a href="{m.url}">' in body

    costcodes.choose_masterformat(admin, "SAMPLE choice")
    timing.save_setting(admin, SAM, "30", "SAMPLE policy")
    texts = _texts()
    assert not any("cost-code" in t or "SAM.gov" in t for t in texts)
    assert texts == th.setup_tasks()  # what is left: thresholds and the Authorized Official


def test_defaults_page_b3_rows_show_state() -> None:
    """The B.3 rows "Approval thresholds", "Labor and service process rates" and "The SAM.gov
    re-check window" show their real state (B15c3b gap; plan Q1, Q7)."""
    admin, client = _signed_in("admin-a", Role.ADMINISTRATOR)
    other, _ = _signed_in("admin-b", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    _unit(admin, "SAMPLE-B")
    assert timing.thresholds_state() == "Unknown for: SAMPLE-A, SAMPLE-B"
    both = "Unknown for: SAMPLE-A, SAMPLE-B"
    assert timing.rates_state() == f"Labor: {both}; Service: {both}"

    tiers = [
        th.TierInput(
            Tracked.known_zero("SAMPLE start"),
            Tracked.not_applicable("SAMPLE no upper limit"),
            Designation.BID_MANAGER.value,
        )
    ]
    for code in ("SAMPLE-A", "SAMPLE-B"):
        th.approve(other, th.request_tiers(admin, code, tiers, "SAMPLE limits").pk)
    line = rc.LineInput(
        "SAMPLE Fitter",
        "HR",
        Tracked(Decimal(50), Marker.NONE),
        Tracked(Decimal(10), Marker.NONE),
        Tracked(Decimal("0.3"), Marker.NONE),
    )
    rc.save_card(admin, "Labor", None, "SAMPLE", date(2026, 1, 1), None, [line], "SAMPLE")
    timing.save_setting(admin, SAM, "30", "SAMPLE policy")

    body = client.get(DEFAULTS).content.decode()
    assert "<td>Approved tiers in effect for every business unit" in body
    assert "<td>Labor: in effect for every unit; Service: Unknown for: SAMPLE-A, SAMPLE-B" in body
    assert "<td>30 days\n" in body  # the B.3 re-check window row
    assert "<td>SAM.gov re-check window</td><td>30 days</td>" in body
    assert "<td>Late-change window (before the deadline)</td><td>72 hours</td>" in body
