"""Company settings: Takeoff intake defaults (8.1 step 1, 8.3b; B67a).

One optional company answer per intake question (8.3b "for example 'All divisions shown' for
Scope"); a blank default makes the question mandatory on every bid. The company scale-check
tolerance is Unknown until the company sets one (8.3b); it is kept as a fraction of the
written value, as B34 stores it, and shown as a percentage on the page (B67b).

Each save is a new version with a reason (4D.3 "All company settings are versioned"); the older
one is marked superseded; B12a change-log rows and an "Administrator action" event are written.
Administrators only (B15b Q8). The page is B67b's.
"""

from collections.abc import Mapping
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context, record_event
from app.core.companysettings import AnyUser, SettingRefused, _admin, _now
from app.core.models import AuditKind, IntakeDefaultVersion
from app.rules.tracked import Tracked

UNSET = "company scale-check tolerance not set (8.3b)"


def current(at: datetime | None = None) -> IntakeDefaultVersion | None:
    """The defaults version in effect at a moment (None: no defaults saved)."""
    return (
        IntakeDefaultVersion.objects.filter(effective_from__lte=_now(at))
        .order_by("-version")
        .first()
    )


def answers(at: datetime | None = None) -> dict[str, str]:
    """Question key → company default answer; questions with a blank default are left out."""
    row = current(at)
    return {} if row is None else {k: str(v) for k, v in row.answers.items() if str(v).strip()}


def scale_tolerance(at: datetime | None = None) -> Tracked:
    """The company scale-check tolerance (a fraction), Unknown until set (8.3b)."""
    row = current(at)
    if row is None:
        return Tracked.unknown(UNSET)
    value: Tracked = getattr(row, "scale_tolerance")  # noqa: B009
    return value


def set_defaults(
    user: AnyUser,
    answers_by_key: Mapping[str, str],
    tolerance: Tracked,
    reason: str,
    *,
    known_keys: frozenset[str],
) -> IntakeDefaultVersion:
    """Save a new version. known_keys is the intake question list (the takeoff module owns it);
    an unknown key is refused. Blank answers are dropped (a blank default = no default)."""
    me = _admin(user)
    reason = reason.strip()
    if not reason:
        raise SettingRefused("a change needs a reason")
    if unknown := sorted(set(answers_by_key) - known_keys):
        raise SettingRefused(f"not an intake question: {', '.join(unknown)}")
    if tolerance.value is not None and not 0 < tolerance.value < 1:
        raise SettingRefused("the scale-check tolerance must be above 0% and below 100%")
    kept = {k: v.strip() for k, v in sorted(answers_by_key.items()) if v.strip()}
    with transaction.atomic(), audit_context(person=me, reason=reason):
        now = timezone.now()
        old = IntakeDefaultVersion.objects.select_for_update().order_by("-version").first()
        if old is not None:
            old.superseded_at = now
            old.save()
        new = IntakeDefaultVersion(
            version=1 if old is None else old.version + 1,
            answers=kept,
            effective_from=now,
            changed_by=me,
            reason=reason,
        )
        setattr(new, "scale_tolerance", tolerance)  # noqa: B010
        new.save()
        record_event(
            AuditKind.ADMIN_ACTION,
            f"takeoff intake defaults saved (v{new.version}) by person {me}",
            person=me,
            detail={"action": "takeoff intake defaults changed", "questions": sorted(kept)},
        )
        return new
