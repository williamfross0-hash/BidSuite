"""Company settings: role defaults (4D.3 "Role defaults", 4D.6 role_default).

B15c3a (first part of B15c3, split 2026-11-28; plan approved under the standing approval of
all plans and recommendations).

- Five roles: Contracts Lead, Ethics Reviewer, Bid Coordinator group, Second Reviewer pool,
  Authorized Officials (4D.3). A row covers one business unit, or all units (unit None); a
  unit's own row wins over the all-units row for that unit (plan Q1).
- Each save is a new version for one role and scope with an effective_from and a reason;
  the latest version starting on or before a day is in effect (plan Q2). No version, or a
  version naming nobody, reads Unknown ("Unassigned = Unknown", 4D.3).
- Members are active User accounts holding the role's designation (4A); Contracts Lead and
  Ethics Reviewer name one person (plan Q3). The Second Reviewer pool excludes nobody: no
  holder is left out at company level (plan Q4).
- A member who later loses the designation is dropped when read, never by changing the row
  (plan Q5). The Authorized Official is required: while a unit has none in effect,
  setup_tasks() lists it (plan Q6); it does not block production mode.
- Administrators only; applies when saved, no second approval (plan Q7). Every save writes
  B12a change-log rows (person, reason) and an "Administrator action" event.

TODO(design): 4D.3 "Bid Coordinator group": 4A has no Bid Coordinator designation; any active
User account may be named (plan Q3).
TODO(design): 4D.3 "Second Reviewer pool excludes nobody, but per-bid assignment enforces 'not
the preparer'": the per-bid check is the Bid block's.
TODO(design): 4D.3 "steps needing them block": the steps (2, 3, 7, 9) read role_default().
"""

from dataclasses import dataclass
from datetime import date, datetime

from django.db import transaction
from django.db.models import F, QuerySet, Window
from django.db.models.functions import RowNumber
from django.utils import timezone

from app.core.access import DbRoleTable, is_administrator
from app.core.audit import audit_context, record_event
from app.core.companysettings import (
    AnyUser,
    SettingRefused,
    business_units,
    require_business_unit,
)
from app.core.contracts import Designation, Role
from app.core.models import AuditKind, CompanyRole, RoleDefault, RoleDefaultMember, User

DESIGNATION: dict[CompanyRole, Designation | None] = {
    CompanyRole.CONTRACTS_LEAD: Designation.CONTRACTS_LEAD,
    CompanyRole.ETHICS_REVIEWER: Designation.ETHICS_REVIEWER,
    CompanyRole.BID_COORDINATOR: None,  # no designation in 4A (plan Q3)
    CompanyRole.SECOND_REVIEWER: Designation.SECOND_REVIEWER,
    CompanyRole.AUTHORIZED_OFFICIAL: Designation.AUTHORIZED_OFFICIAL,
}
SINGLE = (CompanyRole.CONTRACTS_LEAD, CompanyRole.ETHICS_REVIEWER)  # one person (plan Q3)


@dataclass(frozen=True)
class Assignment:
    """A role default in effect for a unit on a day.

    members: person IDs still holding the designation; dropped: named but no longer holding
    it (plan Q5). known False = Unknown (no version, or nobody left)."""

    role: str
    unit: str | None
    version: RoleDefault | None
    members: tuple[str, ...]
    dropped: tuple[str, ...]

    @property
    def known(self) -> bool:
        return bool(self.members)


def _role(role: str) -> CompanyRole:
    if role not in CompanyRole.values:
        raise SettingRefused(f"{role!r} is not a 4D.3 role default", 404)
    return CompanyRole(role)


def _today(day: date | None) -> date:
    return day or timezone.localdate()


def qualifies(role: str, user: User) -> bool:
    """An account may be named: an active User account holding the role's designation."""
    if not user.is_active or user.role != Role.USER:
        return False
    designation = DESIGNATION[_role(role)]
    return designation is None or DbRoleTable().holds(str(user.pk), designation)


def eligible(role: str) -> list[User]:
    """The accounts the page offers for a role."""
    users = User.objects.filter(is_active=True, role=Role.USER).order_by("username")
    return [u for u in users if qualifies(role, u)]


def _scope(role: CompanyRole, unit: str | None) -> QuerySet[RoleDefault]:
    found = RoleDefault.objects.filter(role=role)
    return found.filter(unit__isnull=True) if unit is None else found.filter(unit_id=unit)


def history(role: str, unit: str | None) -> list[RoleDefault]:
    """Every version of a role and scope, newest start first."""
    return list(_scope(_role(role), unit).order_by("-effective_from", "-role_default_id"))


def version_in_effect(role: str, unit: str | None, day: date | None = None) -> RoleDefault | None:
    """The unit's own version in effect on a day, else the all-units version (plan Q1)."""
    role = _role(role)
    for scope in ([unit] if unit is not None else []) + [None]:
        found = (
            _scope(role, scope)
            .filter(effective_from__lte=_today(day))
            .order_by("-effective_from", "-role_default_id")
            .first()
        )
        if found is not None:
            return found
    return None


def role_default(role: str, unit: str | None, day: date | None = None) -> Assignment:
    """The role default in effect; Unknown when nobody holding the designation is named."""
    version = version_in_effect(role, unit, day)
    named = [] if version is None else [m.user for m in version.members.order_by("user_id")]
    members = tuple(str(u.pk) for u in named if qualifies(role, u))
    dropped = tuple(str(u.pk) for u in named if str(u.pk) not in members)
    return Assignment(role, unit, version, members, dropped)


def save_role_default(
    user: AnyUser,
    role: str,
    unit: str | None,
    effective_from: date,
    member_ids: list[str],
    reason: str,
) -> RoleDefault:
    """Save a new version (plan Q2, Q7). Administrators only; applies when saved."""
    if not is_administrator(user):
        raise SettingRefused("only an Administrator changes company settings", 403)
    me, role, reason = str(user.pk), _role(role), reason.strip()
    if not reason:
        raise SettingRefused("give a reason for the change")
    if unit is not None:
        require_business_unit(unit)
    ids = sorted(set(member_ids))
    if any(not i.isdigit() for i in ids):
        raise SettingRefused("choose accounts from the list")
    accounts = list(User.objects.filter(pk__in=ids))
    if len(accounts) != len(ids):
        raise SettingRefused("an account chosen does not exist")
    for account in accounts:
        if not qualifies(role, account):
            needs = DESIGNATION[role]
            raise SettingRefused(
                f"{account.username} cannot be named: a role default names active User accounts"
                + (f" holding the {needs} designation" if needs else "")
                + " (4A, 4D.3)"
            )
    if role in SINGLE and len(accounts) > 1:
        raise SettingRefused(f"the {role} is one person")
    with transaction.atomic(), audit_context(person=me, reason=reason):
        version = RoleDefault.objects.create(
            role=role, unit_id=unit, effective_from=effective_from, reason=reason, changed_by=me
        )
        for account in accounts:
            RoleDefaultMember.objects.create(role_default=version, user=account)
        action = f"role default {role} saved"
        record_event(
            AuditKind.ADMIN_ACTION,
            action,
            person=me,
            detail={
                "action": action,
                "role_default_id": version.role_default_id,
                "unit": unit or "all units",
                "effective_from": effective_from.isoformat(),
                "members": [str(a.pk) for a in accounts],
                "reason": reason,
            },
        )
        return version


def listing(day: date | None = None) -> list[Assignment]:
    """Each role for all units and for each active unit, as in effect on a day (the page)."""
    scopes: list[str | None] = [None] + [v.unit_id for v in business_units()]
    return [role_default(r, s, day) for r in CompanyRole.values for s in scopes]


def setup_tasks(at: datetime | None = None) -> list[str]:
    """The Authorized Official is required (4D.3): a setup task until one is in effect."""
    day = timezone.localdate(at) if at is not None else None
    role = CompanyRole.AUTHORIZED_OFFICIAL
    units = [v.unit_id for v in business_units(at)]
    if not units:
        if role_default(role, None, day).known:
            return []
        return ["Name an Authorized Official (Company settings: Role defaults)."]
    # Pick the version first. An explicitly unassigned unit overrides the all-units default.
    versions: dict[str | None, int] = dict(
        RoleDefault.objects.filter(role=role, effective_from__lte=_today(day))
        .annotate(
            position=Window(
                RowNumber(),
                partition_by="unit_id",
                order_by=[F("effective_from").desc(), F("role_default_id").desc()],
            )
        )
        .filter(position=1)
        .values_list("unit_id", "role_default_id")
    )
    qualified = set(
        RoleDefaultMember.objects.filter(
            role_default_id__in=versions.values(),
            user__is_active=True,
            user__role=Role.USER,
            user__designation_grants__designation=Designation.AUTHORIZED_OFFICIAL,
            user__designation_grants__revoked_at__isnull=True,
        ).values_list("role_default_id", flat=True)
    )
    assigned = {unit: version in qualified for unit, version in versions.items()}
    missing = [u for u in units if not assigned.get(u, assigned.get(None, False))]
    if not missing:
        return []
    return [
        "Name an Authorized Official (Company settings: Role defaults) for: " + ", ".join(missing)
    ]
