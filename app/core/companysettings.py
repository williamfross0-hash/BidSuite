"""Company settings: business units, locations, Item ID prefixes and work types.

Design 1A, 4B, 4D.3; B15b (split of B15b plan approved by the design owner 2026-11-28,
Q1-Q10 as recommended; the cost-code system is B15e).

- Business units come only from company settings (1A). business_units() and
  business_unit_choices() are the list every business_unit field shows;
  require_business_unit() refuses a code that is not in company settings or is inactive.
  Later blocks' business_unit columns are ForeignKeys to core.BusinessUnit (plan Q2).
- Each unit has one location text (Q4) and one Item ID prefix for its service-quote items,
  default SVC (4B "SVC- for service quotes"; Q3). Construction items keep the 6.2
  cost-code package prefix. Prefixes need not be unique: Item IDs are unique per bid.
- Units are never deleted; an inactive unit leaves every new list (Q6).
- Work types: construction bids and service quotes, both on at install (4B). Only an
  Administrator switches one, with a reason; the last one on cannot be switched off (Q7).
  Each switch writes an "Administrator action" audit event (1A "with an audit entry").
- Every change is a new version (4D.3 "versioned (effective_from)") and gets B12a change-log
  rows with the person and reason. Changes apply when saved (Q8). Pages: Administrators only.

TODO(design): AT-G3 "entered at install": the installer asks no business units (4B row
"Business units ... Install"); an installer answer for them is the installer block's (Q10).
TODO(design): 1A "A work type that is off hides its bid-start choice, its templates (for
service quotes, T5-S and T12-S), its AI tasks and its forms": the owning blocks call
work_type_enabled(); the Master Library hide waits for work-type tags on entries (B14, Q9).
TODO(design): 6.2 "The package prefix comes from the cost-code system": B15e.
"""

import re
from datetime import datetime

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.db import transaction
from django.utils import timezone

from app.core.access import is_administrator
from app.core.audit import audit_context, record_event
from app.core.models import (
    AuditKind,
    BusinessUnit,
    BusinessUnitVersion,
    WorkType,
    WorkTypeSetting,
)

AnyUser = AbstractBaseUser | AnonymousUser
CODE_RE = re.compile(r"[A-Z0-9-]{1,16}\Z")  # plan Q5 (build choice)
PREFIX_RE = re.compile(r"[A-Z0-9]{1,8}\Z")  # plan Q5; shown with a trailing "-"
SERVICE_PREFIX = "SVC"  # 4B "SVC- for service quotes"; plan Q3


class SettingRefused(Exception):
    """A refused company settings action; status is the HTTP status the page returns."""

    def __init__(self, reason: str, status: int = 400) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


def _admin(user: AnyUser) -> str:
    if not is_administrator(user):
        raise SettingRefused("only an Administrator changes company settings", 403)
    return str(user.pk)


def _now(at: datetime | None) -> datetime:
    return timezone.now() if at is None else at


# --- business units ---


def _unit_versions(at: datetime | None) -> dict[str, BusinessUnitVersion]:
    """The version of every unit in effect at a moment (latest version not after it)."""
    rows = BusinessUnitVersion.objects.filter(effective_from__lte=_now(at)).order_by(
        "unit_id", "version"
    )
    return {row.unit_id: row for row in rows}


def business_units(
    at: datetime | None = None, *, include_inactive: bool = False
) -> list[BusinessUnitVersion]:
    """Units in effect at a moment, by code; inactive ones only when asked (Q6)."""
    rows = sorted(_unit_versions(at).values(), key=lambda v: v.unit_id)
    return [v for v in rows if include_inactive or v.active]


def business_unit_choices(at: datetime | None = None) -> list[tuple[str, str]]:
    """(code, label) pairs for every business_unit list (AT-G3)."""
    return [(v.unit_id, f"{v.name} ({v.unit_id})") for v in business_units(at)]


def require_business_unit(code: str, at: datetime | None = None) -> BusinessUnitVersion:
    """The unit's version in effect; refuses a code not in company settings, or inactive."""
    row = _unit_versions(at).get(code)
    if row is None:
        raise SettingRefused(f"business unit {code!r} is not in company settings")
    if not row.active:
        raise SettingRefused(f"business unit {code} is inactive")
    return row


def unit_history(code: str) -> list[BusinessUnitVersion]:
    if not BusinessUnit.objects.filter(code=code).exists():
        raise SettingRefused(f"business unit {code!r} is not in company settings", 404)
    return list(BusinessUnitVersion.objects.filter(unit_id=code).order_by("-version"))


def _unit_fields(name: str, location: str, prefix: str, reason: str) -> tuple[str, ...]:
    name, location, reason = name.strip(), location.strip(), reason.strip()
    prefix = prefix.strip().removesuffix("-") or SERVICE_PREFIX
    if not name:
        raise SettingRefused("enter the unit's name")
    if not PREFIX_RE.match(prefix):
        raise SettingRefused("the Item ID prefix is 1 to 8 capital letters or digits")
    if not reason:
        raise SettingRefused("a change needs a reason")
    return name, location, prefix, reason


def add_unit(
    user: AnyUser, code: str, name: str, location: str, prefix: str, reason: str
) -> BusinessUnitVersion:
    """Enter a new business unit (version 1)."""
    me = _admin(user)
    code = code.strip()
    if not CODE_RE.match(code):
        raise SettingRefused("the unit code is 1 to 16 capital letters, digits or hyphens")
    name, location, prefix, reason = _unit_fields(name, location, prefix, reason)
    with transaction.atomic(), audit_context(person=me, reason=reason):
        if BusinessUnit.objects.select_for_update().filter(code=code).exists():
            raise SettingRefused(f"business unit {code} already exists", 409)
        unit = BusinessUnit.objects.create(code=code, created_by=me)
        return BusinessUnitVersion.objects.create(
            unit=unit,
            version=1,
            name=name,
            location=location,
            item_id_prefix=prefix,
            changed_by=me,
            reason=reason,
        )


def change_unit(
    user: AnyUser,
    code: str,
    name: str,
    location: str,
    prefix: str,
    active: bool,
    reason: str,
) -> BusinessUnitVersion:
    """Save a new version of a unit; its code never changes."""
    me = _admin(user)
    name, location, prefix, reason = _unit_fields(name, location, prefix, reason)
    with transaction.atomic(), audit_context(person=me, reason=reason):
        old = (
            BusinessUnitVersion.objects.select_for_update()
            .filter(unit_id=code)
            .order_by("-version")
            .first()
        )
        if old is None:
            raise SettingRefused(f"business unit {code!r} is not in company settings", 404)
        if (old.name, old.location, old.item_id_prefix, old.active) == (
            name,
            location,
            prefix,
            active,
        ):
            raise SettingRefused("nothing changed")
        now = timezone.now()
        old.superseded_at = now
        old.save()
        return BusinessUnitVersion.objects.create(
            unit_id=code,
            version=old.version + 1,
            name=name,
            location=location,
            item_id_prefix=prefix,
            active=active,
            effective_from=now,
            changed_by=me,
            reason=reason,
        )


# --- work types ---


def work_types(at: datetime | None = None) -> dict[WorkType, WorkTypeSetting]:
    """The setting of each work type in effect at a moment (both seeded by migration 0008)."""
    rows = WorkTypeSetting.objects.filter(effective_from__lte=_now(at)).order_by(
        "work_type", "version"
    )
    return {WorkType(row.work_type): row for row in rows}


def work_type_enabled(work_type: WorkType, at: datetime | None = None) -> bool:
    """True if the work type is on. Owning blocks hide the other path with this (1A, Q9)."""
    row = work_types(at).get(work_type)
    return row is not None and row.enabled


def work_type_history(work_type: WorkType) -> list[WorkTypeSetting]:
    return list(WorkTypeSetting.objects.filter(work_type=work_type).order_by("-version"))


def switch_work_type(
    user: AnyUser, work_type: WorkType, enabled: bool, reason: str
) -> WorkTypeSetting:
    """Switch a work type on or off (1A, AT-G2 Administrator part), with an audit entry."""
    me = _admin(user)
    reason = reason.strip()
    if not reason:
        raise SettingRefused("a change needs a reason")
    with transaction.atomic(), audit_context(person=me, reason=reason):
        rows = {
            row.work_type: row
            for row in WorkTypeSetting.objects.select_for_update().order_by("version")
        }
        old = rows[work_type]
        if old.enabled == enabled:
            raise SettingRefused(f"{work_type} is already {'on' if enabled else 'off'}")
        if not enabled and not any(r.enabled for wt, r in rows.items() if wt != work_type):
            raise SettingRefused("at least one work type stays on (no bid could start)", 409)
        now = timezone.now()
        old.superseded_at = now
        old.save()
        new = WorkTypeSetting.objects.create(
            work_type=work_type,
            version=old.version + 1,
            enabled=enabled,
            effective_from=now,
            changed_by=me,
            reason=reason,
        )
        state = "on" if enabled else "off"
        record_event(
            AuditKind.ADMIN_ACTION,
            f"work type {work_type} switched {state} by person {me}",
            person=me,
            detail={"action": "work type switched", "work_type": work_type, "enabled": enabled},
        )
        return new
