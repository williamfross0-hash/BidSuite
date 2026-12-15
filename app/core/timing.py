"""Company timing settings and the company-side missing-inputs list (design 4D.3, 7.3, 9.8;
block B15c6a, plan Q1-Q8).

Two settings that are not Appendix B rows (B15a Q9):

- the SAM.gov re-check window in days: no default (9.8 check 3 "a company setting with no
  default, as accepted on 2026-11-24; Unknown until the company sets it"), required before the
  first PO or subcontract release (4D.3 group (4));
- the late-change window in hours before the deadline: 7.3 "company setting; default 72 hours
  before the deadline, accepted 2026-11-24" (seeded by migration 0018).

Each is a whole number, versioned by effective_from; the latest version on or before a day is
in effect. Administrators change them with a reason, no second approval (plan Q4): the
sections read name no Protected setting for either. Every save writes B12a change-log rows and
an "Administrator action" event.

missing_inputs() lists every required company setting already built that has no value (4D.3
"A required setting with no value shows in the Missing Inputs panel from install until set").
The bid's own Missing Inputs panel (4D.7) is the Bid block's.
"""

import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from app.core import costcodes, defaults, ratecards, roledefaults, thresholds
from app.core.access import is_administrator
from app.core.audit import audit_context, record_event
from app.core.companysettings import AnyUser, SettingRefused, business_units
from app.core.models import AuditKind, RateCardKind, TimingKey, TimingSetting
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

UNITS = {
    TimingKey.SAM_RECHECK: "days",
    TimingKey.LATE_CHANGE: "hours",
    TimingKey.SUPPLIER_RATING: "percent",  # B76b, 9.10; 0 to 100
}
SOURCE = "Company timing setting"
NOT_SET = "no value entered in company settings (9.8 check 3, Appendix B B.3)"
SETTING_MISSING = "company setting missing"  # 9.8 / gate G-15 wording (AT-P26)
WHOLE_RE = re.compile(r"[0-9]{1,9}\Z")  # a whole number; fits numeric(18,4)
RETENTION = "Q33"  # Appendix B "How long records are kept" (4D.3 group (4), 11.6)


@dataclass(frozen=True)
class Timing:
    """A timing setting in effect on a day. value Unknown = never set (no default)."""

    key: str
    version: TimingSetting | None
    value: Tracked

    @property
    def known(self) -> bool:
        return self.value.value is not None

    @property
    def unit(self) -> str:
        return UNITS[TimingKey(self.key)]

    def describe(self) -> str:
        """In words: the number and its unit, or Unknown (never zero, B.3)."""
        if self.value.value is None:
            return "Unknown"
        return f"{self.value.value.normalize():f} {self.unit}"


@dataclass(frozen=True)
class MissingInput:
    """One line of the company-side missing-inputs list: what to enter and where."""

    text: str
    url: str


def _key(key: str) -> TimingKey:
    try:
        return TimingKey(key)
    except ValueError:
        raise SettingRefused(f"{key!r} is not a timing setting", 404) from None


def setting(key: str, day: date | None = None) -> Timing:
    """The version of a timing setting in effect on a day (today by default)."""
    which = _key(key)
    found = (
        TimingSetting.objects.filter(key=which, effective_from__lte=day or timezone.localdate())
        .order_by("-effective_from", "-setting_id")
        .first()
    )
    if found is None:
        return Timing(which, None, Tracked.unknown(NOT_SET))
    stored: Tracked = getattr(found, "value")  # noqa: B009 (TrackedField property)
    return Timing(which, found, replace(stored, source_ref=SOURCE, as_of=found.effective_from))


def sam_recheck_window(day: date | None = None) -> Tracked:
    """The SAM.gov re-check window in days on a day: Unknown until set, never zero."""
    return setting(TimingKey.SAM_RECHECK, day).value


def late_change_window(day: date | None = None) -> Tracked:
    """The late-change window in hours before the deadline on a day (7.3; seeded 72)."""
    return setting(TimingKey.LATE_CHANGE, day).value


def supplier_rating_threshold(day: date | None = None) -> Tracked:
    """9.10 the company supplier rating threshold in percent on a day (B76b): Unknown until
    an Administrator sets it, never zero. TODO(design): not an Appendix B row; kept as a
    Setting (Administrator with a reason, no second approval) like the other timing settings."""
    return setting(TimingKey.SUPPLIER_RATING, day).value


def check3_setting(day: date | None = None) -> int | str:
    """For 9.8 check 3 (purchasing block): the window in whole days, or "company setting
    missing" while it is Unknown (9.8 "rather than failing silently"; AT-P26 settings part)."""
    window = sam_recheck_window(day)
    return SETTING_MISSING if window.value is None else int(window.value)


def history(key: str) -> list[TimingSetting]:
    return list(TimingSetting.objects.filter(key=_key(key)).order_by("-setting_id"))


def save_setting(user: AnyUser, key: str, text: str, reason: str) -> TimingSetting:
    """Save a new version, in effect from today (applies when saved, plan Q4).

    A whole number of days or hours; 0 is Known zero with the reason (TODO(design): 4D.3 and
    9.8 do not say whether a 0-day re-check window or a 0-hour late-change window is allowed).
    Blank is refused: a set value is not put back to Unknown (plan Q2).
    """
    which = _key(key)
    if not is_administrator(user):
        raise SettingRefused("only an Administrator changes company settings", 403)
    reason = reason.strip()
    if not reason:
        raise SettingRefused("give a reason for the change")
    text = text.strip()
    if not WHOLE_RE.match(text):
        raise SettingRefused(f"{which}: enter a whole number of {UNITS[which]}, for example 30")
    number = int(text)
    if UNITS[which] == "percent" and number > 100:
        raise SettingRefused(f"{which}: enter a whole percent from 0 to 100")
    value = Tracked.known_zero(reason) if number == 0 else Tracked(Decimal(number), Marker.NONE)
    me = str(user.pk)
    with transaction.atomic(), audit_context(person=me, reason=reason):
        version = TimingSetting(
            key=which, effective_from=timezone.localdate(), reason=reason, changed_by=me
        )
        setattr(version, "value", value)  # noqa: B010 (TrackedField property)
        version.save()
        record_event(
            AuditKind.ADMIN_ACTION,
            "timing setting saved",
            person=me,
            detail={
                "action": "timing setting saved",
                "key": str(which),
                "value": f"{number} {UNITS[which]}",
                "marker": str(value.marker),
                "setting_id": version.setting_id,
                "reason": reason,
            },
        )
        return version


def thresholds_state(at: datetime | None = None) -> str:
    """The Defaults page B.3 row "Approval thresholds" in words (B15c3b gap, plan Q7)."""
    if not business_units(at):
        return "Unknown – no business units yet"
    missing = thresholds.units_without_tiers(at)
    if missing:
        return "Unknown for: " + ", ".join(missing)
    return "Approved tiers in effect for every business unit"


def rates_state(day: date | None = None) -> str:
    """The Defaults page B.3 row "Labor and service process rates" in words (plan Q7)."""
    today = day or timezone.localdate()
    units = [v.unit_id for v in business_units()]
    parts = []
    for kind, label in ((RateCardKind.LABOR, "Labor"), (RateCardKind.SERVICE_PROCESS, "Service")):
        if not units:
            known = ratecards.card_in_effect(kind, None, today) is not None
            parts.append(f"{label}: " + ("in effect for all units" if known else "Unknown"))
            continue
        missing = [u for u in units if ratecards.card_in_effect(kind, u, today) is None]
        state = "Unknown for: " + ", ".join(missing) if missing else "in effect for every unit"
        parts.append(f"{label}: {state}")
    return "; ".join(parts)


def missing_inputs(at: datetime | None = None) -> list[MissingInput]:
    """Every required company setting already built that has no value (4D.3 group (4)).

    Required per 4D.3: threshold tiers, the Authorized Official, the cost-code system, the
    SAM.gov re-check window and the retention period (Q33, seeded 25 years). Settings 4D.3
    marks "Optional" are not listed (TODO(design): B.3 says "the steps that need them stay
    blocked"; whether the panel lists optional B.3 values is not stated, plan Q6).
    """
    day = timezone.localdate(at) if at is not None else None
    found = [MissingInput(t, reverse("thresholds")) for t in thresholds.blocking_tasks(at)]
    found += [MissingInput(t, reverse("role_defaults")) for t in roledefaults.setup_tasks(at)]
    if costcodes.cost_code_system(at).assumed:
        found.append(
            MissingInput(
                "Choose the cost-code system (now CSI divisions, marked assumed); it is needed "
                "before takeoff intake.",
                reverse("cost_codes"),
            )
        )
    if not setting(TimingKey.SAM_RECHECK, day).known:
        found.append(
            MissingInput(
                "Enter the SAM.gov re-check window in days; no PO or subcontract can be "
                "released until it is set (9.8 check 3).",
                reverse("timing"),
            )
        )
    if not defaults.value(RETENTION, at).strip():
        found.append(
            MissingInput(
                "Enter the retention period; it is needed before the first purge (11.6).",
                reverse("default_detail", args=[RETENTION]),
            )
        )
    return found
