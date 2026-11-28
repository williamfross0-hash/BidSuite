"""B15c3a: role defaults and the make-or-buy approver check (design 4D.3, 4D.6, Appendix B Q46).

SAMPLE accounts and SAMPLE units only.
"""

from datetime import date

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from test_b11a_signin import _account, _full_sign_in

from app.core import companysettings as cs
from app.core import defaults
from app.core import roledefaults as rd
from app.core import thresholds as th
from app.core.access import grant_designation, revoke_designation
from app.core.companysettings import SettingRefused
from app.core.contracts import Designation, Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    BusinessUnit,
    ChangeLog,
    CompanyRole,
    CompanySettingChangeRefused,
    DefaultChangeRequest,
    DesignationGrant,
    RoleDefault,
    RoleDefaultMember,
    User,
)

pytestmark = pytest.mark.django_db
PAGE = "/administration/company/role-defaults/"
AO, SR, CL = (
    CompanyRole.AUTHORIZED_OFFICIAL,
    CompanyRole.SECOND_REVIEWER,
    CompanyRole.CONTRACTS_LEAD,
)
D1, D2, D3 = date(2026, 1, 1), date(2026, 7, 1), date(2027, 1, 1)


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _unit(admin: User, code: str) -> None:
    cs.add_unit(admin, code, f"SAMPLE {code}", "SAMPLE City", "", "SAMPLE setup")


def _holder(admin: User, name: str, *designations: Designation) -> User:
    user, _ = _account(name)
    for d in designations:
        grant_designation(admin, user, d)
    return user


def _save(admin: User, role: str, unit: str | None, day: date, *users: User) -> RoleDefault:
    return rd.save_role_default(admin, role, unit, day, [str(u.pk) for u in users], "SAMPLE")


def test_authorized_official_required_setup_task() -> None:
    """4D.3 "Required: Authorized Official ... Unassigned = Unknown": a setup task per unit
    until one is in effect; it does not block production mode (plan Q6)."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    task = "Name an Authorized Official (Company settings: Role defaults)."
    assert rd.setup_tasks() == [task] and task in th.setup_tasks()
    assert task not in th.blocking_tasks()
    assert not rd.role_default(AO, None).known  # Unknown

    _unit(admin, "SAMPLE-A")
    _unit(admin, "SAMPLE-B")
    official = _holder(admin, "official", Designation.AUTHORIZED_OFFICIAL)
    _save(admin, AO, "SAMPLE-A", D1, official)
    expected = "Name an Authorized Official (Company settings: Role defaults) for: SAMPLE-B"
    assert rd.setup_tasks() == [expected]
    page = client.get("/administration/").content.decode()
    assert "SAMPLE-B" in page and "Role defaults" in page

    _save(admin, AO, None, D1, official)  # the all-units row covers SAMPLE-B
    assert rd.setup_tasks() == []
    assert rd.role_default(AO, "SAMPLE-B").members == (str(official.pk),)
    # An unassigned version (nobody named) is Unknown again.
    rd.save_role_default(admin, AO, "SAMPLE-A", D2, [], "SAMPLE vacancy")
    assert not rd.role_default(AO, "SAMPLE-A", D3).known  # the unit row wins, even empty
    assert rd.setup_tasks() == [expected.replace("SAMPLE-B", "SAMPLE-A")]  # today is after D2


def test_role_defaults_name_designation_holders() -> None:
    """4D.3 role defaults name User accounts holding that designation (4A)."""
    admin, _ = _signed_in("admin", Role.ADMINISTRATOR)
    lead = _holder(admin, "lead", Designation.CONTRACTS_LEAD)
    lead2 = _holder(admin, "lead2", Designation.CONTRACTS_LEAD)
    plain = _holder(admin, "plain")
    other_admin, _ = _account("admin2", role=Role.ADMINISTRATOR)
    gone = _holder(admin, "gone", Designation.CONTRACTS_LEAD)
    gone.is_active = False
    gone.save()

    for refused in (plain, other_admin, gone):
        with pytest.raises(SettingRefused, match="cannot be named"):
            _save(admin, CL, None, D1, refused)
    with pytest.raises(SettingRefused, match="one person"):
        _save(admin, CL, None, D1, lead, lead2)
    with pytest.raises(SettingRefused, match="403|Administrator") as no:
        _save(lead, CL, None, D1, lead)
    assert no.value.status == 403
    with pytest.raises(SettingRefused, match="reason"):
        rd.save_role_default(admin, CL, None, D1, [str(lead.pk)], " ")
    with pytest.raises(SettingRefused, match="not in company settings"):
        _save(admin, CL, "SAMPLE-X", D1, lead)
    _save(admin, CL, None, D1, lead)
    assert rd.role_default(CL, None).members == (str(lead.pk),)

    # Bid Coordinator group: no designation in 4A, any active User account (plan Q3).
    _save(admin, CompanyRole.BID_COORDINATOR, None, D1, plain, lead)
    assert len(rd.role_default(CompanyRole.BID_COORDINATOR, None).members) == 2
    with pytest.raises(SettingRefused, match="cannot be named"):
        _save(admin, CompanyRole.BID_COORDINATOR, None, D1, other_admin)
    assert plain not in rd.eligible(CL) and plain in rd.eligible(CompanyRole.BID_COORDINATOR)


def test_second_reviewer_pool_excludes_nobody() -> None:
    """4D.3 "Second Reviewer pool excludes nobody": every holder may be in the pool, including
    people who fill other roles; "not the preparer" is checked per bid (Bid block)."""
    admin, _ = _signed_in("admin", Role.ADMINISTRATOR)
    reviewers = [
        _holder(admin, "r1", Designation.SECOND_REVIEWER),
        _holder(admin, "r2", Designation.SECOND_REVIEWER, Designation.CONTRACTS_LEAD),
        _holder(admin, "r3", Designation.SECOND_REVIEWER, Designation.BID_MANAGER),
        _holder(admin, "r4", Designation.SECOND_REVIEWER, Designation.AUTHORIZED_OFFICIAL),
    ]
    _save(admin, CL, None, D1, reviewers[1])
    _save(admin, AO, None, D1, reviewers[3])
    assert rd.eligible(SR) == reviewers
    _save(admin, SR, None, D1, *reviewers)
    assert rd.role_default(SR, None).members == tuple(str(u.pk) for u in reviewers)


def test_unit_row_wins_and_versions_by_effective_from() -> None:
    """Versioned by effective_from (4D.3); a unit's own row wins over the all-units row;
    business_unit is a ForeignKey to core.BusinessUnit (plan Q1, Q2)."""
    admin, _ = _signed_in("admin", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    a, b, c = (_holder(admin, n, Designation.ETHICS_REVIEWER) for n in ("e1", "e2", "e3"))
    er = CompanyRole.ETHICS_REVIEWER
    _save(admin, er, None, D1, a)
    _save(admin, er, "SAMPLE-A", D2, b)
    _save(admin, er, None, D3, c)  # a future version
    assert rd.role_default(er, "SAMPLE-A", date(2026, 3, 1)).members == (str(a.pk),)
    assert rd.role_default(er, "SAMPLE-A", D2).members == (str(b.pk),)
    assert rd.role_default(er, "SAMPLE-A", D3).members == (str(b.pk),)
    assert rd.role_default(er, None, D3).members == (str(c.pk),)
    assert rd.role_default(er, None, date(2025, 12, 31)).version is None
    assert [v.effective_from for v in rd.history(er, None)] == [D3, D1]
    assert RoleDefault._meta.get_field("unit").related_model is BusinessUnit


def test_lost_designation_reads_unknown() -> None:
    """A person who loses the designation is dropped when read; the row is unchanged (plan Q5)."""
    admin, _ = _signed_in("admin", Role.ADMINISTRATOR)
    official = _holder(admin, "official", Designation.AUTHORIZED_OFFICIAL)
    version = _save(admin, AO, None, D1, official)
    assert rd.setup_tasks() == []
    grant = DesignationGrant.objects.get(user=official, revoked_at__isnull=True)
    revoke_designation(admin, grant)
    now = rd.role_default(AO, None)
    assert now.members == () and now.dropped == (str(official.pk),) and not now.known
    assert rd.setup_tasks() != []
    assert RoleDefaultMember.objects.filter(role_default=version, user=official).exists()


def test_make_or_buy_approver_must_be_a_designation() -> None:
    """4D.3 "Make-or-buy approver ... Designation must exist" (Appendix B Q46)."""
    admin, _ = _signed_in("admin", Role.ADMINISTRATOR)
    assert defaults.value("Q46") == "The Bid Manager"
    assert defaults.make_or_buy_approver() is Designation.BID_MANAGER
    for bad in ("Nobody", "Estimator", "Bid Coordinator group", "The"):
        with pytest.raises(defaults.DefaultRefused, match="must be a designation"):
            defaults.change(admin, "Q46", bad, "SAMPLE")
    asked = defaults.change(admin, "Q46", "Pricing Approver", "SAMPLE")
    assert isinstance(asked, DefaultChangeRequest)  # Protected setting: second approval
    other, _ = _account("admin2", role=Role.ADMINISTRATOR)
    defaults.approve(other, asked.pk)
    assert defaults.make_or_buy_approver() is Designation.PRICING_APPROVER


def test_role_defaults_page_administrators_only_and_logged() -> None:
    """Administrators only; units from business_unit_choices(); every change logged; a role
    with nobody reads Unknown, never blank."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    user, user_client = _signed_in("user")
    _unit(admin, "SAMPLE-A")
    official = _holder(admin, "official", Designation.AUTHORIZED_OFFICIAL)
    assert user_client.get(PAGE).status_code == 403
    page = client.get(PAGE).content.decode()
    assert "SAMPLE SAMPLE-A (SAMPLE-A)" in page and "Unknown" in page
    form = {"role": AO, "unit": "SAMPLE-A", "effective_from": "2026-01-01", "reason": "SAMPLE"}
    assert client.post(PAGE, form | {"members": [str(user.pk)]}).status_code == 400
    assert client.post(PAGE, form | {"effective_from": "soon"}).status_code == 400
    assert client.post(PAGE, form | {"members": [str(official.pk)]}).status_code == 302
    version = RoleDefault.objects.get()
    assert version.unit_id == "SAMPLE-A" and version.changed_by == str(admin.pk)
    assert ChangeLog.objects.filter(
        record_type="core.RoleDefault", record_id=str(version.pk), reason="SAMPLE"
    ).exists()
    assert AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION, detail__action="role default Authorized Officials saved"
    ).exists()
    assert official.username in client.get(PAGE).content.decode()


def test_role_default_rows_never_changed_or_deleted() -> None:
    admin, _ = _signed_in("admin", Role.ADMINISTRATOR)
    official = _holder(admin, "official", Designation.AUTHORIZED_OFFICIAL)
    version = _save(admin, AO, None, D1, official)
    member = version.members.get()
    version.reason = "changed"
    with pytest.raises(CompanySettingChangeRefused):
        version.save()
    with pytest.raises(CompanySettingChangeRefused):
        version.delete()
    with pytest.raises(CompanySettingChangeRefused):
        member.delete()
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleDefault.objects.create(role="Estimator", effective_from=D1, reason="x", changed_by="1")
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleDefault.objects.create(role=AO, effective_from=D1, reason="", changed_by="1")
