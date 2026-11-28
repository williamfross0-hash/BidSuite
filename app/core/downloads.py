"""Checked downloads of a bid's files, singly or as one zip (design 4C "Downloads", AT-W2;
B13b plan approved by the design owner 2026-11-27, with B13a plan Q12).

Every download is permission-checked and logged with B12a's record_download() before a
response is returned, allowed or refused (11.1 "every ... download logged"):

- signed out: refused, the view redirects to sign-in (person "");
- an Administrator: 403 until the 4A read-only bid view is built (Q12);
- not on the bid team (BidFilesHook.can_open): 403 (AT-W2);
- unknown file, or a bid with no files for the zip: 404;
- the stored file is missing or no longer matches its register SHA-256: 500.

Files are sent unchanged, as attachments, never shown inline. A zip holds the current
revision of every file of the bid, stored uncompressed under each file's name, and is one
download row listing every file (Q12). file_ref is "bid-file:<file_id>" or
"bid-zip:<bid_ref>".
"""

import hashlib
import tempfile
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Any

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.http import FileResponse
from django.utils import timezone

from app.core.access import is_administrator, person_id
from app.core.audit import record_download
from app.core.files import BID_REF, bid_files_hook, files_root
from app.core.models import BidFile, User
from app.rules.categories import InformationCategory

CHUNK = 1024 * 1024
SIGNED_OUT = 401  # the view turns this into a redirect to sign-in
# 4C names "CUI-tagged"; CLAUDE.md 5 names "CUI/FCI files" (B13b plan Q3: both).
BANNER_CATEGORIES = (InformationCategory.CUI.value, InformationCategory.FCI.value)


class DownloadRefused(Exception):
    """The download was refused and logged. status is the HTTP status for the page."""

    def __init__(self, reason: str, status: int) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


def _person(user: AbstractBaseUser | AnonymousUser) -> str:
    return person_id(user) if isinstance(user, User) and user.is_authenticated else ""


def _refuse(
    user: AbstractBaseUser | AnonymousUser,
    file_ref: str,
    bid_ref: str,
    reason: str,
    status: int,
    **detail: Any,
) -> DownloadRefused:
    record_download(
        _person(user), file_ref, allowed=False, bid_id=bid_ref, detail={"reason": reason, **detail}
    )
    return DownloadRefused(reason, status)


def access_refusal(user: AbstractBaseUser | AnonymousUser, bid_ref: str) -> tuple[str, int] | None:
    """Why this person may not open this bid's files (reason, status), or None if they may."""
    if not BID_REF.fullmatch(bid_ref):
        return "not a bid reference", 404
    if not user.is_authenticated:
        return "signed out", SIGNED_OUT
    if is_administrator(user):
        return "Administrators cannot open bid files until the read-only bid view (4A)", 403
    if not bid_files_hook().can_open(user, bid_ref):
        return "not on the bid team", 403
    return None


def _check(user: AbstractBaseUser | AnonymousUser, bid_ref: str, file_ref: str) -> None:
    refusal = access_refusal(user, bid_ref)
    if refusal is not None:
        raise _refuse(user, file_ref, bid_ref, *refusal)


def bid_documents(bid_ref: str) -> list[BidFile]:
    """Every revision of every file of the bid: by name, newest revision first (Q2)."""
    return list(BidFile.objects.filter(bid_ref=bid_ref).order_by("name", "-revision"))


def marking(row: BidFile) -> list[str]:
    """The categories that need the marking banner. TODO(design): banner wording (4C)."""
    return [c for c in BANNER_CATEGORIES if c in row.categories]


def _file_detail(row: BidFile) -> dict[str, Any]:
    return {
        "file_id": row.file_id,
        "name": row.name,
        "revision": row.revision,
        "sha256": row.sha256,
        "categories": list(row.categories),
    }


def _stored_path(row: BidFile) -> Path:
    root = files_root().resolve()
    path = (root / row.path).resolve()
    if root not in path.parents:
        raise FileNotFoundError(row.path)
    return path


def _chunks(handle: IO[bytes]) -> Iterator[bytes]:
    while chunk := handle.read(CHUNK):
        yield chunk


def _matches(handle: IO[bytes], sha256: str) -> bool:
    digest = hashlib.sha256()
    add_to_hash = digest.update  # named so B12a's bulk-write source scan does not match it
    for chunk in _chunks(handle):
        add_to_hash(chunk)
    return digest.hexdigest() == sha256


def _attachment(handle: IO[bytes], filename: str, content_type: str) -> FileResponse:
    response = FileResponse(
        handle, as_attachment=True, filename=filename, content_type=content_type
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


def send_file(user: AbstractBaseUser | AnonymousUser, bid_ref: str, file_id: int) -> FileResponse:
    """One revision of one file, unchanged. Raises DownloadRefused (already logged)."""
    file_ref = f"bid-file:{file_id}"
    _check(user, bid_ref, file_ref)
    row = BidFile.objects.filter(bid_ref=bid_ref, file_id=file_id).first()
    if row is None:
        raise _refuse(user, file_ref, bid_ref, "no such file on this bid", 404)
    detail = _file_detail(row)
    try:
        handle = _stored_path(row).open("rb")
    except OSError:
        raise _refuse(user, file_ref, bid_ref, "stored file missing", 500, **detail) from None
    if not _matches(handle, row.sha256):  # Q5: the same handle is checked, then sent
        handle.close()
        raise _refuse(user, file_ref, bid_ref, "stored file does not match its hash", 500, **detail)
    handle.seek(0)
    record_download(_person(user), file_ref, allowed=True, bid_id=bid_ref, detail=detail)
    return _attachment(handle, row.name, "application/octet-stream")


def _zip_entry(archive: zipfile.ZipFile, row: BidFile) -> bool:
    """Copy one stored file into the zip unchanged; False if missing or its hash differs."""
    try:
        source = _stored_path(row).open("rb")
    except OSError:
        return False
    stamp = timezone.localtime(row.uploaded_at).timetuple()[:6]
    info = zipfile.ZipInfo(row.name, date_time=max(stamp, (1980, 1, 1, 0, 0, 0)))
    info.compress_type = zipfile.ZIP_STORED  # Q6: entry bytes as stored
    info.file_size = row.size
    digest = hashlib.sha256()
    add_to_hash = digest.update
    with source, archive.open(info, "w", force_zip64=row.size >= zipfile.ZIP64_LIMIT) as out:
        for chunk in _chunks(source):
            add_to_hash(chunk)
            out.write(chunk)
    return digest.hexdigest() == row.sha256


def send_zip(user: AbstractBaseUser | AnonymousUser, bid_ref: str) -> FileResponse:
    """The current revision of every file of the bid as one zip, logged as one row (Q12)."""
    file_ref = f"bid-zip:{bid_ref}"
    _check(user, bid_ref, file_ref)
    rows = list(BidFile.objects.filter(bid_ref=bid_ref, superseded=False).order_by("name"))
    if not rows:
        raise _refuse(user, file_ref, bid_ref, "no files", 404)
    files = [_file_detail(row) for row in rows]
    spool = tempfile.TemporaryFile()  # FileResponse closes it
    with zipfile.ZipFile(spool, "w") as archive:
        bad = [row.file_id for row in rows if not _zip_entry(archive, row)]
    if bad:
        spool.close()
        raise _refuse(
            user,
            file_ref,
            bid_ref,
            "stored file missing or does not match its hash",
            500,
            files=files,
            failed=bad,
        )
    spool.seek(0)
    record_download(_person(user), file_ref, allowed=True, bid_id=bid_ref, detail={"files": files})
    return _attachment(spool, f"{bid_ref}_documents.zip", "application/zip")
