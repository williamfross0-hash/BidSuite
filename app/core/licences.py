"""Company settings: state licences and registration per business unit (4D.3, 4D.6).

B15c4a (first part of B15c4, split 2026-11-28 under the standing approval of all plans and
recommendations; B15c4b = size status by NAICS code with its evidence file, AT-SB1).

Licences (4D.3 "Licenses: state, type, number, holder entity, expiry | records | Optional |
None recorded = Unknown eligibility | An expired license is flagged"):
- Company-wide records (4D.6 company_license has no business_unit), each with a permanent
  license_id; the holder entity is text (plan Q1). The state is free text (plan Q2).
- Each save is a new version; the latest effective_from on or before a day is in effect
  (plan Q3). A licence no longer held is recorded by its expiry date; no "removed" status.
- Expired = expiry before the day asked (today, or the bid date when a bid asks); a blank
  expiry is Unknown, not expired (plan Q4). No licence recorded = Unknown eligibility.
Registration (4D.3 "Registration: legal name, UEI, CAGE, SAM.gov expiry, last checked date |
text, date | Optional | Unknown | Last checked date older than the bid date requires a
re-check"): one versioned row set per business unit (4D.6 primary key business_unit); text
blank = Unknown; dates are TrackedDates, blank = Unknown (plan Q5). recheck_needed() is for
T12 checks 7-8 (plan Q6).

Both: Administrators only; applies when saved; no second approval (not Appendix B rows).
Each save writes B12a change-log rows (person, reason) and an "Administrator action" event
(plan Q7). A blank value reads Unknown, never zero or a guess (Appendix B B.3).

TODO(design): 4D.3 "Licenses: state": the list of states is not in the sections read (4D.3,
4D.6, 4D.4 A, Appendix B); the state is free text (plan Q2).
TODO(design): 4D.3 "Registration: ... UEI, CAGE": no format is stated in the sections read;
both are text with no format check (plan Q5).
TODO(design): 4D.3 states no rule for a passed "SAM.gov expiry"; it is shown, and
sam_expired() reports it, but nothing blocks on it here (plan Q6).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from app.core.access import is_administrator
from app.core.audit import audit_context, record_event
from app.core.companysettings import AnyUser, SettingRefused, business_units, require_business_unit
from app.core.models import AuditKind, CompanyLicense, LicenseVersion, RegistrationVersion
from app.rules.contracts import Marker
from app.rules.tracked import TrackedDate

LICENCE_SOURCE = "Company licence"
REGISTRATION_SOURCE = "Company registration"
BLANK = "left blank in company settings"
NO_VERSION = "no value entered in company settings (Appendix B B.3)"
UNKNOWN_ELIGIBILITY = "Unknown eligibility – no licence recorded"


def _today(day: date | None) -> date:
    return day or timezone.localdate()


def _admin(user: AnyUser, reason: str) -> tuple[str, str]:
    if not is_administrator(user):
        raise SettingRefused("only an Administrator changes company settings", 403)
    if not reason.strip():
        raise SettingRefused("give a reason for the change")
    return str(user.pk), reason.strip()


def _event(person: str, action: str, detail: dict[str, object]) -> None:
    record_event(AuditKind.ADMIN_ACTION, action, person=person, detail={"action": action, **detail})


def date_entry(text: str, what: str) -> TrackedDate:
    """A date typed as YYYY-MM-DD; blank = Unknown (never a guessed date)."""
    text = text.strip()
    if text == "":
        return TrackedDate.unknown(BLANK)
    try:
        return TrackedDate(date.fromisoformat(text), Marker.NONE)
    except ValueError:
        raise SettingRefused(f"{what}: enter a date as YYYY-MM-DD, or leave it blank") from None


def date_text(value: TrackedDate) -> str:
    return "Unknown" if value.value is None else str(value.value)


def _stamped(value: TrackedDate, source: str, as_of: date) -> TrackedDate:
    if value.value is None:
        return value
    return TrackedDate(value.value, value.marker, source, as_of, value.reason)


def _before(value: TrackedDate, day: date) -> bool | None:
    """True if the date is before day; None when the date is Unknown."""
    if value.value is None:
        return None
    d = value.value.date() if isinstance(value.value, datetime) else value.value
    return d < day


# Licences ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Licence:
    """A licence as in effect on a day; each blank part (None) is Unknown."""

    license_id: UUID
    version: LicenseVersion
    state: str | None
    license_type: str | None
    number: str | None
    holder: str | None
    expires: TrackedDate

    def expired(self, on: date | None = None) -> bool | None:
        """Expiry before the day (today by default); None = expiry Unknown, not expired."""
        return _before(self.expires, _today(on))


def _licence(v: LicenseVersion) -> Licence:
    expires = _stamped(getattr(v, "expires"), LICENCE_SOURCE, v.effective_from)  # noqa: B009
    return Licence(
        v.license_id,
        v,
        v.state or None,
        v.license_type or None,
        v.number or None,
        v.holder or None,
        expires,
    )


def licences(day: date | None = None) -> list[Licence]:
    """Every licence with a version in effect on the day, in the order they were recorded."""
    found: dict[UUID, LicenseVersion] = {}
    rows = LicenseVersion.objects.filter(effective_from__lte=_today(day)).order_by(
        "effective_from", "version_id"
    )
    for v in rows:
        found[v.license_id] = v  # later versions replace earlier ones
    order = {
        lic.license_id: n
        for n, lic in enumerate(CompanyLicense.objects.order_by("created_at", "license_id"))
    }
    return [_licence(v) for v in sorted(found.values(), key=lambda v: order[v.license_id])]


@dataclass(frozen=True)
class LicenceState:
    """All licences in effect on a day, checked against a day (today or a bid date)."""

    rows: list[Licence]
    on: date

    @property
    def eligibility_unknown(self) -> bool:
        return not self.rows

    @property
    def expired(self) -> list[Licence]:
        return [r for r in self.rows if r.expired(self.on)]

    @property
    def expiry_unknown(self) -> list[Licence]:
        return [r for r in self.rows if r.expired(self.on) is None]

    def describe(self) -> str:
        if not self.rows:
            return UNKNOWN_ELIGIBILITY
        text = f"{len(self.rows)} recorded"
        if self.expired:
            text += f", {len(self.expired)} expired (flagged)"
        if self.expiry_unknown:
            text += f", {len(self.expiry_unknown)} with expiry Unknown"
        return text


def licence_state(day: date | None = None, on: date | None = None) -> LicenceState:
    """Licences in effect on day; expired is judged against on (a bid date), else today."""
    return LicenceState(licences(day), on or _today(day))


def save_licence(
    user: AnyUser,
    license_id: str | None,
    effective_from: date,
    state: str,
    license_type: str,
    number: str,
    holder: str,
    expires_text: str,
    reason: str,
) -> LicenseVersion:
    """Record a new licence (license_id None) or a new version of one. Administrators only."""
    me, reason = _admin(user, reason)
    texts = [t.strip() for t in (state, license_type, number, holder)]
    expires = date_entry(expires_text, "Expiry")
    if not any(texts) and expires.value is None:
        raise SettingRefused("enter at least one of state, type, number, holder or expiry")
    with transaction.atomic(), audit_context(person=me, reason=reason):
        if license_id:
            try:
                record = CompanyLicense.objects.get(license_id=UUID(license_id))
            except ValueError, CompanyLicense.DoesNotExist:
                raise SettingRefused("that licence is not in company settings", 404) from None
            action = "licence changed"
        else:
            record = CompanyLicense(created_by=me)
            record.save()
            action = "licence recorded"
        version = LicenseVersion(
            license=record,
            state=texts[0],
            license_type=texts[1],
            number=texts[2],
            holder=texts[3],
            effective_from=effective_from,
            reason=reason,
            changed_by=me,
        )
        setattr(version, "expires", expires)  # noqa: B010 (TrackedDateField property)
        version.save()
        _event(
            me,
            action,
            {
                "license_id": str(record.license_id),
                "effective_from": effective_from.isoformat(),
                "state": texts[0] or "Unknown",
                "expires": date_text(expires),
                "reason": reason,
            },
        )
        return version


# Registration ---------------------------------------------------------------------------


# B156 (BS-085): TODO(design): 4D.3 and 4D.6 company_registration hold no address, telephone or
# e-mail, though 7.10 forms ask for them. Kept with the registration; blank = Unknown.
CONTACT_FIELDS = {
    "street": "Street address",
    "city": "City",
    "state": "State",
    "zip_code": "ZIP code",
    "phone": "Telephone",
    "email": "E-mail",
}


@dataclass(frozen=True)
class Registration:
    """A unit's registration in effect on a day; each blank part (None) is Unknown."""

    unit: str
    version: RegistrationVersion | None
    legal_name: str | None
    uei: str | None
    cage: str | None
    sam_expires: TrackedDate
    last_checked: TrackedDate

    def contact(self, name: str) -> str:
        """One CONTACT_FIELDS value; "" = Unknown (B156)."""
        return "" if self.version is None else str(getattr(self.version, name))

    @property
    def address_lines(self) -> tuple[str, ...]:
        """The business address as printed, street then city, state and ZIP (B156)."""
        place = " ".join(p for p in (self.contact("state"), self.contact("zip_code")) if p)
        second = ", ".join(p for p in (self.contact("city"), place) if p)
        return tuple(x for x in (self.contact("street"), second) if x)

    def sam_expired(self, on: date | None = None) -> bool | None:
        """SAM.gov expiry before the day; None = Unknown. Shown only (TODO(design), plan Q6)."""
        return _before(self.sam_expires, _today(on))


def registration_in_effect(unit: str, day: date | None = None) -> Registration:
    """The unit's registration in effect on a day; nothing saved reads Unknown (B.3)."""
    found = (
        RegistrationVersion.objects.filter(unit_id=unit, effective_from__lte=_today(day))
        .order_by("-effective_from", "-registration_id")
        .first()
    )
    if found is None:
        unknown = TrackedDate.unknown(NO_VERSION)
        return Registration(unit, None, None, None, None, unknown, unknown)
    sam, checked = (
        _stamped(getattr(found, f), REGISTRATION_SOURCE, found.effective_from)
        for f in ("sam_expires", "last_checked")
    )
    return Registration(
        unit, found, found.legal_name or None, found.uei or None, found.cage or None, sam, checked
    )


def registrations(day: date | None = None) -> list[Registration]:
    """The registration in effect for every active business unit."""
    return [registration_in_effect(v.unit_id, day) for v in business_units()]


def recheck_needed(unit: str, bid_date: date, day: date | None = None) -> bool:
    """For T12 checks 7-8: True when the last checked date is Unknown or before the bid date.

    4D.3 "Last checked date older than the bid date requires a re-check". The registration
    read is the one in effect on day (today by default). No registration = Unknown = True.
    """
    return _before(registration_in_effect(unit, day).last_checked, bid_date) is not False


def save_registration(
    user: AnyUser,
    unit: str,
    effective_from: date,
    legal_name: str,
    uei: str,
    cage: str,
    sam_expires_text: str,
    last_checked_text: str,
    reason: str,
    contact: Mapping[str, str] | None = None,
) -> RegistrationVersion:
    """Save a new version of a unit's registration (plan Q5). Administrators only. contact:
    CONTACT_FIELDS values; one left out is Unknown (B156)."""
    parts = {k: (contact or {}).get(k, "").strip() for k in CONTACT_FIELDS}
    for key, text in parts.items():
        size = int(getattr(RegistrationVersion._meta.get_field(key), "max_length", 0) or 0)
        if len(text) > size:
            raise SettingRefused(f"{CONTACT_FIELDS[key]}: use at most {size} characters")
    if parts["email"] and "@" not in parts["email"]:
        raise SettingRefused("E-mail: give a full address, for example bids@example.com")
    me, reason = _admin(user, reason)
    row = require_business_unit(unit)
    sam = date_entry(sam_expires_text, "SAM.gov expiry")
    checked = date_entry(last_checked_text, "Last checked")
    with transaction.atomic(), audit_context(person=me, reason=reason):
        version = RegistrationVersion(
            unit_id=row.unit_id,
            legal_name=legal_name.strip(),
            uei=uei.strip(),
            cage=cage.strip(),
            effective_from=effective_from,
            reason=reason,
            changed_by=me,
            **parts,
        )
        setattr(version, "sam_expires", sam)  # noqa: B010 (TrackedDateField property)
        setattr(version, "last_checked", checked)  # noqa: B010
        version.save()
        _event(
            me,
            "registration saved",
            {
                "unit": row.unit_id,
                "registration_id": version.registration_id,
                "effective_from": effective_from.isoformat(),
                "sam_expires": date_text(sam),
                "last_checked": date_text(checked),
                "reason": reason,
            },
        )
        return version
