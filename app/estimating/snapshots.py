"""Bid-start snapshots of company settings (block B17c2a; design 4D.6, 7.4 bid_version).

4D.6 versioning rule: "Company tables are never referenced live by a bid after bid start,
only through the snapshot rows above." At bid start the bid gets its Initial bid_version
(seq 1, HOLD) and one bid_capture_value row (provenance CompanyDefault) per company
setting group that has no typed bid table. Each value keeps its marker, source and as-of,
so an Unknown company value stays Unknown in the snapshot, never zero (5.1, B.3).

TODO(design): 4D.6 does not say on which day company settings are read: the bid-start
day. Expiry and lapse flags (licences, certifications, registration, CMMC) are not judged
here; the raw dates are kept and the release checks judge them against the bid date.
TODO(design): 4D.5 G-10 refresh, bid-side changes (override_reason) and G-11 copy-forward
to a new version are later blocks. Typed snapshots (bid_threshold_tier, the bid rate
table, the size standard's regulatory_check) are in app.estimating.typedsnapshots (B17c2b).
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from django.utils import timezone

from app.core import certifications, cmmc, defaults, licences, markupbonding, rom, timing
from app.core.models import User
from app.estimating import release
from app.estimating.models import Bid, BidCaptureValue, BidVersion, VersionReason
from app.estimating.typedsnapshots import company_size_status, naics_of, take_typed
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

DEFAULTS_SOURCE = "Company Defaults page (Appendix B)"


@dataclass(frozen=True)
class Snap:
    """One snapshot row before it is stored."""

    value: dict[str, Any]
    text: str
    marker: Marker
    source: str
    as_of: date | None


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _tracked(t: Tracked) -> dict[str, Any]:
    value = None if t.value is None else str(t.value)
    return {
        "value": value,
        "marker": t.marker.value,
        "source": t.source_ref,
        "as_of": _iso(t.as_of),
        "reason": t.reason,
    }


def _date(t: TrackedDate) -> dict[str, Any]:
    value = t.value.isoformat() if t.value is not None else None
    return {"value": value, "marker": t.marker.value, "reason": t.reason}


def _say(t: Tracked | TrackedDate, unit: str = "") -> str:
    """A value in words: the number (and its marker if any), or the marker alone."""
    if t.value is None:
        return str(t.marker.value)
    shown = f"{t.value.normalize():f}" if isinstance(t, Tracked) else t.value.isoformat()
    marked = f" ({t.marker.value})" if t.marker not in (Marker.NONE, Marker.KNOWN_ZERO) else ""
    return f"{shown}{unit}{marked}"


def _blank(text: str | None) -> str:
    return text if text else "Unknown"


def _latest(days: Iterable[date | None]) -> date | None:
    known = [d for d in days if d is not None]
    return max(known) if known else None


def _defaults(bid: Bid, day: date) -> Snap:
    values = defaults.snapshot()
    return Snap(
        {"values": values}, f"{len(values)} Appendix B defaults", Marker.NONE, DEFAULTS_SOURCE, day
    )


def _rom(bid: Bid, day: date) -> Snap:
    found = rom.rom_settings()
    bands = {
        c: {"mapped_class": b.mapped_class, "low": _tracked(b.low), "high": _tracked(b.high)}
        for c, b in found.bands.items()
    }
    allowances = {t: _tracked(v) for t, v in found.allowances.items()}
    parts = [f"{c}: {b.describe()}" for c, b in found.bands.items()]
    parts += [f"Sub OH&P {t}: {_say(v, ' %')}" for t, v in found.allowances.items()]
    parts.append(found.describe_required())
    days = [b.low.as_of for b in found.bands.values()] + [
        v.as_of for v in found.allowances.values()
    ]
    as_of = _latest(days)
    value = {
        "bands": bands,
        "allowances": allowances,
        "required": found.required,
        "above": _tracked(found.above),
    }
    marker = Marker.NONE if as_of else Marker.UNKNOWN
    return Snap(value, "; ".join(parts), marker, "Company ROM setting", as_of)


def _late_change(bid: Bid, day: date) -> Snap:
    window = timing.late_change_window(day)
    return Snap(
        _tracked(window),
        _say(window, " hours before the deadline"),
        window.marker if window.value is None else Marker.NONE,
        window.source_ref or "Company timing setting",
        window.as_of,
    )


def _markup(bid: Bid, day: date) -> Snap:
    found = [
        markupbonding.markup_in_effect(c, bid.business_unit_id, day)
        for c in markupbonding.CATEGORIES
    ]
    value = {
        m.category: {
            "basis": m.basis,
            "rate": _tracked(m.rate),
            "unit": m.unit,
            "inherited": m.version is not None and m.version.unit_id is None,
        }
        for m in found
    }
    text = "; ".join(f"{m.category}: {_blank(m.basis)}, {_say(m.rate)}" for m in found)
    as_of = _latest(m.version.effective_from if m.version else None for m in found)
    marker = Marker.NONE if as_of else Marker.UNKNOWN
    return Snap(value, text, marker, markupbonding.MARKUP_SOURCE, as_of)


def _bonding(bid: Bid, day: date) -> Snap:
    b = markupbonding.bonding_in_effect(day)
    value = {
        "single_capacity": _tracked(b.single_capacity),
        "aggregate_capacity": _tracked(b.aggregate_capacity),
        "surety_contact": b.surety_contact,
    }
    text = (
        f"single {_say(b.single_capacity)}, aggregate {_say(b.aggregate_capacity)}, "
        f"surety {_blank(b.surety_contact)}"
    )
    as_of = b.version.effective_from if b.version else None
    marker = Marker.NONE if b.version else Marker.UNKNOWN
    return Snap(value, text, marker, markupbonding.BONDING_SOURCE, as_of)


def _licences(bid: Bid, day: date) -> Snap:
    rows = licences.licence_state(day).rows
    value = {
        "licences": [
            {
                "license_id": str(r.license_id),
                "state": r.state,
                "license_type": r.license_type,
                "number": r.number,
                "holder": r.holder,
                "expires": _date(r.expires),
                "as_of": _iso(r.version.effective_from),
            }
            for r in rows
        ]
    }
    text = "; ".join(
        f"{_blank(r.state)} {_blank(r.license_type)} {_blank(r.number)}, expires {_say(r.expires)}"
        for r in rows
    )
    as_of = _latest(r.version.effective_from for r in rows)
    marker = Marker.NONE if rows else Marker.UNKNOWN
    return Snap(value, text or "Unknown – no licence recorded", marker, "Company licences", as_of)


def _registration(bid: Bid, day: date) -> Snap:
    r = licences.registration_in_effect(bid.business_unit_id, day)
    value = {
        "unit": r.unit,
        "legal_name": r.legal_name,
        "uei": r.uei,
        "cage": r.cage,
        **{name: r.contact(name) for name in licences.CONTACT_FIELDS},  # B156
        "sam_expires": _date(r.sam_expires),
        "last_checked": _date(r.last_checked),
    }
    text = (
        f"{_blank(r.legal_name)}; UEI {_blank(r.uei)}; CAGE {_blank(r.cage)}; "
        f"SAM.gov expires {_say(r.sam_expires)}; last checked {_say(r.last_checked)}"
    )
    as_of = r.version.effective_from if r.version else None
    marker = Marker.NONE if r.version else Marker.UNKNOWN
    return Snap(value, text, marker, "Company registration", as_of)


def _certifications(bid: Bid, day: date) -> Snap:
    rows = certifications.certification_state(day).rows
    value = {
        "certifications": [
            {
                "certification_id": str(c.certification_id),
                "cert_type": c.cert_type,
                "type_name": c.type_name,
                "certifying_body": c.certifying_body,
                "number": c.number,
                "issued": _date(c.issued),
                "expires": _date(c.expires),
                "evidence_sha256": c.evidence.sha256 if c.evidence else None,
                "as_of": _iso(c.version.effective_from),
            }
            for c in rows
        ]
    }
    text = "; ".join(
        f"{c.type_name or c.cert_type} {_blank(c.number)}, expires {_say(c.expires)}" for c in rows
    )
    as_of = _latest(c.version.effective_from for c in rows)
    marker = Marker.NONE if rows else Marker.UNKNOWN
    return Snap(
        value,
        text or "Unknown – no certification recorded",
        marker,
        "Company certifications",
        as_of,
    )


def _cmmc(bid: Bid, day: date) -> Snap:
    c = cmmc.cmmc_status(bid.business_unit_id, day)
    interval = c.interval
    value = {
        "unit": c.unit,
        "status_kind": c.status_kind,
        "level": c.level,
        "identifiers": list(c.identifiers),
        "status_date": _date(c.status_date),
        "expires": _date(c.expires),
        "last_affirmed": _date(c.last_affirmed),
        "close_by": _date(c.close_by),
        "interval": None
        if interval is None
        else {
            "verified_value": interval.verified_value,
            "citation": interval.citation,
            "applies": interval.applies,
            "checked_by": interval.checked_by,
            "checked_date": _iso(interval.checked_date),
        },
    }
    text = (
        f"{c.status_kind} {c.level}; expires {_say(c.expires)}; "
        f"last affirmed {_say(c.last_affirmed)}"
    )
    as_of = c.version.effective_from if c.version else None
    marker = Marker.NONE if c.version else Marker.UNKNOWN
    return Snap(value, text, marker, "Company CMMC detail", as_of)


def _size_status(bid: Bid, day: date) -> Snap:
    """The company's size status for the bid's NAICS code (B17c2b; 4D.4 A, G-17). A blank
    NAICS code or no company row = Unknown. Whether it is "current" is TODO(design)."""
    found = company_size_status(bid, day)
    code = naics_of(bid)
    if found is None:
        value: dict[str, Any] = {
            "naics_code": "",
            "status": "Unknown",
            "as_of": None,
            "evidence_sha256": None,
        }
        return Snap(
            value, "Unknown – no NAICS code on the bid", Marker.UNKNOWN, "Bid routing", None
        )
    value = {
        "naics_code": code,
        "status": str(found.status),
        "as_of": _date(found.as_of),
        "size_standard": None if found.size_standard is None else found.size_standard.describe(),
        "evidence_sha256": found.evidence.sha256 if found.evidence else None,
    }
    text = f"NAICS {code}: {found.status}, as of {_say(found.as_of)}"
    marker = Marker.NONE if found.recorded else Marker.UNKNOWN
    as_of = found.version.effective_from if found.version else None
    return Snap(value, text, marker, "Company size status", as_of)


# field_key → reader; the capture_field rows are seeded by migration estimating 0003.
READERS: dict[str, Callable[[Bid, date], Snap]] = {
    "company_defaults": _defaults,
    "company_rom_settings": _rom,
    "company_late_change_window": _late_change,
    "company_markup_bases": _markup,
    "company_bonding": _bonding,
    "company_licences": _licences,
    "company_registration": _registration,
    "company_certifications": _certifications,
    "company_cmmc": _cmmc,
    "company_size_status": _size_status,  # seeded by estimating 0004 (B17c2b)
}


def take_snapshots(bid: Bid, *, by: User) -> BidVersion:
    """The Initial bid_version and its CompanyDefault snapshot rows (inside the caller's
    transaction: B17c1's start_parties())."""
    day = timezone.localdate()
    version = BidVersion.objects.create(
        bid=bid, seq=1, reason=VersionReason.INITIAL.value, created_by=by
    )
    for key, read in READERS.items():
        snap = read(bid, day)
        BidCaptureValue.objects.create(
            bid=bid,
            version=version,
            field_id=key,
            value_json=snap.value | {"text": snap.text},
            marker=snap.marker.value,
            provenance="CompanyDefault",
            source_ref=snap.source,
            as_of=snap.as_of,
            created_by=by,
        )
    take_typed(bid, version, by=by, day=day)
    release.seed(version, by=by)  # the 21 T12 rows (B25a)
    return version


def snapshot_rows(bid: Bid) -> list[BidCaptureValue]:
    """The latest version's snapshot rows, in capture_field order, for the bid page."""
    version = bid.versions.order_by("-seq").first()
    if version is None:
        return []
    rows = {r.field_id: r for r in version.capture_values.select_related("field")}
    return [rows[k] for k in READERS if k in rows]
