"""The company's accounting-system import template for the ERP export (design 4B ERP row
"generic accounting export (the company's accounting-system import template, uploaded)",
9.9; block B46c2).

upload_template(user, name, data, reason) is an Administrator action: a reason is required,
the file is scanned (clamd INSTREAM, as every upload, 4C), its header row is read, and it is
kept as a new ErpTemplate version with the bytes stored unchanged under
<files root>/erp-templates/<sha256>. Earlier versions are kept and never deleted; the newest
is the one in use (current_template). Every upload, kept or refused, is one "Administrator
action" event (11.1).

fill(template, columns, rows, marking) writes the export through the template, keeping its
layout: the template's header row (row 1, in its column order) is kept and one row per ERP
line is written under it; a template column whose header is a BidSuite ERP column name gets
that value, any other column is left blank. A CSV template stays plain CSV (the marking is
carried in the file name and download log); an .xlsx template gets the bid's banner as the
bold print header and footer of the sheet (CUI marking guide, as B38a/B45c1).

TODO(design): 4B does not say how the template's columns map to BidSuite's fields. Built:
exact header-name match, and a template must name both "Package ID" and "Item ID" so the
ERP can match every line (9.9). Recommended: a column-mapping page like the 7.10 form mapper.
TODO(design): 4B names no template file types or rows: .csv and .xlsx (first sheet) with the
header in row 1; rows under the header (sample data) are not copied into the export.
"""

import csv
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.db import transaction
from openpyxl import Workbook, load_workbook

from app.core.access import is_administrator, person_id
from app.core.audit import audit_context, record_event
from app.core.files import files_root
from app.core.models import AuditKind, Outcome, User
from app.core.scan import ScanUnavailable, scan_stream
from app.purchasing.models import ErpTemplate

FOLDER = "erp-templates"
KINDS = {".csv": "csv", ".xlsx": "xlsx"}
MATCH_COLUMNS = ("Package ID", "Item ID")  # 9.9 "carries package and line IDs"
UPLOAD_ACTION = "ERP export template uploaded"


class TemplateRefused(Exception):
    """The upload was refused (and logged). status is the HTTP status for a page."""

    def __init__(self, reason: str, status: int = 400) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class Filled:
    data: bytes
    extension: str  # ".csv" or ".xlsx"


def _event(user: AbstractBaseUser | AnonymousUser, detail: dict[str, object], ok: bool) -> None:
    who = person_id(user) if isinstance(user, User) and user.is_authenticated else ""
    message = UPLOAD_ACTION if ok else f"ERP export template refused: {detail.get('reason')}"
    record_event(AuditKind.ADMIN_ACTION, message, person=who, detail=detail,
                 outcome=Outcome.ALLOWED if ok else Outcome.REFUSED)  # fmt: skip


def _refuse(user: AbstractBaseUser | AnonymousUser, name: str, reason: str,
            status: int = 400) -> TemplateRefused:  # fmt: skip
    _event(user, {"action": UPLOAD_ACTION, "name": name, "reason": reason}, ok=False)
    return TemplateRefused(reason, status)


def read_headers(kind: str, data: bytes) -> list[str]:
    """Row 1 of the template, as text; raises ValueError when it cannot be read."""
    if kind == "csv":
        first = next(csv.reader(io.StringIO(data.decode("utf-8-sig"))), [])
        return [h.strip() for h in first]
    sheet = load_workbook(io.BytesIO(data), read_only=True).worksheets[0]
    row = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
    return ["" if v is None else str(v).strip() for v in row]


def _store(data: bytes, sha256: str) -> None:
    folder = files_root() / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / sha256
    if not path.exists():  # the same bytes are already kept: never replaced (4C)
        path.write_bytes(data)
        path.chmod(0o440)


def upload_template(
    user: AbstractBaseUser | AnonymousUser, name: str, data: bytes, reason: str
) -> ErpTemplate:
    """Keep a new version of the accounting-system import template. Raises TemplateRefused."""
    name = Path(name).name
    if not isinstance(user, User) or not is_administrator(user):
        raise _refuse(user, name, "only an Administrator uploads the ERP export template", 403)
    reason = reason.strip()
    if not reason:
        raise _refuse(user, name, "give a reason for the upload")
    kind = KINDS.get(Path(name).suffix.lower())
    if kind is None or not data:
        raise _refuse(user, name, "upload a .csv or .xlsx import template")
    try:
        clean = scan_stream([data]).clean
    except ScanUnavailable as error:
        raise _refuse(user, name, f"scanner unavailable: {error}", 503) from None
    if not clean:
        raise _refuse(user, name, "malware found")
    try:
        headers = read_headers(kind, data)
    except Exception:  # noqa: BLE001 (any parser failure means the file cannot be used)
        raise _refuse(user, name, "the template cannot be read") from None
    missing = [c for c in MATCH_COLUMNS if c not in headers]
    if missing:
        raise _refuse(user, name, f"the header row must name {', '.join(missing)}")
    sha256 = hashlib.sha256(data).hexdigest()
    with transaction.atomic(), audit_context(person=person_id(user), reason=reason):
        last = ErpTemplate.objects.order_by("-version").first()
        row = ErpTemplate(version=(last.version + 1) if last else 1, file_name=name, kind=kind,
                          sha256=sha256, size=len(data), headers=headers, reason=reason,
                          created_by=user)  # fmt: skip
        row.save()
        _store(data, sha256)
        _event(user, {"action": UPLOAD_ACTION, "name": name, "version": row.version,
                      "sha256": sha256, "reason": reason}, ok=True)  # fmt: skip
    return row


def current_template() -> ErpTemplate | None:
    return ErpTemplate.objects.order_by("-version").first()


def history() -> list[ErpTemplate]:
    """Every version, newest first (none is ever deleted)."""
    return list(ErpTemplate.objects.order_by("-version"))


def template_bytes(template: ErpTemplate) -> bytes:
    data = (files_root() / FOLDER / template.sha256).read_bytes()
    if hashlib.sha256(data).hexdigest() != template.sha256:
        raise ValueError(f"ERP template v{template.version} no longer matches its SHA-256")
    return data


def fill(template: ErpTemplate, columns: tuple[str, ...],
         rows: list[tuple[str, ...]], marking: str) -> Filled:  # fmt: skip
    """The export through the template: its header row, then one row per ERP line."""
    where = {c: i for i, c in enumerate(columns)}
    headers: list[str] = list(template.headers)
    lines = [[row[where[h]] if h in where else "" for h in headers] for row in rows]
    if template.kind == "csv":
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\r\n")
        writer.writerow(headers)
        writer.writerows(lines)
        return Filled(out.getvalue().encode("utf-8"), ".csv")
    book: Workbook = load_workbook(io.BytesIO(template_bytes(template)))
    sheet = book.worksheets[0]
    if sheet.max_row > 1:
        sheet.delete_rows(2, sheet.max_row - 1)
    for line in lines:
        sheet.append(line)
    if marking:
        for edge in (sheet.oddHeader, sheet.oddFooter):
            if edge is None:
                continue
            edge.center.text = marking
            edge.center.font = "-,Bold"  # bold, centred (CUI marking guide; B38a)
    out_bytes = io.BytesIO()
    book.save(out_bytes)
    return Filled(out_bytes.getvalue(), ".xlsx")
