"""Company settings: ROM settings (4D.3 "ROM settings", 7.4g, Appendix B PD-11; B15c6b).

Three settings, all Unknown until entered (7.4g "Company settings added to 4D.3"):

- the default accuracy band per ROM class, in percent, with low <= 0 <= high (4D.3), and the
  class it is mapped to in a recognized classification (7.4g; AT-ROM10: Unknown until set);
- the sub overhead and profit allowance by trade, in percent (7.4g input table);
- whether a ROM is required for every non-self-performed package (the 4D.3 default) or only
  above a dollar value.

PD-11 is a protected setting: an Administrator asks, and the change takes effect only when
the Compliance Officer or another Administrator approves it (B15c1 pattern, plan Q5). The
asker may withdraw; a decline needs a reason. Every change gets B12a change-log rows with
person and reason; an approval also writes an "Administrator action" event. No ROM is built
here: the ROM block reads rom_settings().

TODO(design): 4D.3 names no business unit for this row; the settings are company-wide (Q2).
TODO(design): 4D.3 "Bands: low <= 0 <= high" gives no outer limit (for example below -100%).
TODO(design): 7.4g and the 7.4b Lists name no trade list; trade is free text (Q3). 4D.3 says
"Tracked % / money" without saying which the allowance is; it is a percent here.
TODO(design): Appendix B Q47 (protected) says "Every subcontract, supplier or service-quote
package" gets a pre-quote ROM; 4D.3 allows "only above a dollar value". The setting is built
as 4D.3 states; the ROM block must reconcile it with Q47 (Q4).
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import cast

from django.db import transaction
from django.db.models.functions import Lower
from django.utils import timezone

from app.core.access import DbRoleTable, is_administrator
from app.core.audit import audit_context, record_event
from app.core.companysettings import AnyUser, SettingRefused
from app.core.contracts import Designation
from app.core.models import (
    AuditKind,
    RequestStatus,
    RomBand,
    RomChange,
    RomClass,
    RomOhpAllowance,
    RomRequirement,
    RomScope,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

SOURCE = "Company ROM setting"
NOT_SET = "no value entered in company ROM settings (7.4g, Appendix B PD-11)"
PCT_RE = re.compile(r"-?[0-9]{1,5}(\.[0-9]{1,4})?\Z")  # fits numeric(18,4)
AMOUNT_RE = re.compile(r"[0-9]{1,14}(\.[0-9]{1,2})?\Z")
PARTS: dict[str, type[RomChange]] = {
    "band": RomBand,
    "allowance": RomOhpAllowance,
    "required": RomRequirement,
}


@dataclass(frozen=True)
class Band:
    """One ROM class's default band (percent) and mapped class; Unknown until approved."""

    rom_class: str
    mapped_class: str  # "Unknown" when no mapping is set (AT-ROM10)
    low: Tracked
    high: Tracked

    def describe(self) -> str:
        if self.low.value is None or self.high.value is None:
            band = "band Unknown"
        else:
            band = f"{self.low.value.normalize():f}% to +{self.high.value.normalize():f}%"
        return f"{band} (mapped class: {self.mapped_class})"


@dataclass(frozen=True)
class RomSettings:
    """What the ROM block reads: every value or Unknown, never zero (7.4g, B.3)."""

    bands: dict[str, Band]
    allowances: dict[str, Tracked] = field(default_factory=dict)
    required: str = RomScope.ALL.value
    above: Tracked = field(default_factory=lambda: Tracked.not_applicable(RomScope.ALL.value))

    def band(self, rom_class: str) -> Band:
        return self.bands[_rom_class(rom_class)]

    def allowance(self, trade: str) -> Tracked:
        """The trade's sub OH&P allowance in percent, or Unknown (no OH&P line, 4D.3)."""
        for name, value in self.allowances.items():
            if name.casefold() == trade.strip().casefold():
                return value
        return Tracked.unknown(NOT_SET)

    def describe_required(self) -> str:
        if self.required == RomScope.ALL:
            return "ROM required for all packages"
        return f"ROM required only above ${cast(Decimal, self.above.value):,.2f}"


# --- reading ---


def can_view(user: AnyUser) -> bool:
    """Administrators and Compliance Officers (the approvers) open the ROM settings page."""
    pid = str(user.pk) if user.is_authenticated else ""
    return is_administrator(user) or DbRoleTable().holds(pid, Designation.COMPLIANCE_OFFICER)


def _rom_class(text: str) -> RomClass:
    try:
        return RomClass(text)
    except ValueError:
        raise SettingRefused("ROM class must be one of R1, R2 or R3 as named in 7.4g") from None


def _in_effect[M: RomChange](model: type[M], at: datetime | None) -> list[M]:
    """The versions in effect at `at`: approved on or before it and not yet superseded."""
    at = timezone.now() if at is None else at
    rows = model.objects.filter(status=RequestStatus.APPROVED, effective_from__lte=at)  # type: ignore[attr-defined]
    return [r for r in rows if r.superseded_at is None or r.superseded_at > at]


def _sourced(row: RomChange, name: str) -> Tracked:
    """The stored value with its source and as-of date (the approval day)."""
    stored = cast(Tracked, getattr(row, name))
    if stored.value is None:
        return Tracked.unknown(NOT_SET)
    day = timezone.localdate(cast(datetime, row.effective_from))
    return Tracked(stored.value, stored.marker, SOURCE, day, stored.reason)


def rom_settings(at: datetime | None = None) -> RomSettings:
    """Every ROM setting in effect at `at` (now by default), each value or Unknown."""
    bands = {
        c.value: Band(c.value, "Unknown", Tracked.unknown(NOT_SET), Tracked.unknown(NOT_SET))
        for c in RomClass
    }
    for b in _in_effect(RomBand, at):
        bands[b.rom_class] = Band(
            b.rom_class,
            b.mapped_class or "Unknown",
            _sourced(b, "low_pct"),
            _sourced(b, "high_pct"),
        )
    allowances = {a.trade: _sourced(a, "allowance_pct") for a in _in_effect(RomOhpAllowance, at)}
    found = RomSettings(bands, dict(sorted(allowances.items(), key=lambda kv: kv[0].casefold())))
    for r in _in_effect(RomRequirement, at):
        above = _sourced(r, "above_amount") if r.scope == RomScope.ABOVE else found.above
        found = RomSettings(found.bands, found.allowances, r.scope, above)
    return found


def mapped_class(rom_class: str, at: datetime | None = None) -> str:
    """The mapped estimate class printed on ROM outputs, or "Unknown" (7.4g, AT-ROM10)."""
    return rom_settings(at).band(rom_class).mapped_class


def bands_state(at: datetime | None = None) -> str:
    """Defaults page B.3 row "Estimate classes and accuracy bands" (plan Q6)."""
    bands = rom_settings(at).bands.values()
    return "; ".join(f"{b.rom_class}: {b.describe()}" for b in bands)


def pending() -> list[tuple[str, RomChange]]:
    return [
        (part, row)
        for part, model in PARTS.items()
        for row in model.objects.filter(status=RequestStatus.PENDING).order_by("requested_at")  # type: ignore[attr-defined]
    ]


def history(part: str) -> list[RomChange]:
    return list(_model(part).objects.order_by("-requested_at"))  # type: ignore[attr-defined]


def _model(part: str) -> type[RomChange]:
    if part not in PARTS:
        raise SettingRefused("no such ROM setting", 404)
    return PARTS[part]


# --- asking ---


def _number(text: str, pattern: re.Pattern[str], what: str, reason: str) -> Tracked:
    text = text.strip().replace(",", "")
    if not pattern.match(text):
        raise SettingRefused(f"{what}: enter a number, for example 15")
    number = Decimal(text)
    return Tracked.known_zero(reason) if number == 0 else Tracked(number, Marker.NONE)


def _ask(user: AnyUser, row: RomChange, values: dict[str, Tracked], reason: str) -> RomChange:
    if not is_administrator(user):
        raise SettingRefused("only an Administrator asks for a ROM setting change", 403)
    me = str(user.pk)
    with transaction.atomic(), audit_context(person=me, reason=reason):
        model = type(row)
        same = model.objects.filter(status=RequestStatus.PENDING)  # type: ignore[attr-defined]
        if isinstance(row, RomBand):
            same = same.filter(rom_class=row.rom_class)
        elif isinstance(row, RomOhpAllowance):
            same = same.annotate(t=Lower("trade")).filter(t=row.trade.casefold())
        if same.exists():
            raise SettingRefused("a change of this setting is already waiting for approval", 409)
        row.reason, row.requested_by = reason, me
        for name, value in values.items():
            setattr(row, name, value)
        row.save()
        return row


def _reason(reason: str) -> str:
    reason = reason.strip()
    if not reason:
        raise SettingRefused("give a reason for the change")
    return reason


def ask_band(
    user: AnyUser, rom_class: str, mapped: str, low: str, high: str, reason: str
) -> RomChange:
    """Ask for a class's band (percent; both or neither) and mapped class (blank = Unknown)."""
    which, reason = _rom_class(rom_class), _reason(reason)
    mapped = mapped.strip()
    if len(mapped) > 80:
        raise SettingRefused("mapped class: at most 80 characters")
    if not low.strip() and not high.strip():
        if not mapped:
            raise SettingRefused("enter the mapped class or both band limits")
        lo = hi = Tracked.unknown(NOT_SET)
    elif not low.strip() or not high.strip():
        raise SettingRefused("enter both band limits, or leave both blank (Unknown)")
    else:
        lo = _number(low, PCT_RE, "low limit (%)", reason)
        hi = _number(high, PCT_RE, "high limit (%)", reason)
        if cast(Decimal, lo.value) > 0 or cast(Decimal, hi.value) < 0:
            raise SettingRefused("a band needs low <= 0 <= high, for example -20 and +30 (4D.3)")
    row = RomBand(rom_class=which, mapped_class=mapped)
    return _ask(user, row, {"low_pct": lo, "high_pct": hi}, reason)


def ask_allowance(user: AnyUser, trade: str, pct: str, reason: str) -> RomChange:
    """Ask for a trade's sub overhead and profit allowance, in percent (0 = Known zero)."""
    reason, trade = _reason(reason), " ".join(trade.split())
    if not 1 <= len(trade) <= 80:
        raise SettingRefused("trade: 1 to 80 characters")
    value = _number(pct, PCT_RE, "allowance (%)", reason)
    if cast(Decimal, value.value) < 0:
        raise SettingRefused("an allowance cannot be below 0%")
    return _ask(user, RomOhpAllowance(trade=trade), {"allowance_pct": value}, reason)


def ask_required(user: AnyUser, scope: str, amount: str, reason: str) -> RomChange:
    """Ask for "All packages" or "Above a dollar value" with an amount above 0."""
    reason = _reason(reason)
    try:
        which = RomScope(scope)
    except ValueError:
        raise SettingRefused("choose All packages or Above a dollar value") from None
    if which == RomScope.ALL:
        value = Tracked.not_applicable(RomScope.ALL.value)
    else:
        value = _number(amount, AMOUNT_RE, "dollar value", reason)
        if value.marker is not Marker.NONE:
            raise SettingRefused("the dollar value must be above 0")
    return _ask(user, RomRequirement(scope=which), {"above_amount": value}, reason)


# --- deciding (second person) ---


def _pending_row(part: str, change_id: int) -> RomChange:
    found = _model(part).objects.select_for_update().filter(pk=change_id).first()  # type: ignore[attr-defined]
    if found is None:
        raise SettingRefused("no such ROM setting change", 404)
    if found.status != RequestStatus.PENDING:
        raise SettingRefused(f"this change is already {found.status.lower()}", 409)
    return cast(RomChange, found)


def _decider(user: AnyUser, found: RomChange) -> str:
    me = str(user.pk) if user.is_authenticated else ""
    if not (is_administrator(user) or DbRoleTable().holds(me, Designation.COMPLIANCE_OFFICER)):
        raise SettingRefused(
            "only the Compliance Officer or another Administrator decides a ROM setting change",
            403,
        )
    if me == found.requested_by:
        raise SettingRefused("the person who asked for a change cannot decide it", 403)
    return me


def _current(found: RomChange) -> RomChange | None:
    rows = type(found).objects.filter(status=RequestStatus.APPROVED, superseded_at__isnull=True)  # type: ignore[attr-defined]
    if isinstance(found, RomBand):
        rows = rows.filter(rom_class=found.rom_class)
    elif isinstance(found, RomOhpAllowance):
        rows = rows.annotate(t=Lower("trade")).filter(t=found.trade.casefold())
    return cast(RomChange | None, rows.first())


def approve(user: AnyUser, part: str, change_id: int) -> RomChange:
    """Second-person approval: the change takes effect now; the older version is superseded."""
    with transaction.atomic():
        found = _pending_row(part, change_id)
        me = _decider(user, found)
        with audit_context(person=me, reason=found.reason):
            now = timezone.now()
            if (old := _current(found)) is not None:
                old.superseded_at = now
                old.save()
            found.status, found.decided_by, found.decided_at = RequestStatus.APPROVED, me, now
            found.effective_from = now
            found.save()
            record_event(
                AuditKind.ADMIN_ACTION,
                f"ROM setting change approved by person {me}",
                person=me,
                detail={
                    "action": "ROM setting approved",
                    "part": part,
                    "change_id": found.pk,
                    "setting": str(found),
                    "requested_by": found.requested_by,
                },
            )
            return found


def decline(user: AnyUser, part: str, change_id: int, reason: str) -> RomChange:
    reason = reason.strip()
    if not reason:
        raise SettingRefused("a decline needs a reason")
    with transaction.atomic():
        found = _pending_row(part, change_id)
        me = _decider(user, found)
        with audit_context(person=me, reason=reason):
            found.status, found.decided_by = RequestStatus.DECLINED, me
            found.decided_at, found.decision_reason = timezone.now(), reason
            found.save()
            return found


def withdraw(user: AnyUser, part: str, change_id: int) -> RomChange:
    with transaction.atomic():
        found = _pending_row(part, change_id)
        me = str(user.pk) if user.is_authenticated else ""
        if me != found.requested_by or not is_administrator(user):
            raise SettingRefused("only the person who asked for a change withdraws it", 403)
        with audit_context(person=me, reason="withdrawn by the requester"):
            found.status, found.decided_by = RequestStatus.WITHDRAWN, me
            found.decided_at = timezone.now()
            found.save()
            return found
