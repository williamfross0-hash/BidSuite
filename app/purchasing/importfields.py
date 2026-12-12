"""What a Purchasing workbook re-upload reads back (design 9.2a, 9.2b "Import and export",
9.5; block B45c2).

For each imported sheet: the key column(s) that carry the permanent ID and, for every
unlocked (editable) column that B45c1's workbooksheets writes, the record attribute and how
its text is parsed. Shaded columns, the Sources and Changes sheets and the hidden sheets
are never read. Values cross as text (app/exports/contracts.py): blank or "Unknown" is
Unknown, never 0 (5.1); Not applicable and Known zero need "<marker>: <reason>".

TODO(design): 5.1 and 9.2a give no typed form for a marker in a workbook cell; the forms
read here are the ones tracked_text writes plus "Not applicable: <reason>" and
"Known zero: <reason>" (as the B20b grid takes them).
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from app.purchasing.contracts import (
    ExceptionStatus,
    ResearchAction,
    Responsibility,
    SourceRestriction,
)
from app.purchasing.workbooksheets import (
    QUOTE_TEXT,
    RECOMMENDATION,
    REQUIREMENT,
    SUBMITTAL_EDIT,
    USE,
    VENDOR_FIELDS,
)
from app.rules.tracked import Marker, Tracked, TrackedDate

USER_ENTERED = "user-entered: Purchasing workbook upload"
CLEARED = "Cleared on Purchasing workbook upload"
TEXT, BOOL, DATE, TRACKED, TDATE = "text", "bool", "date", "tracked", "tdate"


@dataclass(frozen=True)
class Field:
    attr: str
    kind: str = TEXT
    choices: tuple[str, ...] = ()
    nullable: bool = False  # blank is stored as None (text, Yes/No) rather than ""/refused
    schedule: bool = False  # the item's ItemSchedule row, not purchasing_item
    requirement: bool = False  # the item's ItemRequirement row (B46a)
    lock: bool = False  # the record's lock (Research action Keep/Exclude, Keep this quote)


@dataclass(frozen=True)
class Spec:
    key: str  # the _bidsuite sheet key
    ids: tuple[str, ...]  # header(s) of the permanent ID
    fields: dict[str, Field] = field(default_factory=dict)


def _texts(pairs: tuple[tuple[str, str], ...], **kinds: Field) -> dict[str, Field]:
    return {header: kinds.get(name, Field(name)) for name, header in pairs}


PURCHASING = Spec("purchasing", ("Item ID",), {
    "Research action": Field("research_action", choices=tuple(e.value for e in ResearchAction),
                             nullable=True, lock=True),
    "Description": Field("description"), "Trade/category": Field("trade"),
    "Specification section and paragraph": Field("spec_section"),
    "Drawing sheet/detail": Field("sheet_detail"), "Equipment tag": Field("equipment_tag"),
    "Location": Field("location"), "CLIN or bid item": Field("bid_item"),
    "Work package": Field("work_package"), "Base/option/alternate": Field("alternate"),
    "Purchasing responsibility": Field("responsibility",
                                       choices=tuple(e.value for e in Responsibility),
                                       nullable=True),
    "PO or subcontract package": Field("package_id", nullable=True),
    "Include in estimate": Field("include_in_estimate", BOOL, nullable=True),
    "Include in estimate reason": Field("include_reason"),
    "Allowance/spares": Field("allowance_qty", TRACKED),
    "Quantity available or committed": Field("committed_qty", TRACKED),
    "User override quantity": Field("override_qty", TRACKED),
    "User override reason": Field("override_reason"),
    "Need-by date": Field("need_by", TDATE, schedule=True),
    "Schedule activity": Field("schedule_activity", schedule=True),
    "Long-lead": Field("long_lead", BOOL, nullable=True, schedule=True),
    "Selected Quote ID": Field("selected_quote_id", nullable=True),
    "User notes": Field("notes"),
    **{head: Field(name, requirement=True) for name, head in REQUIREMENT},
    "Source restriction": Field("source_restriction", choices=tuple(
        e.value for e in SourceRestriction), nullable=True, requirement=True),
    "Search restricted": Field("search_restricted", BOOL, nullable=True, requirement=True),
})  # fmt: skip
VENDORS = Spec("vendors", ("Vendor ID",), {
    "Use": Field("use_flag", choices=USE, nullable=True),
    **_texts(VENDOR_FIELDS, approval_date=Field("approval_date", DATE),
             sam_checked_date=Field("sam_checked_date", DATE),
             last_verified=Field("last_verified", DATE)),
})  # fmt: skip
QUOTES = Spec("quotes", ("Quote ID",), {
    "Keep this quote": Field("keep_lock", BOOL, lock=True),
    **_texts(QUOTE_TEXT),
    **_texts(tuple(p for p in RECOMMENDATION if p[0] != "fallback_reason")),
})  # fmt: skip
SUBMITTALS = Spec("submittals", ("Submittal ID", "Revision"), {
    **_texts(SUBMITTAL_EDIT,
             government_approval=Field("government_approval", BOOL, nullable=True),
             planned_preparation=Field("planned_preparation", TDATE),
             planned_submission=Field("planned_submission", TDATE),
             review_period=Field("review_period", TRACKED),
             approval_needed=Field("approval_needed", TDATE),
             material_needed=Field("material_needed", TDATE)),
    "Comments and conditions": Field("comments"),
    "Release conditions": Field("release_conditions"),
    "Agency register required": Field("agency_register_required", BOOL, nullable=True),
    "Agency system name": Field("agency_system_name"),
})  # fmt: skip
FLOWDOWNS = Spec("flowdowns", ("Flowdown ID",), {
    "Clause title": Field("clause_title"), "Trigger": Field("trigger"),
})  # fmt: skip
EXCEPTIONS = Spec("exceptions", ("Issue ID",), {
    "Category": Field("category"), "Description": Field("description"),
    "Evidence": Field("evidence"), "Consequence": Field("consequence"),
    "Priority": Field("priority"), "Decision or action needed": Field("action_needed"),
    "Owner": Field("owner"),
    "Status": Field("status", choices=tuple(e.value for e in ExceptionStatus)),
})  # fmt: skip
SPECS = {s.key: s for s in (PURCHASING, VENDORS, QUOTES, SUBMITTALS, FLOWDOWNS, EXCEPTIONS)}
NEVER_IMPORTED = ("sources", "changes")


def _marked(text: str) -> tuple[str, str] | None:
    for prefix, marker in (("not applicable:", "na"), ("known zero:", "zero")):
        if text.lower().startswith(prefix):
            reason = text[len(prefix) :].strip()
            if not reason:
                raise ValueError("a reason is required after the colon (5.1)")
            return marker, reason
    return None


def _number(text: str) -> Decimal:
    try:
        amount = Decimal(text.replace(",", ""))
    except InvalidOperation:
        raise ValueError('a number, "Known zero: <reason>", "Not applicable: <reason>" or '
                         "blank for Unknown") from None  # fmt: skip
    exponent = amount.as_tuple().exponent
    if not amount.is_finite() or not isinstance(exponent, int) or exponent < -4:
        raise ValueError("a number with at most 4 decimal places")
    if amount == 0:
        raise ValueError('0 needs a reason: type "Known zero: <reason>" (5.1)')
    return amount


def _tracked(text: str) -> Tracked:
    if text in ("", Marker.UNKNOWN.value):
        return Tracked.unknown(CLEARED)
    marked = _marked(text)
    if marked is not None:
        kind, reason = marked
        return Tracked.not_applicable(reason) if kind == "na" else Tracked.known_zero(reason)
    marker = Marker.NONE
    suffix = f" ({Marker.NOT_VERIFIED.value})"
    if text.endswith(suffix):
        text, marker = text.removesuffix(suffix), Marker.NOT_VERIFIED
    return Tracked(_number(text), marker, USER_ENTERED, timezone.localdate())


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        raise ValueError("a date as YYYY-MM-DD") from None


def _tdate(text: str) -> TrackedDate:
    if text in ("", Marker.UNKNOWN.value):
        return TrackedDate.unknown(CLEARED)
    marked = _marked(text)
    if marked is not None:
        if marked[0] != "na":
            raise ValueError("Known zero does not apply to a date (5.1)")
        return TrackedDate(None, Marker.NOT_APPLICABLE, reason=marked[1])
    marker = Marker.NONE
    suffix = f" ({Marker.NOT_VERIFIED.value})"
    if text.endswith(suffix):
        text, marker = text.removesuffix(suffix), Marker.NOT_VERIFIED
    return TrackedDate(_date(text), marker, USER_ENTERED, timezone.localdate())


def parse(f: Field, text: str) -> object:
    """The typed value of an uploaded cell; ValueError with a plain message if it is not."""
    if f.kind == TRACKED:
        return _tracked(text)
    if f.kind == TDATE:
        return _tdate(text)
    if not text:
        if f.kind == BOOL and not f.nullable:
            raise ValueError("Yes or No")
        return None if f.nullable or f.kind == DATE else ""
    if f.kind == BOOL:
        answer = {"yes": True, "true": True, "no": False, "false": False}.get(text.lower())
        if answer is None:
            raise ValueError("Yes or No")
        return answer
    if f.kind == DATE:
        return _date(text)
    if f.choices and text not in f.choices:
        raise ValueError("one of: " + " | ".join(f.choices))
    return text
