"""Company settings: approval threshold tiers and the production-mode switch (4D.3, 4D.6).

Design 4D.3 rows "Approval threshold tiers" and "Before an instance is switched to
production mode"; B15c1 (split of B15c, plan approved by the design owner 2026-11-28, all
recommendations).

- Tiers are kept per business unit as a set (Q2): tier 1 starts at 0 (Known zero), each
  lower bound equals the previous upper bound, every upper bound is above its lower bound,
  and only the last tier may have no upper limit (Not applicable). The approver must be one
  of the 4A designations (4D.3 "the approver designation must exist"). Bounds hold values;
  Unknown is not a bound - a unit with no set is "thresholds Unknown".
- Approval limits are a protected setting (Appendix B; Q3): an Administrator asks for a set,
  and it takes effect only when the Compliance Officer or another Administrator approves it.
  The asker may withdraw; a decline needs a reason. One pending set per unit.
- An instance starts in test mode. An Administrator switches it to production with a
  reason; that is refused while there is no active unit or any active unit has no tiers in
  effect (AT-C13). Until then setup_tasks() lists the blocking task for the Administrator
  dashboard. There is no switch back to test (Q1).
- Every change gets B12a change-log rows with person and reason; approvals and the switch
  also write an "Administrator action" audit event.

TODO(design): 4D.3 "Ranges contiguous and non-overlapping" does not say which tier an amount
equal to a bound belongs to; tier_for() treats the lower bound as inside the tier (Q2).
TODO(design): 4D.3 "the installer ... show a blocking setup task": the installer's display is
the installer block's; this block shows it on the Administrator dashboard only (Q1).
TODO(design): 4D.3 names no way back from production to test mode, and no rule for a unit
added after the switch; such a unit shows in setup_tasks() until its tiers are approved.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import cast

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from app.core import roledefaults
from app.core.access import DbRoleTable, is_administrator
from app.core.audit import audit_context, record_event
from app.core.companysettings import (
    AnyUser,
    SettingRefused,
    business_units,
    require_business_unit,
)
from app.core.contracts import Designation
from app.core.models import (
    AuditKind,
    InstanceMode,
    InstanceModeKind,
    RequestStatus,
    ThresholdTier,
    ThresholdTierSet,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

MAX_TIERS = 10  # rows offered on the page (build choice)
AMOUNT_RE = re.compile(r"[0-9]{1,14}(\.[0-9]{1,4})?\Z")  # fits numeric(18,4)
FIRST_LOWER = "tier 1 starts at 0"
NO_UPPER = "no upper limit"


@dataclass(frozen=True)
class TierInput:
    lower: Tracked
    upper: Tracked
    approver: str


def bounds(tier: ThresholdTier) -> tuple[Tracked, Tracked]:
    """The tier's lower and upper bound as Tracked values (5.1)."""
    lower = getattr(tier, "lower_amount")  # noqa: B009 (TrackedField property)
    upper = getattr(tier, "upper_amount")  # noqa: B009
    return cast(Tracked, lower), cast(Tracked, upper)


def _now(at: datetime | None) -> datetime:
    return timezone.now() if at is None else at


def _admin(user: AnyUser) -> str:
    if not is_administrator(user):
        raise SettingRefused("only an Administrator asks for a threshold change", 403)
    return str(user.pk)


def can_view(user: AnyUser) -> bool:
    """Administrators and Compliance Officers (the approvers) open the threshold pages."""
    pid = str(user.pk) if user.is_authenticated else ""
    return is_administrator(user) or DbRoleTable().holds(pid, Designation.COMPLIANCE_OFFICER)


# --- reading ---


def _effective_sets(at: datetime | None) -> QuerySet[ThresholdTierSet]:
    when = _now(at)
    return ThresholdTierSet.objects.filter(
        Q(superseded_at__isnull=True) | Q(superseded_at__gt=when),
        status=RequestStatus.APPROVED,
        effective_from__lte=when,
    )


def current_set(code: str, at: datetime | None = None) -> ThresholdTierSet | None:
    return _effective_sets(at).filter(unit_id=code).order_by("-effective_from").first()


def tiers_in_effect(code: str, at: datetime | None = None) -> list[ThresholdTier]:
    """The unit's tiers at a moment; [] means thresholds Unknown (4D.3 default if skipped)."""
    found = current_set(code, at)
    return [] if found is None else list(found.tiers.order_by("tier_no"))


def tier_for(code: str, amount: Decimal, at: datetime | None = None) -> ThresholdTier | None:
    """The tier an amount falls in (lower bound inside, upper outside; TODO(design) Q2)."""
    for tier in tiers_in_effect(code, at):
        lower, up = bounds(tier)
        low = lower.value
        if low is not None and amount >= low:
            if up.marker is Marker.NOT_APPLICABLE or (up.value is not None and amount < up.value):
                return tier
    return None


def history(code: str) -> list[ThresholdTierSet]:
    return list(ThresholdTierSet.objects.filter(unit_id=code).order_by("-requested_at", "-pk"))


def pending_sets() -> list[ThresholdTierSet]:
    return list(
        ThresholdTierSet.objects.filter(status=RequestStatus.PENDING).order_by("requested_at")
    )


def units_without_tiers(at: datetime | None = None) -> list[str]:
    covered = set(_effective_sets(at).values_list("unit_id", flat=True))
    return [u.unit_id for u in business_units(at) if u.unit_id not in covered]


# --- asking for, approving, declining, withdrawing ---


def _amount(text: str, what: str) -> Decimal:
    text = text.strip().replace(",", "")
    if not AMOUNT_RE.match(text):
        raise SettingRefused(f"{what}: enter an amount in dollars, for example 250000")
    return Decimal(text)


def tiers_from_form(data: Mapping[str, str]) -> list[TierInput]:
    """Rows lower_N, upper_N, approver_N (N = 1..MAX_TIERS); fully blank rows are skipped.
    A blank upper bound means "no upper limit" (allowed on the last tier only)."""
    tiers: list[TierInput] = []
    for n in range(1, MAX_TIERS + 1):
        lower, upper = data.get(f"lower_{n}", "").strip(), data.get(f"upper_{n}", "").strip()
        approver = data.get(f"approver_{n}", "").strip()
        if not (lower or upper or approver):
            continue
        no = len(tiers) + 1
        low = _amount(lower, f"tier {no} lower bound")
        tiers.append(
            TierInput(
                Tracked.known_zero(FIRST_LOWER) if low == 0 else Tracked(low, Marker.NONE),
                Tracked.not_applicable(NO_UPPER)
                if not upper
                else Tracked(_amount(upper, f"tier {no} upper bound"), Marker.NONE),
                approver,
            )
        )
    return tiers


def validate(tiers: list[TierInput]) -> None:
    """4D.3: ranges contiguous and non-overlapping; the approver designation must exist."""
    if not tiers:
        raise SettingRefused("enter at least one tier")
    designations = {d.value for d in Designation}
    for no, tier in enumerate(tiers, start=1):
        if tier.approver not in designations:
            raise SettingRefused(f"tier {no}: the approver designation does not exist")
        low, up = tier.lower, tier.upper
        if low.marker not in (Marker.NONE, Marker.KNOWN_ZERO) or low.value is None:
            raise SettingRefused(f"tier {no}: the lower bound must be an amount")
        if no == 1 and low.value != 0:
            raise SettingRefused("tier 1 must start at 0, so the ranges leave no gap")
        if no > 1:
            before = tiers[no - 2].upper
            if before.value != low.value:
                raise SettingRefused(
                    f"tier {no} must start where tier {no - 1} ends (no gap or overlap)"
                )
        if up.marker is Marker.NOT_APPLICABLE:
            if no != len(tiers):
                raise SettingRefused(f"tier {no}: only the last tier may have no upper limit")
        elif up.marker is not Marker.NONE or up.value is None or up.value <= low.value:
            raise SettingRefused(f"tier {no}: the upper bound must be above the lower bound")


def _same(tiers: list[TierInput], existing: list[ThresholdTier]) -> bool:
    return len(tiers) == len(existing) and all(
        (t.lower, t.upper, t.approver) == (*bounds(e), e.approver_designation)
        for t, e in zip(tiers, existing, strict=True)
    )


def request_tiers(
    user: AnyUser, code: str, tiers: list[TierInput], reason: str
) -> ThresholdTierSet:
    """Ask for a new tier set for a unit; it waits for a second person's approval (Q3)."""
    me = _admin(user)
    reason = reason.strip()
    if not reason:
        raise SettingRefused("a change needs a reason")
    require_business_unit(code)
    validate(tiers)
    with transaction.atomic(), audit_context(person=me, reason=reason):
        waiting = ThresholdTierSet.objects.select_for_update().filter(
            unit_id=code, status=RequestStatus.PENDING
        )
        if waiting.first() is not None:
            raise SettingRefused(f"a threshold change for {code} is already waiting", 409)
        if _same(tiers, tiers_in_effect(code)):
            raise SettingRefused("these tiers are already in effect")
        new = ThresholdTierSet.objects.create(unit_id=code, reason=reason, requested_by=me)
        for no, tier in enumerate(tiers, start=1):
            row = ThresholdTier(tier_set=new, tier_no=no, approver_designation=tier.approver)
            setattr(row, "lower_amount", tier.lower)  # noqa: B010
            setattr(row, "upper_amount", tier.upper)  # noqa: B010
            row.save()
        return new


def _pending(set_id: int) -> ThresholdTierSet:
    found = ThresholdTierSet.objects.select_for_update().filter(pk=set_id).first()
    if found is None:
        raise SettingRefused("no such threshold change", 404)
    if found.status != RequestStatus.PENDING:
        raise SettingRefused(f"this change is already {found.status.lower()}", 409)
    return found


def _decider(user: AnyUser, found: ThresholdTierSet) -> str:
    me = str(user.pk) if user.is_authenticated else ""
    if not (is_administrator(user) or DbRoleTable().holds(me, Designation.COMPLIANCE_OFFICER)):
        raise SettingRefused(
            "only the Compliance Officer or another Administrator decides a threshold change", 403
        )
    if me == found.requested_by:
        raise SettingRefused("the person who asked for a change cannot decide it", 403)
    return me


def approve(user: AnyUser, set_id: int) -> ThresholdTierSet:
    """Second-person approval: the set takes effect now and the older set is superseded."""
    with transaction.atomic():
        found = _pending(set_id)
        me = _decider(user, found)
        with audit_context(person=me, reason=found.reason):
            now = timezone.now()
            old = current_set(found.unit_id, now)
            if old is not None:
                old.superseded_at = now
                old.save()
            found.status, found.decided_by, found.decided_at = RequestStatus.APPROVED, me, now
            found.effective_from = now
            found.save()
            record_event(
                AuditKind.ADMIN_ACTION,
                f"threshold tiers for {found.unit_id} approved by person {me}",
                person=me,
                detail={
                    "action": "threshold tiers approved",
                    "unit": found.unit_id,
                    "set_id": found.pk,
                    "requested_by": found.requested_by,
                },
            )
            return found


def decline(user: AnyUser, set_id: int, reason: str) -> ThresholdTierSet:
    reason = reason.strip()
    if not reason:
        raise SettingRefused("a decline needs a reason")
    with transaction.atomic():
        found = _pending(set_id)
        me = _decider(user, found)
        with audit_context(person=me, reason=reason):
            found.status, found.decided_by = RequestStatus.DECLINED, me
            found.decided_at, found.decision_reason = timezone.now(), reason
            found.save()
            return found


def withdraw(user: AnyUser, set_id: int) -> ThresholdTierSet:
    with transaction.atomic():
        found = _pending(set_id)
        me = str(user.pk) if user.is_authenticated else ""
        if me != found.requested_by or not is_administrator(user):
            raise SettingRefused("only the person who asked for a change withdraws it", 403)
        with audit_context(person=me, reason="withdrawn by the requester"):
            found.status, found.decided_by = RequestStatus.WITHDRAWN, me
            found.decided_at = timezone.now()
            found.save()
            return found


# --- production mode ---


def instance_mode(at: datetime | None = None) -> InstanceMode:
    when = _now(at)
    found = (
        InstanceMode.objects.filter(effective_from__lte=when)
        .filter(Q(superseded_at__isnull=True) | Q(superseded_at__gt=when))
        .order_by("-version")
        .first()
    )
    if found is None:  # migration core 0010 seeds version 1
        raise SettingRefused("the instance mode is missing", 500)
    return found


def mode_history() -> list[InstanceMode]:
    return list(InstanceMode.objects.order_by("-version"))


def blocking_tasks(at: datetime | None = None) -> list[str]:
    """The setup tasks that block production mode: threshold tiers (4D.3, AT-C13)."""
    tasks: list[str] = []
    if not business_units(at):
        tasks.append("Add at least one business unit, then enter its approval threshold tiers.")
    missing = units_without_tiers(at)
    if missing:
        tasks.append(
            "Enter approval threshold tiers (and have them approved) for: " + ", ".join(missing)
        )
    return tasks


def setup_tasks(at: datetime | None = None) -> list[str]:
    """Setup tasks for the Administrator dashboard: blocking_tasks() plus a missing
    Authorized Official (B15c3a; 4D.3 "Required: Authorized Official"), which does not block
    production mode (B15c3a plan Q6)."""
    return blocking_tasks(at) + roledefaults.setup_tasks(at)


def switch_to_production(user: AnyUser, reason: str) -> InstanceMode:
    """Switch to production mode (AT-C13): refused while any unit lacks threshold tiers."""
    me = _admin(user)
    reason = reason.strip()
    if not reason:
        raise SettingRefused("a change needs a reason")
    with transaction.atomic(), audit_context(person=me, reason=reason):
        old = InstanceMode.objects.select_for_update().get(pk=instance_mode().pk)
        if old.mode == InstanceModeKind.PRODUCTION:
            raise SettingRefused("the instance is already in production mode", 409)
        tasks = blocking_tasks()
        if tasks:
            raise SettingRefused("production mode needs threshold tiers first: " + tasks[0], 409)
        now = timezone.now()
        old.superseded_at = now
        old.save()
        new = InstanceMode.objects.create(
            version=old.version + 1,
            mode=InstanceModeKind.PRODUCTION,
            effective_from=now,
            changed_by=me,
            reason=reason,
        )
        record_event(
            AuditKind.ADMIN_ACTION,
            f"instance switched to production mode by person {me}",
            person=me,
            detail={"action": "production mode switched on", "version": new.version},
        )
        return new
