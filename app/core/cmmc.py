"""Company settings: CMMC detail per business unit (4D.3 group (3), 4D.4 E; B15c5b).

B15c5b (second part of B15c5, split 2026-11-28; plan Q1-Q11 as recommended, under the
standing approval of all plans and recommendations; B15c5a = socioeconomic certifications).

4D.4 E: "For each business unit (4D.3): status type (Conditional or Final, with level and
assessor type), the CMMC unique identifier of each covered information system, status date,
expiry date, the date of the last affirmation, and for a conditional status the date its open
items must be closed. The affirmation interval is a regulatory_check. Release check 9 fails
when the recorded type does not meet the required one (Level 1 Self, then Level 2 Self, then
Level 2 C3PAO, then Level 3), when a status or affirmation has lapsed, or when any of these is
Unknown on a bid that requires CMMC."
- 4D.6 has no CMMC table: CmmcVersion, one row set per business unit (plan Q1). The latest
  effective_from on or before a day is in effect. Nothing is edited or deleted.
- Blank text or date reads Unknown, never a guess (Appendix B B.3). On a Final status the
  open-items close date is Not applicable (plan Q4).
- The affirmation interval is text with its citation, Not verified until a person records
  that it applies (as B15c4b's size standard; plan Q5).
- Administrators only; no second approval (not an Appendix B row); applies when saved. Each
  save writes B12a change-log rows (person, reason) and an "Administrator action" event.
- The CMMC requirement comes from each solicitation (4D.4 D); nothing here records or claims
  the status of CMMC programme phases (plan Q9). Subcontractor CMMC fields (9.7, 9.8 check 6)
  are the purchasing block's.

TODO(design): 4D.4 E "the CMMC unique identifier of each covered information system": no
format stated; text, one identifier per line, not checked (plan Q3).
TODO(design): 4D.4 E "The affirmation interval is a regulatory_check": the design gives no
number. The affirmation lapse is computed only when applies is Yes and the text is a whole
number of calendar days; otherwise it is Unknown (plan Q5). Whether the interval is
company-wide or per unit is not stated; it is held on each unit's version.
TODO(design): 4D.4 E "lapsed": the boundary day is not stated; a date is lapsed when it is
before the day judged, so the due day itself is still in time (plan Q6).
TODO(design): release check 9 with cmmc_required "Not verified" is not stated; treated as
failing (Not verified is never treated as met) (plan Q7). Whether a Conditional status meets
the required level is not stated; only the level is compared (plan Q8).
TODO(design): 4D.3 / 4D.4 E do not say whether an evidence file is needed; none (plan Q10).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.companysettings import AnyUser, SettingRefused, business_units, require_business_unit
from app.core.licences import _admin, _before, _event, _stamped, _today, date_entry, date_text
from app.core.models import Applies, CmmcLevel, CmmcStatusKind, CmmcVersion
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

SOURCE = "Company CMMC detail"
SUBJECT_TYPE = "DayCount"  # 4D.4 D regulatory_check subject_type for the interval
NO_VERSION = "no CMMC detail entered in company settings (Appendix B B.3)"
FINAL_NO_CLOSE = "a Final status has no open items to close (4D.4 E)"
LEVEL_ORDER: tuple[CmmcLevel, ...] = (
    CmmcLevel.LEVEL_1_SELF,
    CmmcLevel.LEVEL_2_SELF,
    CmmcLevel.LEVEL_2_C3PAO,
    CmmcLevel.LEVEL_3_DIBCAC,
)
REQUIRED_NONE = "None"
REQUIRED_NOT_VERIFIED = "Not verified"
# 4D.4 E cmmc_required values, in the order the design lists them.
REQUIRED_CHOICES = (REQUIRED_NONE, *(lv.value for lv in LEVEL_ORDER), REQUIRED_NOT_VERIFIED)


def meets(recorded: str, required: str) -> bool | None:
    """4D.4 E order Level 1 Self < Level 2 Self < Level 2 C3PAO < Level 3, for the Bid block.

    True when the recorded level is at or above the required one, or nothing is required;
    None (Unknown) when the recorded level or the requirement is Unknown or Not verified.
    """
    if required == REQUIRED_NONE:
        return True
    if required not in REQUIRED_CHOICES:
        raise ValueError(f"cmmc_required must be one of {', '.join(REQUIRED_CHOICES)}")
    if required == REQUIRED_NOT_VERIFIED or recorded not in LEVEL_ORDER:
        return None
    return LEVEL_ORDER.index(CmmcLevel(recorded)) >= LEVEL_ORDER.index(CmmcLevel(required))


@dataclass(frozen=True)
class AffirmationInterval:
    """The affirmation interval as a 4D.6 regulatory_check (company level; no bid or version)."""

    verified_value: str
    citation: str
    official_source: str | None
    section: str | None
    url: str | None
    applies: Applies
    rationale: str | None
    checked_by: str | None
    checked_date: date | None
    subject_type: str = SUBJECT_TYPE

    def days(self) -> Tracked:
        """Whole calendar days when applies is Yes and the text is a number; else Unknown."""
        text = self.verified_value
        if self.applies == Applies.YES and text.isascii() and text.isdigit():
            return Tracked(Decimal(int(text)), Marker.NONE, source_ref=self.citation)
        return Tracked.unknown("the affirmation interval is not a verified number of days")

    def describe(self) -> str:
        return f"{self.verified_value} (applies: {self.applies}; {self.citation})"


@dataclass(frozen=True)
class UnitCmmc:
    """A unit's CMMC detail in effect on a day, judged against on (today or a bid date).

    Each blank part reads Unknown: a None lapse means Unknown, never "not lapsed".
    """

    unit: str
    version: CmmcVersion | None
    status_kind: CmmcStatusKind
    level: CmmcLevel
    identifiers: tuple[str, ...]
    status_date: TrackedDate
    expires: TrackedDate
    last_affirmed: TrackedDate
    close_by: TrackedDate
    interval: AffirmationInterval | None  # None = Unknown
    on: date

    @property
    def recorded(self) -> bool:
        return self.version is not None

    def status_lapsed(self) -> bool | None:
        """Expiry before the day, or a conditional status past its close date."""
        parts = [_before(self.expires, self.on)]
        if self.status_kind == CmmcStatusKind.CONDITIONAL:
            parts.append(_before(self.close_by, self.on))
        elif self.status_kind == CmmcStatusKind.UNKNOWN:
            parts.append(None)  # whether a close date applies is Unknown
        if True in parts:
            return True
        return None if None in parts else False

    def affirmation_lapsed(self) -> bool | None:
        """The last affirmation plus the interval falls before the day; Unknown if either is."""
        days = Tracked.unknown("no interval") if self.interval is None else self.interval.days()
        return _before(self.last_affirmed.plus_days(days), self.on)

    @property
    def unknown_parts(self) -> tuple[str, ...]:
        parts = []
        if self.status_kind == CmmcStatusKind.UNKNOWN:
            parts.append("status type")
        if self.level == CmmcLevel.UNKNOWN:
            parts.append("level and assessor type")
        if not self.identifiers:
            parts.append("CMMC unique identifiers")
        for name, value in (
            ("status date", self.status_date),
            ("expiry date", self.expires),
            ("last affirmation date", self.last_affirmed),
        ):
            if value.marker == Marker.UNKNOWN:
                parts.append(name)
        if self.status_kind != CmmcStatusKind.FINAL and self.close_by.marker == Marker.UNKNOWN:
            parts.append("open-items close date")
        if self.interval is None or self.interval.days().value is None:
            parts.append("affirmation interval")
        return tuple(parts)

    def check9_failures(self, required: str) -> list[str]:
        """The 4D.4 E reasons release check 9 fails for this unit; empty = nothing fails here.

        The check itself (bid type, Contracts Lead acceptance, evidence) is the Bid block's.
        """
        if required == REQUIRED_NONE:
            return []
        met = meets(self.level, required)
        reasons = []
        if required == REQUIRED_NOT_VERIFIED:
            reasons.append("the solicitation's CMMC requirement is Not verified")
        elif met is False:
            reasons.append(f"recorded {self.level} does not meet the required {required}")
        if self.status_lapsed():
            reasons.append("the CMMC status has lapsed")
        if self.affirmation_lapsed():
            reasons.append("the affirmation has lapsed")
        if self.unknown_parts:
            reasons.append("Unknown: " + ", ".join(self.unknown_parts))
        return reasons

    def describe(self) -> str:
        if not self.recorded:
            return f"{self.unit}: Unknown – {NO_VERSION}"
        return f"{self.unit}: {self.status_kind}, {self.level}"


def _interval(v: CmmcVersion) -> AffirmationInterval | None:
    if not v.interval:
        return None
    return AffirmationInterval(
        v.interval,
        v.interval_citation,
        v.official_source or None,
        v.section or None,
        v.url or None,
        Applies(v.applies),
        v.rationale or None,
        v.checked_by or None,
        v.checked_date,
    )


def _in_effect(unit: str, day: date) -> CmmcVersion | None:
    return (
        CmmcVersion.objects.filter(unit_id=unit, effective_from__lte=day)
        .order_by("-effective_from", "-version_id")
        .first()
    )


def cmmc_status(unit: str, day: date | None = None, on: date | None = None) -> UnitCmmc:
    """The unit's CMMC detail in effect on day (today), judged against on (a bid date) or day.

    For release check 9 (Bid block). Nothing recorded = every part Unknown.
    """
    found = _in_effect(unit, _today(day))
    judged = on or _today(day)
    if found is None:
        u = TrackedDate.unknown(NO_VERSION)
        return UnitCmmc(
            unit, None, CmmcStatusKind.UNKNOWN, CmmcLevel.UNKNOWN, (), u, u, u, u, None, judged
        )
    status_date, expires, last_affirmed, close_by = (
        _stamped(getattr(found, f), SOURCE, found.effective_from)
        for f in ("status_date", "expires", "last_affirmed", "close_by")
    )
    return UnitCmmc(
        unit,
        found,
        CmmcStatusKind(found.status_kind),
        CmmcLevel(found.level),
        tuple(found.identifiers.splitlines()),
        status_date,
        expires,
        last_affirmed,
        close_by,
        _interval(found),
        judged,
    )


def cmmc_statuses(day: date | None = None) -> list[UnitCmmc]:
    """The CMMC detail in effect for every active business unit."""
    return [cmmc_status(v.unit_id, day) for v in business_units()]


def history() -> list[CmmcVersion]:
    return list(CmmcVersion.objects.order_by("unit_id", "-effective_from", "-version_id"))


def shown(value: TrackedDate) -> str:
    return "Not applicable" if value.marker == Marker.NOT_APPLICABLE else date_text(value)


def _pick[C: (CmmcStatusKind, CmmcLevel, Applies)](
    kind: type[C], text: str, blank: C, what: str
) -> C:
    text = text.strip()
    if not text:
        return blank
    try:
        return kind(text)
    except ValueError:
        raise SettingRefused(f"{what}: choose one of {', '.join(kind.values)}") from None


def save_cmmc(
    user: AnyUser,
    unit: str,
    effective_from: date,
    status_kind: str,
    level: str,
    identifiers: str,
    status_date_text: str,
    expires_text: str,
    last_affirmed_text: str,
    close_by_text: str,
    reason: str,
    *,
    interval: str = "",
    interval_citation: str = "",
    official_source: str = "",
    section: str = "",
    url: str = "",
    applies: str = "",
    rationale: str = "",
) -> CmmcVersion:
    """Save a new version of a unit's CMMC detail. Administrators only (plan Q11)."""
    me, reason = _admin(user, reason)
    row = require_business_unit(unit)
    kind = _pick(CmmcStatusKind, status_kind, CmmcStatusKind.UNKNOWN, "Status type")
    chosen = _pick(CmmcLevel, level, CmmcLevel.UNKNOWN, "Level and assessor type")
    applies_to = _pick(Applies, applies, Applies.NOT_VERIFIED, "Applies")
    lines = dict.fromkeys(t.strip() for t in identifiers.splitlines() if t.strip())
    dates = [
        date_entry(text, what)
        for text, what in (
            (status_date_text, "Status date"),
            (expires_text, "Expiry date"),
            (last_affirmed_text, "Last affirmation"),
        )
    ]
    if kind == CmmcStatusKind.FINAL:
        if close_by_text.strip():
            raise SettingRefused("a Final status has no open-items close date (4D.4 E)")
        close_by = TrackedDate(None, Marker.NOT_APPLICABLE, reason=FINAL_NO_CLOSE)
    else:
        close_by = date_entry(close_by_text, "Open items close by")
    value, citation = interval.strip(), interval_citation.strip()
    if value and not citation:
        raise SettingRefused("the affirmation interval needs its citation (4D.6 regulatory_check)")
    if not value and applies_to != Applies.NOT_VERIFIED:
        raise SettingRefused("enter the affirmation interval before recording that it applies")
    entered = kind != CmmcStatusKind.UNKNOWN or chosen != CmmcLevel.UNKNOWN or lines or value
    if not entered and all(d.value is None for d in [*dates, close_by]):
        raise SettingRefused("enter at least one CMMC detail")
    checked = applies_to != Applies.NOT_VERIFIED
    with transaction.atomic(), audit_context(person=me, reason=reason):
        version = CmmcVersion(
            unit_id=row.unit_id,
            status_kind=kind,
            level=chosen,
            identifiers="\n".join(lines),
            interval=value,
            interval_citation=citation if value else "",
            official_source=official_source.strip(),
            section=section.strip(),
            url=url.strip(),
            applies=applies_to,
            rationale=rationale.strip(),
            checked_by=me if checked else "",
            checked_date=timezone.localdate() if checked else None,
            effective_from=effective_from,
            reason=reason,
            changed_by=me,
        )
        for name, tracked in zip(("status_date", "expires", "last_affirmed"), dates, strict=True):
            setattr(version, name, tracked)  # TrackedDateField property
        setattr(version, "close_by", close_by)  # noqa: B010
        version.save()
        _event(
            me,
            "CMMC detail saved",
            {
                "unit": row.unit_id,
                "version_id": version.version_id,
                "effective_from": effective_from.isoformat(),
                "status_type": kind.value,
                "level": chosen.value,
                "expires": date_text(dates[1]),
                "interval_applies": applies_to.value if value else "Unknown",
                "reason": reason,
            },
        )
        return version
