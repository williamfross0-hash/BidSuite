"""Evidence classes and the Conditional flag (design 5.2, 5.3; block B08).

5.2: "Each stored fact carries one class ... VerifiedSource, Calculation, Judgment
(requires basis, owner, approver) or OpenItem. AI output enters as NotVerified until a
person accepts it against its cited source."
5.3: "A Conditional flag can sit on any recommendation and must list the missing evidence."

TODO(design): 5.2 names no field rule for VerifiedSource, Calculation or OpenItem; only
Judgment's three fields are enforced here.
"""

from dataclasses import dataclass, replace
from enum import StrEnum

__all__ = ["ConditionalFlag", "EvidenceClass", "EvidenceTag", "accept", "ai_output"]


class EvidenceClass(StrEnum):
    VERIFIED_SOURCE = "VerifiedSource"
    CALCULATION = "Calculation"
    JUDGMENT = "Judgment"
    OPEN_ITEM = "OpenItem"
    NOT_VERIFIED = "NotVerified"


def _filled(text: str | None) -> bool:
    return text is not None and text.strip() != ""


@dataclass(frozen=True)
class EvidenceTag:
    """The evidence class of one stored fact, with the fields its class requires."""

    evidence_class: EvidenceClass
    source_ref: str | None = None
    basis: str | None = None
    owner: str | None = None
    approver: str | None = None
    accepted_by: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.evidence_class, EvidenceClass):
            raise TypeError("evidence_class must be an EvidenceClass")
        if self.evidence_class is EvidenceClass.JUDGMENT:
            missing = [
                name for name in ("basis", "owner", "approver") if not _filled(getattr(self, name))
            ]
            if missing:
                raise ValueError(f"Judgment requires {', '.join(missing)}")


def ai_output(citation: str | None = None) -> EvidenceTag:
    """AI output always enters as NotVerified (5.2), with its citation if it gave one."""
    return EvidenceTag(EvidenceClass.NOT_VERIFIED, source_ref=citation)


def accept(
    tag: EvidenceTag,
    *,
    person: str,
    cited_source: str,
    as_class: EvidenceClass = EvidenceClass.VERIFIED_SOURCE,
    basis: str | None = None,
    owner: str | None = None,
    approver: str | None = None,
) -> EvidenceTag:
    """A person accepts a NotVerified fact against its cited source (5.2)."""
    if tag.evidence_class is not EvidenceClass.NOT_VERIFIED:
        raise ValueError("only a NotVerified fact can be accepted")
    if not _filled(person):
        raise ValueError("acceptance needs the accepting person")
    if not _filled(cited_source):
        raise ValueError("acceptance needs the cited source")
    if as_class is EvidenceClass.NOT_VERIFIED:
        raise ValueError("an accepted fact cannot stay NotVerified")
    return replace(
        tag,
        evidence_class=as_class,
        source_ref=cited_source,
        accepted_by=person,
        basis=basis,
        owner=owner,
        approver=approver,
    )


@dataclass(frozen=True)
class ConditionalFlag:
    """A Conditional flag on a recommendation: it must list the missing evidence (5.3)."""

    missing_evidence: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.missing_evidence:
            raise ValueError("a Conditional flag must list the missing evidence")
        if not all(_filled(item) for item in self.missing_evidence):
            raise ValueError("each missing-evidence entry must be described")
