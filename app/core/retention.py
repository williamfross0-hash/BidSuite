"""Retention clock, legal hold and purge (block B74a; design 11.6 Retention and purge, 7.12a,
AT-RET1).

11.6: the exact submitted package, receipt evidence, estimate, basis of estimate, decision
record, approval records, change log and superseded records are exempt from Administrator
purge until their retention clock ends. For a bid that leads to a contract the clock starts
on the final-payment date recorded at prime closeout (7.12a) and runs for the longer of the
company period (Q33, read from the Defaults page) and the contract's period (a
regulatory_check, supplied by app.estimating.primeclose through CONTRACT_PERIOD); for a bid
with no contract it starts at archive and runs for the company period. A legal hold stops
every clock of the bid until it is released with a reason. Purge of anything else needs an
Administrator action, a reason and an audit entry.

Build choices (B74a, standing approval 2026-12-14), each TODO(design):
- A clock "stops" under a hold: every held day after the clock started (overlapping holds
  counted once) moves the end date later; while a hold is open the end date is Unknown.
- Q33 is read as "<n> year(s)" or "<n> day(s)" from the start of its text; anything else is
  Unknown and every retained purge is refused. A year from 29 February ends on 28 February.
- A contract period that is not verified leaves the end date Not verified (at least the
  company end), and a Not verified end refuses the purge like an Unknown one.
- Records are retained by kind through RETAINED hooks (file IDs per bid) plus every
  superseded file; only stored files can be purged here (database rows are append-only or
  delete-refused by earlier blocks). A purged file keeps its register row; its download is
  then refused as "stored file missing" (B13b).
- Holds are set and released by a person holding the Contracts Lead designation (11.6 names
  only the Contracts Lead's own hold); the release names no other approver.
- "At archive": no bid-archive event exists yet (cost-history archive is B66's); start_clock
  takes basis Archive for the block that defines it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime, timedelta

from django.db import transaction
from django.utils import timezone

from app.core import defaults
from app.core.access import DbRoleTable, is_administrator
from app.core.audit import audit_context, record_event
from app.core.contracts import Designation
from app.core.files import files_root
from app.core.models import (
    AuditKind,
    BidFile,
    ClockBasis,
    HoldKind,
    LegalHold,
    Outcome,
    PurgeRecord,
    RetentionClock,
    RetentionRefused,
    User,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

RETENTION_KEY = "Q33"  # Appendix B "How long records are kept" (PD-06 shares it)
PERIOD = re.compile(r"^\s*(\d+)\s+(year|day)s?\b", re.IGNORECASE)
NOT_STARTED = "the retention clock has not started: no final-payment date (7.12a) or archive (11.6)"

# Hooks registered by the modules that own the records (estimating closeout, B74a):
# RETAINED: bid_ref -> file IDs of retained records; CONTRACT_PERIOD: bid_ref -> days
# (Tracked: known, Unknown with the reason, or Not applicable when no contract period applies).
RETAINED: list[Callable[[str], set[int]]] = []
CONTRACT_PERIOD: list[Callable[[str], Tracked]] = []


def _today(at: datetime | None) -> date:
    return timezone.localdate(at) if at is not None else timezone.localdate()


def _require_lead(by: User, action: str) -> None:
    if not DbRoleTable().holds(str(by.pk), Designation.CONTRACTS_LEAD.value):
        raise RetentionRefused(f"{action} by the Contracts Lead (11.6)")


def add_years(start: date, years: int) -> date:
    """start plus whole years; 29 February ends on 28 February."""
    try:
        return start.replace(year=start.year + years)
    except ValueError:
        return start.replace(year=start.year + years, day=28)


def company_period(at: datetime | None = None) -> tuple[int, str] | None:
    """(count, "year" | "day") from the Q33 text, or None when it gives no period."""
    found = PERIOD.match(defaults.value(RETENTION_KEY, at))
    return (int(found.group(1)), found.group(2).lower()) if found else None


def contract_period(bid_ref: str) -> Tracked:
    """The contract's retention period in days, from the registered hook (11.6 DR-05)."""
    for hook in CONTRACT_PERIOD:
        return hook(bid_ref)
    return Tracked.unknown("no contract retention period is recorded (11.6)")


def clock(bid_ref: str) -> RetentionClock | None:
    return RetentionClock.objects.filter(bid_ref=bid_ref).first()


def holds(bid_ref: str) -> list[LegalHold]:
    return list(LegalHold.objects.filter(bid_ref=bid_ref).order_by("set_at", "hold_id"))


def active_holds(bid_ref: str) -> list[LegalHold]:
    return [h for h in holds(bid_ref) if h.released_at is None]


def held_days(bid_ref: str, start: date) -> int:
    """Calendar days on hold after `start` from released holds, overlaps counted once."""
    spans = sorted(
        (max(_today(h.set_at), start), _today(h.released_at))
        for h in holds(bid_ref)
        if h.released_at is not None
    )
    total, reach = 0, start
    for begin, end in spans:
        begin = max(begin, reach)
        if end > begin:
            total += (end - begin).days
            reach = end
    return total


def retention_end(bid_ref: str, at: datetime | None = None) -> TrackedDate:
    """The day the bid's retention clock ends (11.6); Unknown or Not verified with why."""
    started = clock(bid_ref)
    if started is None:
        return TrackedDate.unknown(NOT_STARTED)
    open_holds = active_holds(bid_ref)
    if open_holds:
        kinds = ", ".join(sorted({h.kind for h in open_holds}))
        return TrackedDate.unknown(f"legal hold ({kinds}) stops the retention clock (11.6)")
    period = company_period(at)
    if period is None:
        return TrackedDate.unknown("the company retention period (Q33) gives no period")
    count, unit = period
    begin = started.started_on
    end = add_years(begin, count) if unit == "year" else begin + timedelta(days=count)
    marker, why = Marker.NONE, f"company period {count} {unit}(s) (Q33)"
    if started.basis == ClockBasis.FINAL_PAYMENT:
        contract = contract_period(bid_ref)
        if contract.marker is Marker.NOT_APPLICABLE:
            why += f"; contract period Not applicable ({contract.reason})"
        elif contract.value is None or contract.marker is Marker.NOT_VERIFIED:
            marker = Marker.NOT_VERIFIED
            why += f"; contract period Not verified ({contract.reason or 'not verified'})"
        else:
            end = max(end, begin + timedelta(days=int(contract.value)))
            why += f"; contract period {contract.value} days"
    extra = held_days(bid_ref, begin)
    if extra:
        why += f"; {extra} day(s) on legal hold"
    return TrackedDate(end + timedelta(days=extra), marker, source_ref="calculated", reason=why)


def purge_refusal(bid_ref: str, at: datetime | None = None) -> str:
    """Why a retained record of the bid cannot be purged now ("" = the clock has ended)."""
    end = retention_end(bid_ref, at)
    if end.marker is not Marker.NONE or end.value is None:
        return f"retention end date {end.marker.value or 'Unknown'}: {end.reason}"
    if _today(at) < end.value:
        return f"the retention clock runs until {end.value.isoformat()} ({end.reason})"
    return ""


def retained(row: BidFile) -> bool:
    """11.6: superseded records and the kinds the owning modules register are retained."""
    return row.superseded or any(row.file_id in hook(row.bid_ref) for hook in RETAINED)


def start_clock(
    bid_ref: str,
    basis: ClockBasis,
    started_on: date,
    *,
    by: User,
    evidence: BidFile | None = None,
) -> RetentionClock:
    """Start the bid's clock once (7.12a final payment needs its evidence file)."""
    if clock(bid_ref) is not None:
        raise RetentionRefused("the retention clock of this bid has already started")
    if started_on > timezone.localdate():
        raise RetentionRefused("the clock cannot start after today")
    if evidence is not None and evidence.bid_ref != bid_ref:
        raise RetentionRefused("the evidence must be a file of this bid")
    if basis == ClockBasis.FINAL_PAYMENT and evidence is None:
        raise RetentionRefused("the final-payment date needs its evidence file (7.12a)")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return RetentionClock.objects.create(
            bid_ref=bid_ref, basis=basis, started_on=started_on, evidence=evidence, started_by=by
        )


def set_hold(bid_ref: str, kind: HoldKind, reason: str, *, by: User, source: str = "") -> LegalHold:
    """Put a legal hold on the bid (11.6); every clock of the bid stops."""
    _require_lead(by, "a legal hold is set")
    if not reason.strip():
        raise RetentionRefused("a legal hold needs a reason")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        return LegalHold.objects.create(
            bid_ref=bid_ref, kind=kind, reason=reason.strip(), source=source, set_by=by
        )


def release_hold(hold: LegalHold, *, by: User, reason: str) -> LegalHold:
    """Release a legal hold with a reason; the clock runs on from the release."""
    _require_lead(by, "a legal hold is released")
    if hold.released_at is not None:
        raise RetentionRefused("this legal hold is already released")
    if not reason.strip():
        raise RetentionRefused("a legal hold is released only with a reason (11.6)")
    hold.released_by, hold.released_at = by, timezone.now()
    hold.release_reason = reason.strip()
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        hold.save()
    return hold


def purge_file(row: BidFile, *, by: User, reason: str, at: datetime | None = None) -> PurgeRecord:
    """Administrator purge of one stored file (11.6). A retained record is refused until
    its clock ends and while a legal hold is open; every attempt is an audit entry."""
    detail = {"action": "purge (11.6)", "file_id": row.file_id, "bid_id": row.bid_ref,
              "reason": reason}  # fmt: skip
    why = ""
    if not is_administrator(by):
        why = "purge is an Administrator action (11.6)"
    elif not reason.strip():
        why = "a purge needs a reason (11.6)"
    elif PurgeRecord.objects.filter(file=row).exists():
        why = "this file is already purged"
    elif retained(row):
        found = purge_refusal(row.bid_ref, at)
        why = f"retained record: {found}" if found else ""
    if why:
        record_event(
            AuditKind.ADMIN_ACTION,
            f"purge refused: {why}",
            person=by.pk,
            outcome=Outcome.REFUSED,
            detail={**detail, "refused": why},
        )
        raise RetentionRefused(why)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        record = PurgeRecord.objects.create(file=row, purged_by=by, reason=reason.strip())
        record_event(AuditKind.ADMIN_ACTION, "file purged (11.6)", person=by.pk, detail=detail)
        (files_root() / row.path).unlink(missing_ok=True)
    return record
