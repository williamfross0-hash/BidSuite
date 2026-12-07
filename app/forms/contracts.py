"""Frozen contracts for app.forms (design 7.10, 4C; block B31a).

Typed enums, dataclasses, exceptions and Protocol signatures only, no logic. Later
blocks import them and never change them (CLAUDE.md 4).

- The form library register (7.10 "one register row per item") is seeded once from
  library/forms/00_Form_Library_Register.xlsx. Downloaded and Original template rows carry
  a file in the Master Library (4C) with the register's SHA-256; Link only and Licence
  required rows are records with no file. Every edition stays Not verified (7.10).
- SF 30 "Native import" (7.10): each SF 30 creates an addendum record that reopens the
  affected steps (7.3) and an acknowledgment row on the bid form.
- Native fill (7.10): a filler fills fields only. Signature, certification and
  bond-execution fields are always left blank (CLAUDE.md 5); every other fillable field it
  leaves blank is listed with the bid field that would fill it (7.10 form fill review).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from app.rules.contracts import Marker

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid, ChangeEvent


class FormStatus(StrEnum):
    """The register's Status column (7.10 form library package)."""

    DOWNLOADED = "Downloaded"
    ORIGINAL_TEMPLATE = "Original template"
    LINK_ONLY = "Link only"
    LICENCE_REQUIRED = "Licence required"


# Statuses whose register row carries a file loaded into the Master Library (B31 prompt).
FILE_STATUSES = frozenset({FormStatus.DOWNLOADED, FormStatus.ORIGINAL_TEMPLATE})

# 7.10: "every edition stays subject to the bid-date check"; nothing is verified for a bid.
EDITION_MARKER = Marker.NOT_VERIFIED


@dataclass(frozen=True)
class RegisterRow:
    """One row of the form library register, as written there (7.10).

    file is the path inside the library folder ("" when the row has no file); sha256 is
    "" when the row has no file.
    """

    form_id: str  # register ID, for example "FL-010"
    category: str
    bid_types: str
    industry: str
    jurisdiction: str
    issuer: str
    form_no: str
    title: str
    edition: str  # "Edition (from the file)", verbatim
    source_url: str
    retrieved: str
    status: FormStatus
    note: str
    file: str
    sha256: str
    use: str  # "BidSuite use"


class FieldKind(StrEnum):
    """What a fillable PDF field is, for the filler and the 7.10 fill review."""

    FILL = "Fill"  # filled from a bid field
    SIGNATURE = "Signature"  # always left blank
    CERTIFICATION = "Certification"  # always left blank
    BOND_EXECUTION = "Bond execution"  # always left blank
    GOVERNMENT = "Government"  # "To be completed by the Government": left blank
    NOT_MAPPED = "Not mapped"  # no bid field named for it: left blank and listed


# Kinds a filler never writes, whatever value it is given (CLAUDE.md 5, 7.10).
NEVER_FILLED = frozenset({FieldKind.SIGNATURE, FieldKind.CERTIFICATION, FieldKind.BOND_EXECUTION})


@dataclass(frozen=True)
class FieldMapEntry:
    """One fillable field of a form's edition: its PDF field name, the form's item label,
    what it is and which bid field fills it ("" when none)."""

    pdf_field: str
    label: str
    kind: FieldKind
    bid_field: str


@dataclass(frozen=True)
class FormMap:
    """The field map of one register row (one edition of one form)."""

    form_id: str
    form_no: str
    edition: str
    fields: tuple[FieldMapEntry, ...]


@dataclass(frozen=True)
class FilledValue:
    pdf_field: str
    value: str
    source: str  # the bid record it came from


@dataclass(frozen=True)
class BlankField:
    """A fillable field left blank, with the bid field that would fill it (7.10 review)."""

    pdf_field: str
    label: str
    bid_field: str
    reason: str


@dataclass(frozen=True)
class FilledForm:
    """A filled copy of one form edition; pdf holds the bytes, nothing is stored yet."""

    form_id: str
    form_no: str
    edition: str
    pdf: bytes
    filled: tuple[FilledValue, ...]
    blanks: tuple[BlankField, ...]
    never_filled: tuple[str, ...]  # signature, certification, bond-execution PDF fields


@dataclass(frozen=True)
class Sf30Fields:
    """The fields an SF 30 import reads from the uploaded SF 30 (7.10 Native import).

    effective_date is None when the field is blank or not a date (Unknown).
    """

    amendment_no: str
    effective_date: date | None
    solicitation_no: str


class FormSeedError(Exception):
    """The register, the manifest or a form file is wrong; nothing was seeded."""


class FormRefused(Exception):
    """A form action is refused; the message says why. Nothing was written."""


class SeedForms(Protocol):
    """Seed the register rows from <source>/forms/ (default: the shipped library folder);
    return the number of rows added. Seeding again adds nothing."""

    def __call__(self, *, source: Path | None = None) -> int: ...


class ReadSf30(Protocol):
    def __call__(self, pdf: bytes) -> Sf30Fields: ...


class ImportSf30(Protocol):
    """A bid team member imports an SF 30 that is a current file of the bid: one 7.3
    Addendum change event plus its acknowledgment row."""

    def __call__(self, bid: Bid, file_id: str, *, by: User) -> ChangeEvent: ...


class Acknowledge(Protocol):
    """A bid team member records the acknowledgment row of an addendum change recorded
    without an SF 30 import."""

    def __call__(
        self, change: ChangeEvent, amendment_no: str, amendment_date: date | None, *, by: User
    ) -> None: ...


class Unacknowledged(Protocol):
    """The bid's addendum change events that have no acknowledgment row."""

    def __call__(self, bid: Bid) -> list[ChangeEvent]: ...


class FillForm(Protocol):
    """Fill one form for a bid (B31b and later). values maps PDF field names to text."""

    def __call__(
        self, form: FormMap, pdf: bytes, values: Mapping[str, FilledValue]
    ) -> FilledForm: ...
