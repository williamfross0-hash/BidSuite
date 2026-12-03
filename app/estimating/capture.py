"""Capture registry: resolving and recording bid-time values (block B57a; design 4D.2, 4D.6).

4D.2 2 "Resolution order for a value used on a bid version: bid-version value → bid value →
company default snapshot → Unknown." 4D.2 4 "Every captured value is Tracked (5.1): value,
marker, source reference, as-of date and provenance ... Nothing missing is ever stored as
zero." 4D.2 "A CopiedFromBid value is Not verified until a person confirms it."

Values with no typed home live in bid_capture_value (4D.6); a field whose registry storage
is a typed column (bid.*, bid_routing.*) is read from that column. Fields kept in their own
tables (bid_threshold_tier, bid_team_member, regulatory_check, redaction_authorization,
T5-S lines) are read by their own services, not here.

TODO(design): 4D.2 3 "Overriding a dollar threshold or an approver also needs an approval
record from the Bid Manager" and "refresh from company settings" (G-10): block B57b.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date

from django.db import transaction

from app.core.audit import audit_context
from app.estimating.models import (
    Bid,
    BidCaptureValue,
    BidRouting,
    BidTeamMember,
    BidVersion,
    CaptureField,
)
from app.rules.contracts import Marker

CAPTURE_STORAGE = "bid_capture_value.value_json"
COMPANY_DEFAULT = "CompanyDefault"
USER_ENTERED = "UserEntered"
COPIED_FROM_BID = "CopiedFromBid"
RECORDABLE = frozenset({USER_ENTERED, "DocumentExtracted", "AIProposedAccepted", COPIED_FROM_BID})


class CaptureRefused(ValueError):
    """A capture value cannot be recorded or read here (the message says why)."""


@dataclass(frozen=True)
class Resolved:
    """The value a bid version uses, and where it came from (4D.2 2)."""

    field_key: str
    value: str | None
    marker: Marker
    provenance: str  # "" when Unknown
    source_ref: str
    as_of: date | None
    level: str  # "Bid version", "Bid", "Company default", "Bid record", "Unknown"

    @property
    def known(self) -> bool:
        return self.value is not None and self.marker in (Marker.NONE, Marker.KNOWN_ZERO)


def _routing(bid: Bid) -> BidRouting | None:
    return BidRouting.objects.filter(bid=bid).first()  # not bid.routing (cached, B50 note)


def _flag(value: bool) -> str:
    return "true" if value else "false"


# Typed columns written by the bid-start wizard (B17a/B17b), read in place.
BID_COLUMNS: dict[str, Callable[[Bid], str]] = {
    "bid.procurement_phase": lambda bid: bid.procurement_phase,
    "bid.price_required_this_phase": lambda bid: _flag(bid.price_required_this_phase),
    "bid.bid_type": lambda bid: bid.bid_type,
}
ROUTING_COLUMNS = {
    f"bid_routing.{name}": name
    for name in (
        "funding_source",
        "evaluated_price_rule",
        "naics_code",
        "set_aside_type",
        "subcontracting_plan_required",
    )
}


def field(field_key: str) -> CaptureField:
    found = CaptureField.objects.filter(field_key=field_key).first()
    if found is None:
        raise CaptureRefused(f"{field_key} is not in the capture registry")
    return found


def _unknown(key: str) -> Resolved:
    return Resolved(key, None, Marker.UNKNOWN, "", "", None, "Unknown")


def _typed(spec: CaptureField, value: object) -> Resolved:
    raw = str(value or "").strip()
    if raw in ("", Marker.UNKNOWN.value):
        return _unknown(spec.field_key)
    if raw == Marker.NOT_VERIFIED.value:
        return Resolved(spec.field_key, None, Marker.NOT_VERIFIED, USER_ENTERED, spec.storage,
                        None, "Bid record")  # fmt: skip
    return Resolved(spec.field_key, raw, Marker.NONE, USER_ENTERED, spec.storage, None,
                    "Bid record")  # fmt: skip


def _from_row(row: BidCaptureValue, level: str) -> Resolved:
    value = row.value_json.get("value")
    return Resolved(
        row.field_id,
        None if value is None else str(value),
        Marker(row.marker or Marker.NONE.value),
        row.provenance,
        row.source_ref,
        row.as_of,
        level,
    )


def latest_version(bid: Bid) -> BidVersion | None:
    return BidVersion.objects.filter(bid=bid).order_by("-seq").first()


def resolve(bid: Bid, field_key: str, version: BidVersion | None = None) -> Resolved:
    """Read a single capture value with the same precedence as the Missing Inputs panel."""
    spec = field(field_key)
    found = resolve_fields(bid, [spec], version)
    if field_key not in found:
        raise CaptureRefused(f"{field_key} lives in {spec.storage}; read it with its service")
    return found[field_key]


def resolve_fields(
    bid: Bid, specs: Sequence[CaptureField], version: BidVersion | None = None
) -> dict[str, Resolved]:
    """Read supported fields together. Other tables have their own gates and services."""
    routing = _routing(bid) if any(s.storage in ROUTING_COLUMNS for s in specs) else None
    found: dict[str, Resolved] = {}
    stored = []
    for spec in specs:
        if spec.storage in BID_COLUMNS:
            found[spec.field_key] = _typed(spec, BID_COLUMNS[spec.storage](bid))
        elif spec.storage in ROUTING_COLUMNS:
            raw = getattr(routing, ROUTING_COLUMNS[spec.storage], "")
            found[spec.field_key] = _typed(spec, raw)
        elif spec.storage == CAPTURE_STORAGE:
            stored.append(spec.field_key)
            found[spec.field_key] = _unknown(spec.field_key)
    if not stored:
        return found
    version = version or latest_version(bid)
    if version is None:
        return found
    rows = BidCaptureValue.objects.filter(
        bid=bid, field_id__in=stored, version__seq__lte=version.seq
    ).order_by("-version__seq")
    # Newest entered value wins, even over a more recent company default.
    for row in rows:
        previous = found[row.field_id]
        if previous.level == "Unknown" or (
            previous.provenance == COMPANY_DEFAULT and row.provenance != COMPANY_DEFAULT
        ):
            level = "Bid version" if row.version_id == version.pk else "Bid"
            if row.provenance == COMPANY_DEFAULT:
                level = "Company default"
            found[row.field_id] = _from_row(row, level)
    return found


def _on_team(bid: Bid, person: str) -> bool:
    return (
        person.isdecimal() and BidTeamMember.objects.filter(bid=bid, user_id=int(person)).exists()
    )


def record(
    bid: Bid,
    field_key: str,
    value: str,
    *,
    by: str,
    provenance: str = USER_ENTERED,
    marker: Marker = Marker.NONE,
    source_ref: str = "",
    as_of: date | None = None,
    override_reason: str = "",
) -> BidCaptureValue:
    """Record a bid-time value on the bid's latest version (4D.2 3, 4).

    Overriding a company default needs a reason; a CopiedFromBid value is stored Not
    verified whatever marker is given; nothing blank is stored (Unknown is no row)."""
    spec = field(field_key)
    if spec.storage != CAPTURE_STORAGE:
        raise CaptureRefused(f"{field_key} is recorded in {spec.storage}, not here")
    if provenance not in RECORDABLE:
        raise CaptureRefused(f"provenance {provenance} is not recorded by a person")
    if not value.strip():
        raise CaptureRefused("a blank value is Unknown: leave the field unrecorded")
    if marker not in (Marker.NONE, Marker.NOT_VERIFIED):
        raise CaptureRefused("a recorded value is plain or Not verified")
    if provenance == COPIED_FROM_BID:
        marker = Marker.NOT_VERIFIED  # 4D.2: until a person confirms it
    with transaction.atomic(), audit_context(person=by, source="user"):
        if not _on_team(bid, by):
            raise CaptureRefused("only the bid team records bid values")
        has_default = BidCaptureValue.objects.filter(
            bid=bid, field_id=field_key, provenance=COMPANY_DEFAULT
        ).exists()
        if has_default and not override_reason.strip():
            raise CaptureRefused("overriding a company default needs a reason (4D.2 3)")
        version = latest_version(bid)
        if version is None:
            raise CaptureRefused("the bid has no version")
        row = BidCaptureValue.objects.filter(bid=bid, version=version, field_id=field_key).first()
        if row is None:
            row = BidCaptureValue(bid=bid, version=version, field_id=field_key,
                                  created_by_id=int(by))  # fmt: skip
        row.value_json = {
            "value": value.strip(),
            "marker": marker.value,
            "source": source_ref,
            "as_of": as_of.isoformat() if as_of else None,
            "text": value.strip(),
        }
        row.marker, row.provenance, row.source_ref = marker.value, provenance, source_ref
        row.as_of, row.override_reason = as_of, override_reason.strip()
        row.updated_by_id = int(by)
        row.save()
        return row


def confirm(bid: Bid, field_key: str, *, by: str) -> BidCaptureValue:
    """A person confirms a CopiedFromBid value on the latest version: it stops being Not
    verified; its provenance stays CopiedFromBid (4D.2)."""
    with transaction.atomic(), audit_context(person=by, source="user"):
        if not _on_team(bid, by):
            raise CaptureRefused("only the bid team confirms bid values")
        version = latest_version(bid)
        row = BidCaptureValue.objects.filter(
            bid=bid, version=version, field_id=field_key, provenance=COPIED_FROM_BID
        ).first()
        if row is None or row.marker != Marker.NOT_VERIFIED.value:
            raise CaptureRefused(f"no CopiedFromBid value of {field_key} waits for confirmation")
        row.marker = Marker.NONE.value
        row.value_json = {**row.value_json, "marker": Marker.NONE.value}
        row.updated_by_id = int(by)
        row.save()
        return row
