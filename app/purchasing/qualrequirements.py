"""9.7 "a company setting, 'qualification requirements by package type'" (block B104).

An Administrator says, for each package kind (PO, Subcontract), which kinds of
qualification record (insurance, licence, safety record, bond, financial capacity, quality
approval, affidavit) its suppliers must hold, each with a reason. Every change is a new row;
the old row is marked superseded, never edited or deleted.

When a package is added (packages.add_package, or carried from the awarded scope), the
current requirements for its kind are recorded as its needs (9.7 package_qualification,
basis BASIS), so release check 4 (9.8) has something to check. needs_for() also adds them
to a package that existed before the setting was saved; it never removes a need already
recorded (a T1 row or an earlier setting), because 9.7 keeps every need with its basis.

TODO(design): 9.7 names the setting but no default: nothing is required until an
Administrator ticks a box (Unknown, never guessed). TODO(design): 9.7 does not say whether a
later change to the setting alters a package's recorded needs: it does not (a person adds
them with needs_for, or records a T1 row).
"""

from __future__ import annotations

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.db import transaction

from app.core.access import is_administrator
from app.core.audit import audit_context
from app.core.models import User
from app.purchasing.contracts import PackageKind
from app.purchasing.models import (
    PackageQualification,
    PoPackage,
    QualificationKind,
    QualificationRequirement,
)

BASIS = "Company setting: qualification requirements by package type"
SOURCE = "Qualification requirements"


class RequirementRefused(ValueError):
    """The change was refused; the message says why."""


def table() -> dict[tuple[str, str], QualificationRequirement]:
    """The current row of each (package kind, qualification kind) pair that has one."""
    rows = QualificationRequirement.objects.filter(superseded_by=None).order_by("created_at")
    return {(r.package_kind, r.kind): r for r in rows}


def required_kinds(package_kind: str) -> list[str]:
    current = table()
    return [
        k.value
        for k in QualificationKind
        if (r := current.get((package_kind, k.value))) and r.required
    ]


def save(user: AbstractBaseUser | AnonymousUser, ticked: set[tuple[str, str]], reason: str) -> int:
    """An Administrator saves the whole table: a new row for each pair whose answer
    changed. Returns how many rows were written."""
    if not isinstance(user, User) or not is_administrator(user):
        raise RequirementRefused("Only an Administrator changes the qualification requirements.")
    if not reason.strip():
        raise RequirementRefused("Give the reason for the change.")
    kinds = {k.value for k in PackageKind}
    quals = {k.value for k in QualificationKind}
    if any(p not in kinds or q not in quals for p, q in ticked):
        raise RequirementRefused("Choose package kinds and record kinds from the table.")
    written = 0
    with transaction.atomic(), audit_context(person=str(user.pk), source=SOURCE):
        current = table()
        for p in sorted(kinds):
            for q in sorted(quals):
                wanted = (p, q) in ticked
                old = current.get((p, q))
                if (old.required if old else False) == wanted:
                    continue
                row = QualificationRequirement.objects.create(
                    package_kind=p, kind=q, required=wanted, reason=reason.strip(),
                    created_by=user,
                )  # fmt: skip
                if old is not None:
                    old.superseded_by = row
                    old.updated_by = user
                    old.save(update_fields=["superseded_by", "updated_by", "updated_at"])
                written += 1
    return written


def needs_for(package: PoPackage, user: User) -> list[str]:
    """Record the setting's current needs on one package (9.7 package_qualification);
    returns the kinds newly recorded. Call inside the caller's audit context."""
    have = set(
        PackageQualification.objects.filter(
            bid_id=package.bid_id, package_id=package.package_id
        ).values_list("kind", flat=True)
    )
    added = []
    for kind in required_kinds(package.kind):
        if kind not in have:
            PackageQualification.objects.create(
                bid_id=package.bid_id, package_id=package.package_id, kind=kind,
                basis=BASIS, created_by=user,
            )  # fmt: skip
            added.append(kind)
    return added
