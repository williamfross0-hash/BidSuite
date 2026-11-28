"""Company settings: the cost-code system (4B, 4D.3, 6.2, 8.1, 11.5 item 12; B15e).

B15e plan approved by the design owner 2026-11-28 ("approve", Q1-Q8 as recommended).

- Choices (4D.3): CSI MasterFormat or a company list. No MasterFormat numbers or titles
  ship (11.5 item 12). MasterFormat may be chosen with no list; loading a MasterFormat list
  needs the Administrator's tick that the company holds the licence. A company list needs a
  list (Q1).
- Upload (Q2, a build choice): UTF-8 CSV, header row "code,title", both filled. Codes are
  trimmed, inner spaces collapsed and upper-cased; 1-20 of A-Z 0-9 space . -; a duplicate
  after that refuses the whole file with its line numbers (4D.3 "Unique codes"). 2 MB at most.
- The file is scanned (fail closed), SHA-256 hashed and kept read-only at
  <files root>/_costcodes/<sha256>, with the 4C "not classified" attestation (Q3).
- Until a choice is saved, cost_code_system() reads "CSI divisions, marked assumed" with no
  codes (4D.3 default, Q6). Each save is a new version with a reason; the older is marked
  superseded; every save gets B12a change-log rows and an "Administrator action" event.
- Administrators only; a saved change applies at once (Q7). Takeoff intake (8.1) calls
  require_cost_code_system() and require_cost_code() (Q8); it stores each bid's own choice.

TODO(design): 6.2 "The package prefix comes from the cost-code system chosen at takeoff
intake": how a prefix (B15b: 1-8 of A-Z 0-9) is derived from a company code is the takeoff
block's (Q4). TODO(design): the CSV format, code characters and 2 MB limit are build
choices (4D.3 "list / file" gives no format; Q2).
"""

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context, record_event
from app.core.companysettings import AnyUser, SettingRefused, _admin, _now
from app.core.files import files_root
from app.core.library import _store
from app.core.models import (
    AuditKind,
    CostCode,
    CostCodeList,
    CostCodeSystem,
    CostCodeSystemVersion,
)
from app.core.scan import ScanUnavailable, scan_stream
from app.rules.datagate import ClassifiedImportRefused, require_not_classified

COSTCODE_DIR = "_costcodes"  # cannot clash with a bid folder (bid references start alnum)
MAX_BYTES = 2 * 1024 * 1024  # plan Q2 (build choice)
CODE_RE = re.compile(r"[A-Z0-9 .-]{1,20}\Z")  # plan Q2 (build choice)
DEFAULT_LABEL = "CSI divisions"  # 4D.3 "Default if skipped"
NO_LIST_NOTE = "List not loaded – licence required (11.5 item 12)"


@dataclass(frozen=True)
class SystemState:
    """The cost-code system in effect. assumed=True: nothing saved yet (4D.3 default)."""

    label: str
    assumed: bool
    system: CostCodeSystem | None
    code_list: CostCodeList | None
    version: CostCodeSystemVersion | None

    def describe(self) -> str:
        if self.assumed:
            return f"{DEFAULT_LABEL}, marked assumed – no code list loaded"
        if self.code_list is None:
            return f"{self.label} – {NO_LIST_NOTE}"
        return f"{self.label} – list {self.code_list.name} ({self.code_list.code_count} codes)"


def normalise(code: str) -> str:
    return " ".join(code.split()).upper()


def parse_list(data: bytes) -> list[tuple[int, str, str]]:
    """(line, code, title) rows of a cost-code CSV; refuses the whole file on any error."""
    if len(data) > MAX_BYTES:
        raise SettingRefused(f"the file is larger than {MAX_BYTES // (1024 * 1024)} MB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SettingRefused("the file is not UTF-8 text") from None
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader, None)
    if header is None or [h.strip().lower() for h in header] != ["code", "title"]:
        raise SettingRefused('the first row must be the header "code,title"')
    rows: list[tuple[int, str, str]] = []
    errors: list[str] = []
    seen: dict[str, int] = {}
    for row in reader:
        line = reader.line_num
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != 2:
            errors.append(f"line {line}: needs exactly two columns")
            continue
        code, title = normalise(row[0]), row[1].strip()
        if not CODE_RE.match(code):
            errors.append(f"line {line}: code must be 1-20 of A-Z, 0-9, space, period, hyphen")
        elif not title:
            errors.append(f"line {line}: title is empty")
        elif code in seen:
            errors.append(f"line {line}: code {code} repeats line {seen[code]}")
        else:
            seen[code] = line
            rows.append((line, code, title[:255]))
    if errors:
        raise SettingRefused("not loaded: " + "; ".join(errors[:20]))
    if not rows:
        raise SettingRefused("the file has no codes")
    return rows


def cost_code_system(at: datetime | None = None) -> SystemState:
    """The system in effect at a moment; 'CSI divisions, marked assumed' until one is saved."""
    row = (
        CostCodeSystemVersion.objects.filter(effective_from__lte=_now(at))
        .select_related("code_list")
        .order_by("-version")
        .first()
    )
    if row is None:
        return SystemState(DEFAULT_LABEL, True, None, None, None)
    system = CostCodeSystem(row.system)
    return SystemState(system.label, False, system, row.code_list, row)


def require_cost_code_system(at: datetime | None = None) -> SystemState:
    """For takeoff intake (4D.3 "Required before takeoff intake"): refuses while assumed."""
    state = cost_code_system(at)
    if state.assumed:
        raise SettingRefused("no cost-code system is saved in company settings (4D.3)", 409)
    return state


def cost_codes(at: datetime | None = None) -> list[CostCode]:
    """The codes of the list in effect (empty when no list is loaded)."""
    state = cost_code_system(at)
    if state.code_list is None:
        return []
    return list(state.code_list.codes.order_by("line"))


def require_cost_code(code: str, at: datetime | None = None) -> CostCode:
    """The code from the list in effect; refuses a code the list does not hold."""
    state = cost_code_system(at)
    if state.code_list is None:
        raise SettingRefused("no cost-code list is loaded", 409)
    found = state.code_list.codes.filter(code=normalise(code)).first()
    if found is None:
        raise SettingRefused(f"cost code {normalise(code)} is not in the company list")
    return found


def history() -> list[CostCodeSystemVersion]:
    return list(CostCodeSystemVersion.objects.select_related("code_list").order_by("-version"))


def _save_version(
    me: str, system: CostCodeSystem, code_list: CostCodeList | None, reason: str
) -> CostCodeSystemVersion:
    now = timezone.now()
    old = CostCodeSystemVersion.objects.select_for_update().order_by("-version").first()
    if old is not None:
        old.superseded_at = now
        old.save()
    new = CostCodeSystemVersion.objects.create(
        version=1 if old is None else old.version + 1,
        system=system,
        code_list=code_list,
        effective_from=now,
        changed_by=me,
        reason=reason,
    )
    record_event(
        AuditKind.ADMIN_ACTION,
        f"cost-code system set to {system} (v{new.version}) by person {me}",
        person=me,
        detail={
            "action": "cost-code system changed",
            "system": system,
            "list_id": None if code_list is None else code_list.list_id,
        },
    )
    return new


def _reason(reason: str) -> str:
    reason = reason.strip()
    if not reason:
        raise SettingRefused("a change needs a reason")
    return reason


def choose_masterformat(user: AnyUser, reason: str) -> CostCodeSystemVersion:
    """Choose CSI MasterFormat with no list loaded (no MasterFormat content ships, Q1)."""
    me, reason = _admin(user), _reason(reason)
    with transaction.atomic(), audit_context(person=me, reason=reason):
        return _save_version(me, CostCodeSystem.MASTERFORMAT, None, reason)


def upload_list(
    user: AnyUser,
    system: CostCodeSystem,
    name: str,
    data: bytes,
    reason: str,
    *,
    attested_unclassified: bool,
    licence_attested: bool = False,
) -> CostCodeSystemVersion:
    """Load an uploaded list and make it the system in effect (4D.3; plan Q1-Q3)."""
    me, reason = _admin(user), _reason(reason)
    try:
        require_not_classified(attested_unclassified)
    except ClassifiedImportRefused:
        raise SettingRefused("tick that the file is not classified (4C)") from None
    if system == CostCodeSystem.MASTERFORMAT and not licence_attested:
        raise SettingRefused("tick that the company holds a CSI MasterFormat licence (11.5)")
    name = name.strip()[:255] or "cost-codes.csv"
    rows = parse_list(data)
    try:
        result = scan_stream([data])
    except ScanUnavailable:
        raise SettingRefused("the malware scanner is unavailable; try again later", 503) from None
    if not result.clean:
        raise SettingRefused(f"the file failed the malware scan ({result.signature})")
    sha256 = hashlib.sha256(data).hexdigest()
    with transaction.atomic(), audit_context(person=me, reason=reason):
        _store(files_root() / COSTCODE_DIR, iter([data]), sha256)
        code_list = CostCodeList.objects.create(
            system=system,
            name=name,
            sha256=sha256,
            size=len(data),
            code_count=len(rows),
            licence_attested=licence_attested and system == CostCodeSystem.MASTERFORMAT,
            uploaded_by=me,
        )
        for line, code, title in rows:
            CostCode.objects.create(code_list=code_list, line=line, code=code, title=title)
        return _save_version(me, system, code_list, reason)
