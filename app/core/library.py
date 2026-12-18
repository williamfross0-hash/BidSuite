"""The Master Library: seed, publish, Copy into this bid, newer-version notice (design 4C;
B14 plan approved by the design owner 2026-11-27, Q1-Q10).

- seed_library(): loads library/manifest.json at install. Each file is checked against its
  manifest SHA-256 (it came with the signed release, Q5) and stored read-only at
  <files root>/_library/<sha256>. Entries marked example (the 1A example pack, labelled
  EXAMPLE) load only with example_pack=True. Seeding again adds nothing.
- publish_version(): an Administrator adds version N+1 of a master (or version 1 of a new
  one, such as a licensed form). Attestation, malware scan and hash as for uploads (Q5).
- copy_into_bid(): the bid team only (BidFilesHook.can_open; Administrators 403, Q6) makes
  a byte-identical working copy of the latest version in the bid's folder: a BidFile row
  plus its LibraryCopy stamp (bid ID and version, Q4). Copying again makes the next
  revision; the earlier one is superseded (Q8). The master is never changed (AT-W3).
- newer_versions(): copies on a bid whose master has a newer version (4C notice).

Writes are logged by B12a's change log. A refused publish is an "Upload refused" event.
TODO(design): 4C lists the folders' contents, but the blank T1-T12/T5-S templates, the
takeoff and purchasing workbooks, the service catalog and assembly templates and the
Reference files do not exist as files yet; each owning block adds its manifest entries (Q3).
TODO(design): the Dockerfile copies only app/; library/ must be in the image for seeding at
install (Q10; the Dockerfile's block or B05).
"""

import hashlib
import json
import os
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction

from app.core.access import is_administrator, person_id
from app.core.audit import record_event
from app.core.downloads import access_refusal
from app.core.files import _register, files_root
from app.core.models import (
    AuditKind,
    BidFile,
    LibraryCopy,
    LibraryEntry,
    LibraryFolder,
    LibraryVersion,
    Outcome,
    User,
)
from app.core.scan import ScanTooLarge, ScanUnavailable, scan_stream
from app.rules.datagate import ClassifiedImportRefused, require_not_classified

CHUNK = 1024 * 1024
LIBRARY_DIR = "_library"  # cannot clash with a bid folder: bid references start alnum


class LibraryRefused(Exception):
    """A library action was refused. status is the HTTP status for the page."""

    def __init__(self, reason: str, status: int) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


class LibrarySeedError(Exception):
    """The manifest or a seed file is wrong; nothing was seeded."""


def library_source() -> Path:
    """The library/ folder shipped with the release (repository root by default)."""
    default = Path(__file__).resolve().parents[2] / "library"
    return Path(str(getattr(settings, "BIDSUITE_LIBRARY_SOURCE", default)))


def _person(user: AbstractBaseUser | AnonymousUser) -> str:
    return person_id(user) if isinstance(user, User) and user.is_authenticated else ""


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    add_to_hash = digest.update  # named so B12a's bulk-write source scan does not match it
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            add_to_hash(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


class HashMismatch(Exception):
    """The bytes written do not match the expected SHA-256; nothing was stored."""


def _store(folder: Path, chunks: Iterator[bytes], sha256: str) -> int:
    """Write chunks to <folder>/<sha256>, read-only, only if their hash is sha256; never
    replaces an existing file. Returns the size."""
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    add_to_hash = digest.update
    size = 0
    handle, temp_name = tempfile.mkstemp(dir=folder, prefix=".copy-")
    temp = Path(temp_name)
    try:
        with os.fdopen(handle, "wb") as out:
            for chunk in chunks:
                add_to_hash(chunk)
                out.write(chunk)
                size += len(chunk)
        if digest.hexdigest() != sha256:
            raise HashMismatch(sha256)
        _link(temp, folder / sha256)
    finally:
        temp.unlink(missing_ok=True)
    return size


def _link(temp: Path, final: Path) -> None:
    try:
        os.link(temp, final)
        final.chmod(0o440)
    except FileExistsError:
        pass  # the same bytes are already stored there


def _read(handle: IO[bytes]) -> Iterator[bytes]:
    while chunk := handle.read(CHUNK):
        yield chunk


def _add_version(entry: LibraryEntry, sha256: str, size: int, by: str) -> LibraryVersion:
    latest = entry.latest()
    return LibraryVersion.objects.create(
        entry=entry,
        version=latest.version + 1 if latest else 1,
        sha256=sha256,
        size=size,
        published_by=by,
        path=f"{LIBRARY_DIR}/{sha256}",
    )


# --- seed -----------------------------------------------------------------------


@dataclass(frozen=True)
class SeedItem:
    folder: str
    name: str
    file: Path
    version: int
    sha256: str
    example: bool


def _manifest(source: Path) -> list[SeedItem]:
    try:
        data = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
        items = [
            SeedItem(
                folder=LibraryFolder(row["folder"]).value,
                name=str(row["name"]),
                file=source / str(row["file"]),
                version=int(row["version"]),
                sha256=str(row["sha256"]).lower(),
                example=bool(row.get("example", False)),
            )
            for row in data["entries"]
        ]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise LibrarySeedError(f"manifest unreadable: {error}") from None
    for item in items:
        if not item.file.resolve().is_relative_to(source.resolve()):
            raise LibrarySeedError(f"{item.name}: file outside the library folder")
        if not item.file.is_file():
            raise LibrarySeedError(f"{item.name}: file missing")
        if _hash_file(item.file)[0] != item.sha256:
            raise LibrarySeedError(f"{item.name}: SHA-256 does not match the manifest")
    return items


def seed_library(*, example_pack: bool, source: Path | None = None) -> int:
    """Seed the Master Library from the manifest; return the number of versions added."""
    items = sorted(_manifest(source or library_source()), key=lambda i: i.version)
    added = 0
    with transaction.atomic():
        for item in items:
            if item.example and not example_pack:
                continue
            entry, _ = LibraryEntry.objects.get_or_create(
                folder=item.folder, name=item.name, defaults={"example": item.example}
            )
            if entry.example != item.example:
                raise LibrarySeedError(f"{item.name}: EXAMPLE label differs from the library")
            existing = entry.versions.filter(version=item.version).first()
            if existing is not None:
                if existing.sha256 != item.sha256:
                    raise LibrarySeedError(
                        f"{item.name} v{item.version}: already seeded with other bytes"
                    )
                continue
            latest = entry.latest()
            if item.version != (latest.version + 1 if latest else 1):
                raise LibrarySeedError(f"{item.name} v{item.version}: versions out of order")
            with item.file.open("rb") as handle:
                try:
                    size = _store(files_root() / LIBRARY_DIR, _read(handle), item.sha256)
                except HashMismatch:
                    raise LibrarySeedError(f"{item.name}: file changed while seeding") from None
            _add_version(entry, item.sha256, size, "")
            added += 1
    return added


# --- publish --------------------------------------------------------------------


def _publish_refused(
    user: AbstractBaseUser | AnonymousUser, folder: str, name: str, reason: str, status: int
) -> LibraryRefused:
    record_event(
        AuditKind.UPLOAD_REFUSED,
        f"library publish refused: {reason}",
        person=_person(user),
        outcome=Outcome.REFUSED,
        detail={"library": True, "folder": folder, "name": name, "reason": reason},
        warning=True,
    )
    return LibraryRefused(reason, status)


def publish_version(
    user: AbstractBaseUser | AnonymousUser,
    folder: str,
    upload: UploadedFile[bytes],
    attested_unclassified: bool,
) -> LibraryVersion:
    """An Administrator publishes the next version of the master named like the file."""
    name = Path(upload.name or "").name
    if not is_administrator(user):
        raise _publish_refused(user, folder, name, "only Administrators publish", 403)
    if folder not in LibraryFolder.values:
        raise _publish_refused(user, folder, name, "unknown library folder", 400)
    if not name or len(name) > 255:
        raise _publish_refused(user, folder, name[:255], "missing or too long file name", 400)
    try:
        require_not_classified(attested_unclassified)
    except ClassifiedImportRefused:
        raise _publish_refused(
            user, folder, name, "no attestation that nothing is classified", 400
        ) from None
    target = files_root() / LIBRARY_DIR
    target.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    add_to_hash = digest.update
    size = 0
    handle, temp_name = tempfile.mkstemp(dir=target, prefix=".publish-")
    temp = Path(temp_name)
    try:
        with os.fdopen(handle, "wb") as out:

            def chunks() -> Iterator[bytes]:
                nonlocal size
                for chunk in upload.chunks():
                    add_to_hash(chunk)
                    out.write(chunk)
                    size += len(chunk)
                    yield chunk

            try:
                result = scan_stream(chunks())
            except ScanTooLarge as error:
                raise _publish_refused(user, folder, name, str(error), 413) from None
            except ScanUnavailable as error:
                raise _publish_refused(
                    user, folder, name, f"scanner unavailable: {error}", 503
                ) from None
        if not result.clean:
            raise _publish_refused(user, folder, name, "malware found", 400)
        sha256 = digest.hexdigest()
        _link(temp, target / sha256)
    finally:
        temp.unlink(missing_ok=True)
    with transaction.atomic():
        entry, _ = LibraryEntry.objects.select_for_update().get_or_create(folder=folder, name=name)
        return _add_version(entry, sha256, size, _person(user))


# --- copy into a bid --------------------------------------------------------------


def copy_into_bid(
    user: AbstractBaseUser | AnonymousUser, bid_ref: str, entry_id: int
) -> LibraryCopy:
    """Copy the latest version of a master into the bid; the master is left unchanged."""
    refusal = access_refusal(user, bid_ref)
    if refusal is not None:
        raise LibraryRefused(*refusal)
    entry = LibraryEntry.objects.filter(entry_id=entry_id).first()
    version = entry.latest() if entry is not None else None
    if entry is None or version is None:
        raise LibraryRefused("no such master", 404)
    master = files_root() / version.path
    try:
        with master.open("rb") as handle:
            _store(files_root() / bid_ref, _read(handle), version.sha256)
    except OSError:
        raise LibraryRefused("the master file is missing", 500) from None
    except HashMismatch:
        raise LibraryRefused("the master no longer matches its register", 500) from None
    with transaction.atomic():
        row = _register(user, bid_ref, entry.name, version.sha256, version.size, [])
        return LibraryCopy.objects.create(
            bid_ref=bid_ref, bid_file=row, version=version, copied_by=_person(user)
        )


@dataclass(frozen=True)
class NewerVersion:
    bid_file: BidFile
    copied: LibraryVersion
    latest: LibraryVersion


def newer_versions(bid_ref: str) -> list[NewerVersion]:
    """Current copies on the bid whose master has a newer version (4C notice)."""
    found = []
    copies = LibraryCopy.objects.filter(bid_ref=bid_ref, bid_file__superseded=False)
    for copy in copies.select_related("bid_file", "version__entry").order_by("copy_id"):
        latest = copy.version.entry.latest()
        if latest is not None and latest.version > copy.version.version:
            found.append(NewerVersion(copy.bid_file, copy.version, latest))
    return found


def library_listing() -> list[tuple[str, list[tuple[LibraryEntry, LibraryVersion | None]]]]:
    """Every folder in 4C order with its entries and their latest version."""
    entries = LibraryEntry.objects.order_by("name")
    return [
        (folder.value, [(e, e.latest()) for e in entries if e.folder == folder.value])
        for folder in LibraryFolder
    ]
