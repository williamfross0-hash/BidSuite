"""Company settings: size status by NAICS code (4D.3 group (1); B15c4b).

B15c4b (second part of B15c4, split 2026-11-28; plan Q1-Q9 as recommended, under the
standing approval of all plans and recommendations).

4D.3: "Size status by NAICS code: one row per NAICS code the company bids under, with the
size standard as the SBA table states it (a regulatory_check), the company's status (Small,
Other than small or Unknown), the as-of date and the SAM.gov representation it comes from as
evidence."
- One row set per NAICS code; each save is a new version (effective_from, reason); the latest
  effective_from on or before a day is in effect (plan Q5). Nothing is edited or deleted.
- Status is one of the three 4D.3 words; blank = Unknown. The as-of date is a TrackedDate,
  blank = Unknown (plan Q6). Nothing recorded = Unknown, never a guess (Appendix B B.3).
- The size standard is text as the SBA table states it, never a number; it is held with the
  4D.6 regulatory_check columns (verified_value, citation, official_source, section, url,
  applies, rationale, checked_by, checked_date). A size standard needs its citation (4D.6
  "citation text NOT NULL"); applies is Not verified unless the Administrator records Yes or
  No (plan Q2-Q3). The Bid block copies these into the bid's own regulatory_check row at bid
  start (4D.4 A "copied from the company row for that NAICS, with its regulatory_check";
  4D.6 versioning rule; plan Q1).
- The SAM.gov representation evidence file is optional (plan Q8); it follows the B15e file
  pattern: 4C not-classified tick, clamd scan fail closed, SHA-256, kept read-only at
  <files root>/_sizestatus/<sha256>. A new version with no new file keeps the evidence of
  the version it replaces.
- Administrators only; no second approval (not an Appendix B row); applies when saved. Each
  save writes B12a change-log rows (person, reason) and an "Administrator action" event.

TODO(design): 4D.3 states no format for a NAICS code in the sections read; it is text,
trimmed, 1-20 characters (plan Q4).
TODO(design): 4D.4 A "recorded and current" and 4D.5 G-17 "Unknown, Not verified or expired":
4D.3 gives a size status no expiry or re-check period, so nothing here decides "current";
size_status() reports recorded and the as-of date for G-17 / release check 19 (plan Q7).
TODO(design): 4D.3 does not say whether the evidence file is required for Small; optional
(plan Q8). 4C sets no upload size limit (as B13a).
TODO(design): 4D.6 regulatory_check has no approval_id column (the B15c4 split note named
one); not built. req_id, package_item_id and material are bid-level and not filled here.
"""

import hashlib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.companysettings import AnyUser, SettingRefused
from app.core.files import files_root
from app.core.library import _store
from app.core.licences import _admin, _event, _stamped, _today, date_entry, date_text
from app.core.models import Applies, SizeStatus, SizeStatusVersion
from app.core.scan import ScanUnavailable, scan_stream
from app.rules.datagate import ClassifiedImportRefused, require_not_classified
from app.rules.tracked import TrackedDate

SIZE_DIR = "_sizestatus"  # cannot clash with a bid folder (bid references start alnum)
SOURCE = "Company size status"
SUBJECT_TYPE = "Size standard"  # 4D.6 regulatory_check.subject_type
NAICS_MAX = 20  # plan Q4 (build choice)
NOTHING_RECORDED = "no size status recorded for this NAICS code (Appendix B B.3)"


@dataclass(frozen=True)
class SizeStandard:
    """The size standard as a 4D.6 regulatory_check (company level; no bid or version)."""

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

    def describe(self) -> str:
        return f"{self.verified_value} (applies: {self.applies}; {self.citation})"


@dataclass(frozen=True)
class Evidence:
    """The SAM.gov representation file kept read-only under the files root."""

    name: str
    sha256: str
    size: int
    folder: str = SIZE_DIR  # B15c5a: certifications keep theirs under their own folder

    def path(self) -> Path:
        return files_root() / self.folder / self.sha256


@dataclass(frozen=True)
class NaicsSizeStatus:
    """The company's size status for one NAICS code on a day; Unknown when none recorded."""

    naics_code: str
    version: SizeStatusVersion | None
    status: SizeStatus
    as_of: TrackedDate
    size_standard: SizeStandard | None  # None = Unknown
    evidence: Evidence | None

    @property
    def recorded(self) -> bool:
        """A status other than Unknown is recorded. Whether it is current is TODO(design)."""
        return self.status != SizeStatus.UNKNOWN

    def describe(self) -> str:
        standard = "Unknown" if self.size_standard is None else self.size_standard.describe()
        return (
            f"NAICS {self.naics_code}: {self.status} as of {date_text(self.as_of)}; "
            f"size standard {standard}; "
            f"{'evidence on file' if self.evidence else 'no evidence file'}"
        )


def normalise_naics(text: str) -> str:
    code = text.strip()
    if not code:
        raise SettingRefused("NAICS code: enter the code")
    if len(code) > NAICS_MAX or any(c.isspace() for c in code):
        raise SettingRefused(f"NAICS code: up to {NAICS_MAX} characters, no spaces")
    return code


def _evidence(v: SizeStatusVersion) -> Evidence | None:
    if not v.evidence_sha256 or v.evidence_size is None:
        return None
    return Evidence(v.evidence_name, v.evidence_sha256, v.evidence_size)


def _status(v: SizeStatusVersion) -> NaicsSizeStatus:
    standard = None
    if v.size_standard:
        standard = SizeStandard(
            v.size_standard,
            v.citation,
            v.official_source or None,
            v.section or None,
            v.url or None,
            Applies(v.applies),
            v.rationale or None,
            v.checked_by or None,
            v.checked_date,
        )
    as_of = _stamped(getattr(v, "as_of"), SOURCE, v.effective_from)  # noqa: B009
    return NaicsSizeStatus(v.naics_code, v, SizeStatus(v.status), as_of, standard, _evidence(v))


def _in_effect(naics_code: str, day: date) -> SizeStatusVersion | None:
    return (
        SizeStatusVersion.objects.filter(naics_code=naics_code, effective_from__lte=day)
        .order_by("-effective_from", "-version_id")
        .first()
    )


def size_status(naics_code: str, day: date | None = None) -> NaicsSizeStatus:
    """The status in effect for a NAICS code on a day (today by default); Unknown when none.

    For the bid-start wizard (4D.4 A naics_code, size_standard) and gate G-17 / release
    check 19.
    """
    code = naics_code.strip()
    found = _in_effect(code, _today(day)) if code else None
    if found is None:
        return NaicsSizeStatus(
            code, None, SizeStatus.UNKNOWN, TrackedDate.unknown(NOTHING_RECORDED), None, None
        )
    return _status(found)


def size_statuses(day: date | None = None) -> list[NaicsSizeStatus]:
    """Every NAICS code with a version in effect on the day, by code."""
    codes = SizeStatusVersion.objects.filter(effective_from__lte=_today(day)).values_list(
        "naics_code", flat=True
    )
    return [size_status(code, day) for code in sorted(set(codes))]


def history() -> list[SizeStatusVersion]:
    return list(SizeStatusVersion.objects.order_by("naics_code", "-effective_from", "-version_id"))


def _choice[C: (SizeStatus, Applies)](kind: type[C], text: str, blank: C, what: str) -> C:
    text = text.strip()
    if not text:
        return blank
    try:
        return kind(text)
    except ValueError:
        allowed = ", ".join(kind.values)
        raise SettingRefused(f"{what}: choose one of {allowed}") from None


def _store_evidence(
    name: str,
    data: bytes,
    attested_unclassified: bool,
    folder: str = SIZE_DIR,
    default_name: str = "sam-representation",
) -> Evidence:
    try:
        require_not_classified(attested_unclassified)
    except ClassifiedImportRefused:
        raise SettingRefused("tick that the file is not classified (4C)") from None
    if not data:
        raise SettingRefused("the evidence file is empty")
    try:
        result = scan_stream([data])
    except ScanUnavailable:
        raise SettingRefused("the malware scanner is unavailable; try again later", 503) from None
    if not result.clean:
        raise SettingRefused(f"the file failed the malware scan ({result.signature})")
    sha256 = hashlib.sha256(data).hexdigest()
    _store(files_root() / folder, iter([data]), sha256)
    return Evidence(name.strip()[:255] or default_name, sha256, len(data), folder)


def save_size_status(
    user: AnyUser,
    naics_code: str,
    effective_from: date,
    status: str,
    as_of_text: str,
    size_standard: str,
    citation: str,
    reason: str,
    *,
    official_source: str = "",
    section: str = "",
    url: str = "",
    applies: str = "",
    rationale: str = "",
    evidence_name: str = "",
    evidence_data: bytes | None = None,
    attested_unclassified: bool = False,
) -> SizeStatusVersion:
    """Save a new version of a NAICS code's size status. Administrators only (plan Q9)."""
    me, reason = _admin(user, reason)
    code = normalise_naics(naics_code)
    chosen = _choice(SizeStatus, status, SizeStatus.UNKNOWN, "Status")
    applies_to = _choice(Applies, applies, Applies.NOT_VERIFIED, "Applies")
    as_of = date_entry(as_of_text, "As-of date")
    standard, citation = size_standard.strip(), citation.strip()
    if standard and not citation:
        raise SettingRefused("a size standard needs its citation (4D.6 regulatory_check)")
    if not standard and applies_to != Applies.NOT_VERIFIED:
        raise SettingRefused("enter the size standard before recording that it applies")
    with transaction.atomic(), audit_context(person=me, reason=reason):
        evidence: Evidence | None
        if evidence_data is not None:
            evidence = _store_evidence(evidence_name, evidence_data, attested_unclassified)
        else:
            earlier = _in_effect(code, effective_from)
            evidence = None if earlier is None else _evidence(earlier)
        checked = applies_to != Applies.NOT_VERIFIED
        version = SizeStatusVersion(
            naics_code=code,
            status=chosen,
            size_standard=standard,
            citation=citation if standard else "",
            official_source=official_source.strip(),
            section=section.strip(),
            url=url.strip(),
            applies=applies_to,
            rationale=rationale.strip(),
            checked_by=me if checked else "",
            checked_date=timezone.localdate() if checked else None,
            evidence_name="" if evidence is None else evidence.name,
            evidence_sha256="" if evidence is None else evidence.sha256,
            evidence_size=None if evidence is None else evidence.size,
            effective_from=effective_from,
            reason=reason,
            changed_by=me,
        )
        setattr(version, "as_of", as_of)  # noqa: B010 (TrackedDateField property)
        version.save()
        _event(
            me,
            "size status saved",
            {
                "naics_code": code,
                "version_id": version.version_id,
                "effective_from": effective_from.isoformat(),
                "status": chosen.value,
                "as_of": date_text(as_of),
                "size_standard_applies": applies_to.value if standard else "Unknown",
                "evidence_sha256": None if evidence is None else evidence.sha256,
                "reason": reason,
            },
        )
        return version
