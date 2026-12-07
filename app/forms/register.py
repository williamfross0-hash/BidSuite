"""Form library register seeding (design 7.10, 4C; block B31a).

seed_forms() reads library/forms/00_Form_Library_Register.xlsx (a copy of
docs/form_library, the 5_Form_Library folder of the working source documents package).
Downloaded and Original template rows: the file is checked against the register's
SHA-256, loaded into the Master Library through B14's seed_library (library/manifest.json
lists the same files and hashes), and the row is linked to its entry. Link only and
Licence required rows are records with no file. The register's edition, source URL and
status are stored; every edition stays Not verified (7.10).

TODO(design): 4.2 step 7 runs seed_library at install; the installer must also run
`manage.py seed_forms` (installer/ is outside B31's folders).
"""

import hashlib
from collections.abc import Iterator
from pathlib import Path

from django.db import transaction
from openpyxl import load_workbook

from app.core.library import LibrarySeedError, library_source, seed_library
from app.core.models import LibraryEntry
from app.forms.contracts import FILE_STATUSES, FormSeedError, FormStatus, RegisterRow
from app.forms.models import FormRecord

REGISTER_FILE = "forms/00_Form_Library_Register.xlsx"
SHEET = "Register"
PACKAGE_PREFIX = "5_Form_Library/"  # the register's paths are inside the package folder
HEADERS = (
    "ID", "Category", "Bid type(s)", "Industry", "Jurisdiction", "Issuer", "Form no.",
    "Title", "Edition (from the file)", "Source URL", "Retrieved", "Status", "Note",
    "File in package", "SHA-256", "BidSuite use",
)  # fmt: skip


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _rows(path: Path) -> Iterator[tuple[str, ...]]:
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book[SHEET]
        cells = sheet.iter_rows(values_only=True)
        header = tuple(_text(c) for c in next(cells))
        if header[: len(HEADERS)] != HEADERS:
            raise FormSeedError("register columns differ from the 7.10 register")
        for row in cells:
            values = tuple(_text(c) for c in row[: len(HEADERS)])
            if values[0]:
                yield values
    finally:
        book.close()


def read_register(source: Path | None = None) -> list[RegisterRow]:
    """Every register row; files are checked against their SHA-256."""
    root = source or library_source()
    try:
        raw = list(_rows(root / REGISTER_FILE))
    except (OSError, KeyError, StopIteration, ValueError) as error:
        raise FormSeedError(f"register unreadable: {error}") from None
    rows: list[RegisterRow] = []
    for v in raw:
        try:
            status = FormStatus(v[11])
        except ValueError:
            raise FormSeedError(f"{v[0]}: unknown status {v[11]!r}") from None
        has_file = status in FILE_STATUSES
        file = v[13].removeprefix(PACKAGE_PREFIX) if has_file else ""
        sha = v[14].lower() if has_file else ""
        if has_file != bool(v[13]) or (has_file and len(sha) != 64):
            raise FormSeedError(f"{v[0]}: a {status} row needs a file and SHA-256 only if loaded")
        if has_file:
            _check(root / "forms", file, sha, v[0])
        rows.append(
            RegisterRow(
                form_id=v[0],
                category=v[1],
                bid_types=v[2],
                industry=v[3],
                jurisdiction=v[4],
                issuer=v[5],
                form_no=v[6],
                title=v[7],
                edition=v[8],
                source_url=v[9],
                retrieved=v[10],
                status=status,
                note=v[12],
                file=file,
                sha256=sha,
                use=v[15],
            )  # fmt: skip
        )
    return rows


def _check(folder: Path, file: str, sha: str, form_id: str) -> None:
    path = folder / file
    if not path.resolve().is_relative_to(folder.resolve()) or not path.is_file():
        raise FormSeedError(f"{form_id}: file missing: {file}")
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
        raise FormSeedError(f"{form_id}: SHA-256 does not match the register")


def _entry(row: RegisterRow) -> LibraryEntry:
    """The Master Library entry seeded from the same file (manifest name = file name)."""
    name = Path(row.file).name
    entry = LibraryEntry.objects.filter(name=name, example=False).first()
    latest = None if entry is None else entry.latest()
    if entry is None or latest is None or latest.sha256 != row.sha256:
        raise FormSeedError(f"{row.form_id}: no Master Library entry with the register hash")
    return entry


def seed_forms(*, source: Path | None = None) -> int:
    """Seed the register (B31 prompt); return the rows added. Seeding again adds nothing;
    a row that differs from the one already seeded is refused."""
    rows = read_register(source)
    with transaction.atomic():
        try:
            seed_library(example_pack=False, source=source)
        except LibrarySeedError as error:
            raise FormSeedError(f"Master Library: {error}") from None
        added = 0
        for row in rows:
            entry = _entry(row) if row.status in FILE_STATUSES else None
            fields = {
                "category": row.category, "bid_types": row.bid_types, "industry": row.industry,
                "jurisdiction": row.jurisdiction, "issuer": row.issuer, "form_no": row.form_no,
                "title": row.title, "edition": row.edition, "source_url": row.source_url,
                "retrieved": row.retrieved, "status": row.status.value, "note": row.note,
                "file": row.file, "sha256": row.sha256, "use": row.use,
                "library_entry": entry,
            }  # fmt: skip
            existing = FormRecord.objects.filter(form_id=row.form_id).first()
            if existing is None:
                FormRecord(form_id=row.form_id, **fields).save()
                added += 1
            elif any(getattr(existing, k) != v for k, v in fields.items()):
                raise FormSeedError(f"{row.form_id}: already seeded with other values")
    return added
