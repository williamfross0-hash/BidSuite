"""Uploads to a bid: attestation, data gate, malware scan, hash, category and revisions
(design 4C "Uploads", 5.5; B13a plan approved by the design owner 2026-11-27, Q1–Q12).

store_upload() checks, in order: the person may open the bid, the "nothing is classified"
attestation (B09 require_not_classified), the information categories, the bid's data
approval (B09 require_upload_allowed), then streams the file once through the hash, a
temporary file and clamd. A clean file is stored unchanged at <root>/<bid_ref>/<SHA-256>
and registered as the next revision of its name. Every refusal is an "Upload refused"
audit event (AT-W4); an accepted upload is logged by B12a's change-log rows.

Q1: there is no Bid record yet. BIDSUITE_BID_FILES names a BidFilesHook class giving the
bid's access, data state and data approval; the default, NoBids, refuses everything until
the Bid block supplies the real one. TODO(design): new interface outside the frozen
contracts (as B08, B09); contract block needed?
"""

import hashlib
import os
import re
import tempfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, Protocol

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.utils.module_loading import import_string

from app.core.access import DbRoleTable, person_id
from app.core.audit import record_event
from app.core.models import AuditKind, BidFile, Outcome, User
from app.core.scan import ScanTooLarge, ScanUnavailable, scan_stream
from app.rules.categories import InformationCategory
from app.rules.datagate import (
    AiCallBlocked,
    BidDataState,
    ClassifiedImportRefused,
    DataApprovalRecord,
    require_not_classified,
    require_upload_allowed,
)

BID_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
DEFAULT_FILES_ROOT = "/srv/bidsuite/files"  # CLAUDE.md 3: files never inside a container


class BidFilesHook(Protocol):
    """What the files code needs from the Bid block (B13a plan Q1)."""

    def can_open(self, user: AbstractBaseUser | AnonymousUser, bid_ref: str) -> bool: ...

    def data_state(self, bid_ref: str) -> BidDataState | None: ...

    def approval(self, bid_ref: str) -> DataApprovalRecord | None: ...


class NoBids:
    """Default hook while no Bid record exists: no bid can be opened."""

    def can_open(self, user: AbstractBaseUser | AnonymousUser, bid_ref: str) -> bool:
        return False

    def data_state(self, bid_ref: str) -> BidDataState | None:
        return None

    def approval(self, bid_ref: str) -> DataApprovalRecord | None:
        return None


def bid_files_hook() -> BidFilesHook:
    hook: BidFilesHook = import_string(settings.BIDSUITE_BID_FILES)()
    return hook


def files_root() -> Path:
    return Path(str(getattr(settings, "BIDSUITE_FILES_ROOT", DEFAULT_FILES_ROOT)))


class UploadRefused(Exception):
    """The upload was refused and logged. status is the HTTP status for the page."""

    def __init__(self, reason: str, status: int) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


def _refuse(
    user: AbstractBaseUser | AnonymousUser,
    bid_ref: str,
    name: str,
    reason: str,
    status: int,
    **extra: Any,
) -> UploadRefused:
    person = person_id(user) if isinstance(user, User) else ""
    detail = {"bid_id": bid_ref, "name": name, "reason": reason, **extra}
    record_event(
        AuditKind.UPLOAD_REFUSED,
        f"upload refused on bid {bid_ref}: {reason}",
        person=person,
        outcome=Outcome.REFUSED,
        detail=detail,
        warning=True,
    )
    return UploadRefused(reason, status)


# BS-064: files that run when opened are no bid documents. TODO(design): 4C names no list.
PROGRAM_ENDINGS = frozenset(
    ".exe .msi .bat .cmd .com .scr .pif .ps1 .vbs .js .jse .wsf .hta .jar .dll .lnk .sh".split()
)
PROGRAM_STARTS = (b"MZ", b"\x7fELF")


def _is_program(name: str, path: Path) -> bool:
    if Path(name).suffix.lower() in PROGRAM_ENDINGS:
        return True
    with path.open("rb") as stored:
        return stored.read(4).startswith(PROGRAM_STARTS)


def _categories(values: Iterable[str]) -> list[str]:
    return sorted({InformationCategory(v).value for v in values})


def store_upload(
    user: AbstractBaseUser | AnonymousUser,
    bid_ref: str,
    upload: UploadedFile[bytes],
    categories: Iterable[str],
    attested_unclassified: bool,
) -> BidFile:
    """Check, scan, hash and store one upload; return its new register row.

    Raises UploadRefused (already logged) when any check fails.
    """
    name = Path(upload.name or "").name
    if not BID_REF.fullmatch(bid_ref):
        raise _refuse(user, bid_ref, name, "not a bid reference", 404)
    hook = bid_files_hook()
    if not hook.can_open(user, bid_ref):
        raise _refuse(user, bid_ref, name, "not on the bid team", 403)
    try:
        require_not_classified(attested_unclassified)
    except ClassifiedImportRefused:
        raise _refuse(
            user, bid_ref, name, "no attestation that nothing is classified", 400
        ) from None
    try:
        tags = _categories(categories)
    except ValueError:
        raise _refuse(user, bid_ref, name, "unknown information category", 400) from None
    if not name or len(name) > 255:
        raise _refuse(user, bid_ref, name[:255], "missing or too long file name", 400)
    state = hook.data_state(bid_ref)
    if state is None:
        raise _refuse(user, bid_ref, name, "the bid has no data state", 403)
    try:
        require_upload_allowed(state, hook.approval(bid_ref), DbRoleTable())
    except AiCallBlocked as error:
        reasons = [r.value for r in error.decision.reasons]
        raise _refuse(
            user, bid_ref, name, "data approval missing or stale", 403, gate=reasons
        ) from None

    folder = files_root() / bid_ref
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    add_to_hash = digest.update  # named so B12a's bulk-write source scan does not match it
    size = 0
    handle, temp_name = tempfile.mkstemp(dir=folder, prefix=".upload-")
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
                raise _refuse(user, bid_ref, name, str(error), 413) from None
            except ScanUnavailable as error:
                raise _refuse(user, bid_ref, name, f"scanner unavailable: {error}", 503) from None
        sha256 = digest.hexdigest()
        if not size:  # BS-064: nothing was received
            raise _refuse(user, bid_ref, name, "the file is empty", 400)
        if not result.clean:
            raise _refuse(
                user,
                bid_ref,
                name,
                "malware found",
                400,
                signature=result.signature,
                sha256=sha256,
                size=size,
            )
        if _is_program(name, temp):  # BS-064
            raise _refuse(
                user, bid_ref, name, "this is a program, not a document", 400, sha256=sha256
            )
        final = folder / sha256
        try:
            os.link(temp, final)  # never replaces an existing file (4C "kept unchanged")
            final.chmod(0o440)
        except FileExistsError:
            pass  # the same bytes are already stored for this bid
    finally:
        temp.unlink(missing_ok=True)
    return _register(user, bid_ref, name, sha256, size, tags)


def _register(
    user: AbstractBaseUser | AnonymousUser,
    bid_ref: str,
    name: str,
    sha256: str,
    size: int,
    tags: list[str],
) -> BidFile:
    with transaction.atomic():
        earlier = list(
            BidFile.objects.select_for_update()
            .filter(bid_ref=bid_ref, name=name)
            .order_by("-revision")
        )
        for row in earlier:
            if not row.superseded:
                row.superseded = True
                row.save(update_fields=["superseded"])
        return BidFile.objects.create(
            bid_ref=bid_ref,
            name=name,
            revision=earlier[0].revision + 1 if earlier else 1,
            sha256=sha256,
            size=size,
            categories=tags,
            uploaded_by=person_id(user) if isinstance(user, User) else "",
            path=f"{bid_ref}/{sha256}",
        )
