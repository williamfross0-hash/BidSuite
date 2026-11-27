"""Role table and permission checks (design 4A).

Every grant and revoke is logged (B12): change-log rows naming the Administrator and an
"Administrator action" audit event (11.1 "Administrator actions").
"""

from collections.abc import Callable
from functools import wraps

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.utils import timezone

from app.core.audit import audit_context, record_event
from app.core.contracts import BidTeamLookup, Designation, NotPermitted, Role
from app.core.models import AccountKind, AuditKind, DesignationGrant, GrantSource, User

_DESIGNATIONS = frozenset(d.value for d in Designation)


def person_id(user: User) -> str:
    """The person ID used in approval records: the primary key as a decimal string."""
    return str(user.pk)


def _account(person: str) -> User | None:
    if not person.isdecimal():
        return None
    return User.objects.filter(pk=int(person)).first()


def _is_active_role(user: AbstractBaseUser | AnonymousUser, role: Role) -> bool:
    return isinstance(user, User) and user.is_authenticated and user.is_active and user.role == role


def is_administrator(user: AbstractBaseUser | AnonymousUser) -> bool:
    """An active, signed-in account with the Administrator role."""
    return _is_active_role(user, Role.ADMINISTRATOR)


def is_user(user: AbstractBaseUser | AnonymousUser) -> bool:
    """An active, signed-in account with the User role."""
    return _is_active_role(user, Role.USER)


class DbRoleTable:
    """The database role table (implements app.core.contracts.RoleTable)."""

    def role_of(self, person: str) -> Role | None:
        account = _account(person)
        return None if account is None else Role(account.role)

    def designations_of(self, person: str) -> frozenset[Designation]:
        account = _account(person)
        if account is None or not account.is_active or account.role != Role.USER:
            return frozenset()
        values = DesignationGrant.objects.filter(user=account, revoked_at__isnull=True).values_list(
            "designation", flat=True
        )
        return frozenset(Designation(v) for v in values)

    def holds(self, person: str, designation: str) -> bool:
        if designation not in _DESIGNATIONS:
            return False
        return Designation(designation) in self.designations_of(person)


def grant_designation(by: User, to: User, designation: Designation) -> DesignationGrant:
    """An Administrator grants a designation to an active User account (4A)."""
    if not is_administrator(by):
        raise NotPermitted("only an Administrator grants designations")
    if to.role != Role.USER:
        raise NotPermitted("designations are granted to User accounts only")
    if to.account_kind == AccountKind.SSO:
        # B11b (accepted proposal Q6; 11.1): SSO accounts get designations from groups only.
        raise NotPermitted("SSO accounts get designations from their SSO groups")
    if not to.is_active:
        raise NotPermitted("the account is disabled")
    with transaction.atomic(), audit_context(person=person_id(by)):
        if DesignationGrant.objects.filter(
            user=to, designation=designation.value, revoked_at__isnull=True
        ).exists():
            raise NotPermitted("the account already holds this designation")
        grant = DesignationGrant.objects.create(
            user=to, designation=designation.value, granted_by=by, granted_at=timezone.now()
        )
        _admin_action(by, "grant designation", to, designation.value)
        return grant


def _admin_action(by: User, action: str, account: User, designation: str) -> None:
    record_event(
        AuditKind.ADMIN_ACTION,
        f"{action} {designation}: person {account.pk} by person {by.pk}",
        person=by.pk,
        detail={"action": action, "account": str(account.pk), "designation": designation},
    )


def revoke_designation(by: User, grant: DesignationGrant) -> DesignationGrant:
    """An Administrator revokes a grant; the grant is marked revoked, never deleted."""
    if not is_administrator(by):
        raise NotPermitted("only an Administrator revokes designations")
    if grant.revoked_at is not None:
        raise NotPermitted("the grant is already revoked")
    if grant.source == GrantSource.SSO_GROUPS:
        raise NotPermitted("grants from SSO groups change only with the account's groups")
    grant.revoked_by = by
    grant.revoked_at = timezone.now()
    with transaction.atomic(), audit_context(person=person_id(by)):
        grant.save(update_fields=["revoked_by", "revoked_at"])
        _admin_action(by, "revoke designation", grant.user, grant.designation)
    return grant


def can_open_bid(
    user: AbstractBaseUser | AnonymousUser, creator: str, bid_ref: str, teams: BidTeamLookup
) -> bool:
    """A User opens bids they created or are on the team of (4A).

    Administrators get False here: their read-only support view (every view
    logged) is built with the Bid record. TODO(design) 4A "View any bid read-only".
    """
    if not isinstance(user, User) or not is_user(user):
        return False
    me = person_id(user)
    return me == creator or teams.is_on_team(me, bid_ref)


def administrator_required(
    view: Callable[[HttpRequest], HttpResponse],
) -> Callable[[HttpRequest], HttpResponse]:
    """Page guard: signed-out visitors go to the sign-in page (B11a); a signed-in
    account that is not an active Administrator gets 403.
    """

    @wraps(view)
    def guarded(request: HttpRequest) -> HttpResponse:
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not is_administrator(request.user):
            raise PermissionDenied
        return view(request)

    return guarded
