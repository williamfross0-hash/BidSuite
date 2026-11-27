"""B10: accounts, roles, designations and permission checks (design 4A, AT-W1).

All accounts are SAMPLE accounts with invented names.
"""

from dataclasses import dataclass, field
from datetime import date

import pytest
from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone

from app.core.access import (
    DbRoleTable,
    can_open_bid,
    grant_designation,
    is_administrator,
    person_id,
    revoke_designation,
)
from app.core.contracts import BidTeamLookup, Designation, NotPermitted, Role, RoleTable
from app.core.models import DesignationGrant, User
from app.rules.approvals import ApprovalRecord, AuthorityLookup, has_authority

ADMIN_URL = "/administration/"


def _user(name: str, role: Role = Role.USER, active: bool = True) -> User:
    user = User.objects.create_user(
        username=f"sample-{name}",
        role=role.value,
        is_active=active,
    )
    # B11a: a local account reaches pages only after enrolling an authenticator app.
    TOTP.activate(user, generate_totp_secret())
    return user


@dataclass
class SampleTeams:
    members: set[tuple[str, str]] = field(default_factory=set)

    def is_on_team(self, person: str, bid_ref: str) -> bool:
        return (person, bid_ref) in self.members


@pytest.mark.django_db
def test_at_w1_role_separation() -> None:
    """AT-W1: Users cannot open Administration; Administrators cannot approve without one."""
    admin = _user("admin", Role.ADMINISTRATOR)
    user = _user("estimator")
    table = DbRoleTable()

    client = Client()
    client.force_login(user)
    assert client.get(ADMIN_URL).status_code == 403
    client.force_login(admin)
    assert client.get(ADMIN_URL).status_code == 200

    for designation in Designation:
        assert not table.holds(person_id(admin), designation)
    # An Administrator cannot be granted a designation on the Administrator account.
    with pytest.raises(NotPermitted):
        grant_designation(admin, admin, Designation.PRICING_APPROVER)
    record = _record(person_id(admin), Designation.PRICING_APPROVER)
    assert not has_authority(record, table)

    # The same rule through a User account: approval needs the granted designation.
    user_record = _record(person_id(user), Designation.PRICING_APPROVER)
    assert not has_authority(user_record, table)
    grant_designation(admin, user, Designation.PRICING_APPROVER)
    assert has_authority(user_record, table)


def _record(person: str, designation: Designation) -> ApprovalRecord:
    return ApprovalRecord(
        action="SAMPLE price approval",
        person=person,
        official_name="SAMPLE Official",
        designation=designation.value,
        on=date(2026, 11, 27),
        evidence_file="SAMPLE-evidence.pdf",
    )


@pytest.mark.django_db
def test_signed_out_visitor_goes_to_sign_in() -> None:
    # B11a: signed-out visitors are sent to the sign-in page instead of a 403.
    response = Client().get(ADMIN_URL)
    assert response.status_code == 302
    assert response["Location"].startswith("/accounts/login/")


@pytest.mark.django_db
def test_disabled_administrator_cannot_open_administration_or_grant() -> None:
    admin = _user("old-admin", Role.ADMINISTRATOR, active=False)
    user = _user("estimator")
    assert not is_administrator(admin)
    with pytest.raises(NotPermitted):
        grant_designation(admin, user, Designation.BID_MANAGER)


@pytest.mark.django_db
def test_user_cannot_grant_designations() -> None:
    a, b = _user("a"), _user("b")
    with pytest.raises(NotPermitted):
        grant_designation(a, b, Designation.BID_MANAGER)


@pytest.mark.django_db
def test_grant_revoke_and_disable() -> None:
    admin = _user("admin", Role.ADMINISTRATOR)
    user = _user("officer")
    table = DbRoleTable()
    pid = person_id(user)
    grant = grant_designation(admin, user, Designation.COMPLIANCE_OFFICER)
    assert table.holds(pid, "Compliance Officer")  # B09's spelling
    assert table.designations_of(pid) == frozenset({Designation.COMPLIANCE_OFFICER})
    with pytest.raises(NotPermitted):
        grant_designation(admin, user, Designation.COMPLIANCE_OFFICER)

    user.is_active = False
    user.save()
    assert not table.holds(pid, Designation.COMPLIANCE_OFFICER)
    user.is_active = True
    user.save()

    revoke_designation(admin, grant)
    assert not table.holds(pid, Designation.COMPLIANCE_OFFICER)
    assert DesignationGrant.objects.filter(pk=grant.pk).exists()  # marked, never deleted
    with pytest.raises(NotPermitted):
        revoke_designation(admin, grant)
    grant_designation(admin, user, Designation.COMPLIANCE_OFFICER)  # a new grant after revoke
    assert table.holds(pid, Designation.COMPLIANCE_OFFICER)


@pytest.mark.django_db
def test_role_change_to_administrator_drops_designations() -> None:
    admin = _user("admin", Role.ADMINISTRATOR)
    user = _user("manager")
    grant_designation(admin, user, Designation.BID_MANAGER)
    user.role = Role.ADMINISTRATOR.value
    user.save()
    assert not DbRoleTable().holds(person_id(user), Designation.BID_MANAGER)


@pytest.mark.django_db
def test_holds_refuses_unknown_person_and_designation() -> None:
    table = DbRoleTable()
    assert not table.holds("99999", Designation.BID_MANAGER)
    assert not table.holds("sample-name", Designation.BID_MANAGER)
    assert table.role_of("99999") is None
    user = _user("u")
    assert table.role_of(person_id(user)) is Role.USER
    assert not table.holds(person_id(user), "Chief Estimator")  # not a 4A designation


@pytest.mark.django_db
def test_database_constraints() -> None:
    admin = _user("admin", Role.ADMINISTRATOR)
    user = _user("u")
    now = timezone.now()
    with pytest.raises(IntegrityError), transaction.atomic():
        DesignationGrant.objects.create(
            user=user, designation="Chief Estimator", granted_by=admin, granted_at=now
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        DesignationGrant.objects.create(
            user=user,
            designation="Bid Manager",
            granted_by=admin,
            granted_at=now,
            revoked_at=now,
        )
    DesignationGrant.objects.create(
        user=user, designation="Bid Manager", granted_by=admin, granted_at=now
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        DesignationGrant.objects.create(
            user=user, designation="Bid Manager", granted_by=admin, granted_at=now
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.filter(pk=user.pk).update(role="Superuser")


@pytest.mark.django_db
def test_can_open_bid_creator_or_team_only() -> None:
    creator, member, other = _user("creator"), _user("member"), _user("other")
    admin = _user("admin", Role.ADMINISTRATOR)
    teams = SampleTeams({(person_id(member), "SAMPLE-BID-1")})
    owner = person_id(creator)
    assert can_open_bid(creator, owner, "SAMPLE-BID-1", teams)
    assert can_open_bid(member, owner, "SAMPLE-BID-1", teams)
    assert not can_open_bid(member, owner, "SAMPLE-BID-2", teams)
    assert not can_open_bid(other, owner, "SAMPLE-BID-1", teams)
    assert not can_open_bid(admin, person_id(admin), "SAMPLE-BID-1", teams)


def test_contract_types_match() -> None:
    table: RoleTable = DbRoleTable()
    authority: AuthorityLookup = table
    teams: BidTeamLookup = SampleTeams()
    assert authority is table and teams is not None
    assert [d.value for d in Designation] == [
        "Bid Manager",
        "Pricing Approver",
        "Second Reviewer",
        "Authorized Official",
        "Contracts Lead",
        "Ethics Reviewer",
        "Compliance Officer",
        "Quality Reviewer",
    ]
