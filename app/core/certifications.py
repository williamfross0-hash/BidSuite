"""Company settings: socioeconomic certifications (4D.3 group (2); B15c5a).

B15c5a (first part of B15c5, split 2026-11-28; plan Q1-Q9 as recommended, under the
standing approval of all plans and recommendations; B15c5b = CMMC detail per business unit).

4D.3: "(2) Socioeconomic certifications: type (8(a), HUBZone, SDVOSB, WOSB, EDWOSB, a state or
local certification such as DBE, MBE or WBE, or other), certifying body, number, issue and
expiry dates and an evidence file; an expired certification fails."
- 4D.6 has no certification table: CompanyCertification (permanent id) + CertificationVersion,
  on the B15c4a licence pattern (plan Q1). Each save is a new version; the latest
  effective_from on or before a day is in effect. Nothing is edited or deleted.
- Company-wide (plan Q2). Type is one of the 4D.3 values, "State or local" or "Other" each
  with a name text; blank = Unknown (plan Q3). Text and dates left blank read Unknown, never
  a guess (Appendix B B.3; plan Q4).
- Expired fails: expiry before the day judged (today, or the bid date a bid passes as on).
  Expiry Unknown = Unknown, neither passed nor failed (plan Q5). Nothing recorded = Unknown.
- The evidence file is optional (plan Q7); B15e / B15c4b pattern: 4C not-classified tick,
  clamd scan fail closed, SHA-256, read-only at <files root>/_certifications/<sha256>. A new
  version with no new file keeps the evidence of the version it replaces.
- Administrators only; no second approval (not an Appendix B row); applies when saved. Each
  save writes B12a change-log rows (person, reason) and an "Administrator action" event.

TODO(design): 4D.3 does not say whether certifications are company-wide or per business unit;
company-wide (plan Q2).
TODO(design): 4D.3 "a state or local certification such as DBE, MBE or WBE": one "State or
local" type with a name text, not DBE / MBE / WBE as separate types (plan Q3).
TODO(design): 4D.3 states no rule for the issue date (for example an issue date after the
day judged); it is recorded and shown only (plan Q5). 4D.3 does not say whether the evidence
file is required; optional (plan Q7).
TODO(design): 4D.4 A / 4D.5 G-17 "a certification the set-aside needs": which certification
a set_aside_type needs is the Bid block's; nothing is mapped here (plan Q6).
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from uuid import UUID

from django.db import transaction

from app.core.audit import audit_context
from app.core.companysettings import AnyUser, SettingRefused
from app.core.licences import _admin, _before, _event, _stamped, _today, date_entry, date_text
from app.core.models import CertificationType, CertificationVersion, CompanyCertification
from app.core.sizestatus import Evidence, _store_evidence
from app.rules.tracked import TrackedDate

CERT_DIR = "_certifications"  # cannot clash with a bid folder (bid references start alnum)
SOURCE = "Company certification"
NAMED = (CertificationType.STATE_OR_LOCAL, CertificationType.OTHER)
NOTHING_RECORDED = "Unknown – no certification recorded (Appendix B B.3)"


class CertState(StrEnum):
    """A certification judged on a day (4D.3 "an expired certification fails")."""

    FAILED = "Expired – fails"
    UNKNOWN = "Unknown"  # expiry Unknown: neither passed nor failed (plan Q5)
    NOT_EXPIRED = "Not expired"


@dataclass(frozen=True)
class Certification:
    """A certification as in effect on a day; each blank part (None) is Unknown."""

    certification_id: UUID
    version: CertificationVersion
    cert_type: CertificationType
    type_name: str | None
    certifying_body: str | None
    number: str | None
    issued: TrackedDate
    expires: TrackedDate
    evidence: Evidence | None

    def label(self) -> str:
        if self.cert_type in NAMED:
            return f"{self.cert_type}: {self.type_name or 'name Unknown'}"
        return str(self.cert_type)

    def state(self, on: date | None = None) -> CertState:
        """Judged against on (a bid date), else today."""
        before = _before(self.expires, _today(on))
        if before is None:
            return CertState.UNKNOWN
        return CertState.FAILED if before else CertState.NOT_EXPIRED

    def failed(self, on: date | None = None) -> bool:
        return self.state(on) == CertState.FAILED


def _evidence(v: CertificationVersion) -> Evidence | None:
    if not v.evidence_sha256 or v.evidence_size is None:
        return None
    return Evidence(v.evidence_name, v.evidence_sha256, v.evidence_size, CERT_DIR)


def _certification(v: CertificationVersion) -> Certification:
    def stamped(name: str) -> TrackedDate:
        return _stamped(getattr(v, name), SOURCE, v.effective_from)

    return Certification(
        v.certification_id,
        v,
        CertificationType(v.cert_type),
        v.type_name or None,
        v.certifying_body or None,
        v.number or None,
        stamped("issued"),
        stamped("expires"),
        _evidence(v),
    )


def _in_effect(certification_id: UUID, day: date) -> CertificationVersion | None:
    return (
        CertificationVersion.objects.filter(
            certification_id=certification_id, effective_from__lte=day
        )
        .order_by("-effective_from", "-version_id")
        .first()
    )


def certifications(day: date | None = None) -> list[Certification]:
    """Every certification with a version in effect on the day, in the order recorded."""
    found: dict[UUID, CertificationVersion] = {}
    rows = CertificationVersion.objects.filter(effective_from__lte=_today(day)).order_by(
        "effective_from", "version_id"
    )
    for v in rows:
        found[v.certification_id] = v  # later versions replace earlier ones
    order = {
        c.certification_id: n
        for n, c in enumerate(CompanyCertification.objects.order_by("created_at", "pk"))
    }
    return [
        _certification(v) for v in sorted(found.values(), key=lambda v: order[v.certification_id])
    ]


@dataclass(frozen=True)
class CertificationState:
    """The certifications in effect on a day, judged against a day (today or a bid date).

    For the bid-start wizard and gate G-17 / release check 19: unknown is True when nothing
    is recorded; failed lists the expired ones; expiry_unknown those whose expiry is Unknown.
    """

    rows: list[Certification]
    on: date

    @property
    def unknown(self) -> bool:
        return not self.rows

    @property
    def failed(self) -> list[Certification]:
        return [r for r in self.rows if r.state(self.on) == CertState.FAILED]

    @property
    def expiry_unknown(self) -> list[Certification]:
        return [r for r in self.rows if r.state(self.on) == CertState.UNKNOWN]

    def of_type(self, cert_type: CertificationType) -> list[Certification]:
        return [r for r in self.rows if r.cert_type == cert_type]

    def describe(self) -> str:
        if not self.rows:
            return NOTHING_RECORDED
        text = f"{len(self.rows)} recorded"
        if self.failed:
            text += f", {len(self.failed)} expired (fails)"
        if self.expiry_unknown:
            text += f", {len(self.expiry_unknown)} with expiry Unknown"
        return text


def certification_state(day: date | None = None, on: date | None = None) -> CertificationState:
    """Certifications in effect on day; expiry is judged against on (a bid date), else day."""
    return CertificationState(certifications(day), on or _today(day))


def history() -> list[CertificationVersion]:
    return list(
        CertificationVersion.objects.order_by("certification_id", "-effective_from", "-version_id")
    )


def _type(text: str) -> CertificationType:
    """One of the 4D.3 types; blank = Unknown (plan Q3)."""
    text = text.strip()
    if not text:
        return CertificationType.UNKNOWN
    try:
        return CertificationType(text)
    except ValueError:
        raise SettingRefused(f"Type: choose one of {', '.join(CertificationType.values)}") from None


def save_certification(
    user: AnyUser,
    certification_id: str | None,
    effective_from: date,
    cert_type: str,
    type_name: str,
    certifying_body: str,
    number: str,
    issued_text: str,
    expires_text: str,
    reason: str,
    *,
    evidence_name: str = "",
    evidence_data: bytes | None = None,
    attested_unclassified: bool = False,
) -> CertificationVersion:
    """Record a new certification (id None) or a new version of one. Administrators only."""
    me, reason = _admin(user, reason)
    chosen = _type(cert_type)
    name, body, num = (t.strip() for t in (type_name, certifying_body, number))
    if name and chosen not in NAMED:
        raise SettingRefused('a name is entered only for "State or local" or "Other"')
    issued = date_entry(issued_text, "Issue date")
    expires = date_entry(expires_text, "Expiry date")
    entered = chosen != CertificationType.UNKNOWN or any((name, body, num))
    if not entered and issued.value is None and expires.value is None and evidence_data is None:
        raise SettingRefused("enter at least one of type, body, number, dates or a file")
    with transaction.atomic(), audit_context(person=me, reason=reason):
        if certification_id:
            try:
                record = CompanyCertification.objects.get(certification_id=UUID(certification_id))
            except ValueError, CompanyCertification.DoesNotExist:
                raise SettingRefused("that certification is not in company settings", 404) from None
            action = "certification changed"
        else:
            record = CompanyCertification(created_by=me)
            record.save()
            action = "certification recorded"
        evidence: Evidence | None
        if evidence_data is not None:
            evidence = _store_evidence(
                evidence_name, evidence_data, attested_unclassified, CERT_DIR, "certificate"
            )
        else:
            earlier = _in_effect(record.certification_id, effective_from)
            evidence = None if earlier is None else _evidence(earlier)
        version = CertificationVersion(
            certification=record,
            cert_type=chosen,
            type_name=name,
            certifying_body=body,
            number=num,
            evidence_name="" if evidence is None else evidence.name,
            evidence_sha256="" if evidence is None else evidence.sha256,
            evidence_size=None if evidence is None else evidence.size,
            effective_from=effective_from,
            reason=reason,
            changed_by=me,
        )
        setattr(version, "issued", issued)  # noqa: B010 (TrackedDateField property)
        setattr(version, "expires", expires)  # noqa: B010
        version.save()
        _event(
            me,
            action,
            {
                "certification_id": str(record.certification_id),
                "version_id": version.version_id,
                "effective_from": effective_from.isoformat(),
                "type": chosen.value,
                "expires": date_text(expires),
                "evidence_sha256": None if evidence is None else evidence.sha256,
                "reason": reason,
            },
        )
        return version
