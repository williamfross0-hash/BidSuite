"""Approval records and approval authority (design 5.4; block B08).

5.4: "Human-only actions (Guide §8) are buttons that create an ApprovalRecord (action,
official's name and role, date, evidence file). The AI layer has no API to create these
records. Approval authority comes from the role table, not from typed text."

ApprovalRecord here is a value object. Decided at the B08 plan (2026-11-27): the
database model, which needs the person, designation and evidence-file records owned by
app.core, is built in core's block. Authority is checked through AuthorityLookup, which
core implements over the role table; a designation written on a record never grants
authority by itself.

TODO(design): the Guide §8 action names were not in B08's reading list; actions are
plain strings chosen by the calling module.
"""

from dataclasses import dataclass
from datetime import date
from typing import Protocol

__all__ = [
    "AUTHORIZED_OFFICIAL",
    "ApprovalRecord",
    "AuthorityLookup",
    "has_authority",
]

# Designation named in 5.3 (bid WITHDRAWN). Holding it is decided by the role table.
AUTHORIZED_OFFICIAL = "Authorized Official"


@dataclass(frozen=True)
class ApprovalRecord:
    """One human approval: action, person, official's name, designation, date, evidence."""

    action: str
    person: str  # stable identifier of the person in the role table
    official_name: str
    designation: str
    on: date
    evidence_file: str  # reference to the uploaded evidence file

    def __post_init__(self) -> None:
        for name in ("action", "person", "official_name", "designation", "evidence_file"):
            text = getattr(self, name)
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"an approval record needs {name}")
        if not isinstance(self.on, date):
            raise TypeError("on must be a date")


class AuthorityLookup(Protocol):
    """The role table (implemented by app.core): does this person hold this designation?"""

    def holds(self, person: str, designation: str) -> bool: ...


def has_authority(
    record: ApprovalRecord, authority: AuthorityLookup, designation: str | None = None
) -> bool:
    """True only if the role table says the record's person holds the needed designation.

    With designation given, the record must also be made under that designation.
    """
    needed = record.designation if designation is None else designation
    if record.designation != needed:
        return False
    return authority.holds(record.person, needed)
