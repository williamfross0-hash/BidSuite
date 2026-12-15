"""Retention clock, legal hold and purge refusal (block B74a; design 11.6 "Retention and
purge", AT-RET1; 7.12a starts the clock).

- start_clock(): the clock of one bid starts on the final-payment date (7.12a) or, for a bid
  with no contract, at archive. The period is the longer of the regulatory period recorded
  as a regulatory_check and the company period (Q33, read from the Defaults page).
- place_hold() / release_hold(): a legal hold (Contracts Lead) stops every clock of the bid
  until released with a reason; the days held are added to the end date.
- end_date(): the end date, or None with the reason (no clock, held, a period Unknown).
- authorize_purge(): Administrator, with a reason, only after the end date; a refusal is
  written to the audit log (11.6 "Purge of anything else needs an Administrator action, a
  reason and an audit entry").
- purge_file() (B74c, carried over from PR #153): the purge action for one stored file. It
  passes authorize_purge() first, then removes the stored bytes and writes a purge_record;
  the register row stays, so its download is refused as "stored file missing" (B13b).

TODO(design): 11.6 names no purge action in the program: only stored files are purged
(database rows are protected by their own triggers). The register has no kind telling which
files are among 11.6's retained records, so every file of a bid is held to the clock.
TODO(design): 11.6 "the longer of that period and the company period": an Unknown regulatory
period (no regulatory_check recorded) or an unreadable Q33 text gives no end date (purge
refused); the company period is read as "<n> year(s)" (Q33 is text on the Defaults page).
TODO(design): 11.6 gives no rule for a hold set before the clock starts: its days before the
start are not counted.
"""

import re
from calendar import isleap
from dataclasses import dataclass
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from app.core import defaults
from app.core.access import DbRoleTable
from app.core.audit import audit_context, record_event
from app.core.contracts import Designation, Role
from app.core.files import files_root
from app.core.models import AuditKind, BidFile, LegalHold, Outcome, PurgeRecord, RetentionClock

SOURCE = "Retention"
COMPANY_KEY = "Q33"


class RetentionRefused(ValueError):
    """A clock, hold or purge was refused; the message says why."""


@dataclass(frozen=True)
class RetentionEnd:
    ends_on: date | None
    why: str = ""  # the reason there is no end date


def add_years(day: date, years: int) -> date:
    """The same calendar day `years` later (29 February becomes 28 February)."""
    target = day.year + years
    if day.month == 2 and day.day == 29 and not isleap(target):
        return date(target, 2, 28)
    return day.replace(year=target)


def company_years() -> int | None:
    """The company retention period (Q33) in years, None when the text is not "<n> year(s)"."""
    found = re.match(r"\s*(\d+)\s*years?\b", defaults.value(COMPANY_KEY))
    return int(found.group(1)) if found else None


def _check_person(person: str, what: str) -> None:
    if not DbRoleTable().holds(person, Designation.CONTRACTS_LEAD.value):
        raise RetentionRefused(f"{what} needs the Contracts Lead designation")


def start_clock(
    bid_ref: str,
    kind: str,
    starts_on: date,
    *,
    by: str,
    regulatory_years: int | None = None,
    regulatory_check: str = "",
) -> RetentionClock:
    """Start the bid's clock once (Contracts Lead). A restart is refused: nothing earlier
    is ever changed (superseded records are kept)."""
    _check_person(by, "starting the retention clock")
    if RetentionClock.objects.filter(bid_ref=bid_ref).exists():
        raise RetentionRefused("the retention clock of this bid has already started")
    if kind == "Archive" and regulatory_years is not None:
        raise RetentionRefused("a bid with no contract has no regulatory period")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return RetentionClock.objects.create(
            bid_ref=bid_ref,
            kind=kind,
            starts_on=starts_on,
            regulatory_years=regulatory_years,
            regulatory_check=regulatory_check,
            set_by=by,
        )


def place_hold(bid_ref: str, reason: str, *, by: str, source: str = "") -> LegalHold:
    """Put the bid on legal hold (Contracts Lead). One open hold per source."""
    _check_person(by, "a legal hold")
    if not reason.strip():
        raise RetentionRefused("a legal hold needs a reason")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason):
        open_same = LegalHold.objects.filter(bid_ref=bid_ref, source=source, released_at=None)
        if source and open_same.exists():
            return open_same.get()
        return LegalHold.objects.create(
            bid_ref=bid_ref, reason=reason.strip(), source=source, set_by=by
        )


def release_hold(hold_id: int, reason: str, *, by: str) -> LegalHold:
    """Release a hold with a reason (Contracts Lead); the clock runs again from now."""
    _check_person(by, "releasing a legal hold")
    if not reason.strip():
        raise RetentionRefused("releasing a legal hold needs a reason")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason):
        hold = LegalHold.objects.select_for_update().get(pk=hold_id)
        if hold.released_at is not None:
            raise RetentionRefused("this legal hold is already released")
        hold.released_by, hold.released_at = by, timezone.now()
        hold.release_reason = reason.strip()
        hold.save()
        return hold


def active_holds(bid_ref: str) -> list[LegalHold]:
    return list(LegalHold.objects.filter(bid_ref=bid_ref, released_at=None).order_by("hold_id"))


def held_days(bid_ref: str, starts_on: date, today: date) -> int:
    """Calendar days of every hold inside the running clock (a hold's first day counts)."""
    total = 0
    for hold in LegalHold.objects.filter(bid_ref=bid_ref):
        begin = max(timezone.localtime(hold.set_at).date(), starts_on)
        end = today if hold.released_at is None else timezone.localtime(hold.released_at).date()
        total += max((min(end, today) - begin).days, 0)
    return total


def end_date(bid_ref: str, today: date | None = None) -> RetentionEnd:
    """The date the clock ends: start + the longer period + days held; None while held."""
    today = today or timezone.localdate()
    clock = RetentionClock.objects.filter(bid_ref=bid_ref).first()
    if clock is None:
        return RetentionEnd(None, "the clock has not started (no final payment or archive)")
    if active_holds(bid_ref):
        return RetentionEnd(None, "the bid is on legal hold; the clock is stopped")
    company = company_years()
    if company is None:
        return RetentionEnd(None, "the company retention period (Q33) is not set")
    if clock.kind == "FinalPayment" and clock.regulatory_years is None:
        return RetentionEnd(None, "the regulatory period is Unknown (no regulatory_check)")
    years = max(company, clock.regulatory_years or 0)
    base = add_years(clock.starts_on, years)
    return RetentionEnd(base + timedelta(days=held_days(bid_ref, clock.starts_on, today)))


def authorize_purge(
    bid_ref: str, record: str, *, by: str, reason: str, today: date | None = None
) -> RetentionEnd:
    """Allow or refuse the purge of one retained record; both are audit events."""
    today = today or timezone.localdate()
    ends = end_date(bid_ref, today)
    detail = {"bid_ref": bid_ref, "record": record, "reason": reason.strip()}
    problem = ""
    if DbRoleTable().role_of(by) != Role.ADMINISTRATOR:
        problem = "only an Administrator may purge"
    elif not reason.strip():
        problem = "a purge needs a reason"
    elif ends.ends_on is None:
        problem = f"retained: {ends.why}"
    elif today <= ends.ends_on:
        problem = f"retained until {ends.ends_on.isoformat()} (11.6)"
    if problem:
        record_event(
            AuditKind.ADMIN_ACTION,
            f"purge refused: {problem}",
            person=by,
            outcome=Outcome.REFUSED,
            detail={**detail, "why": problem},
            warning=True,
        )
        raise RetentionRefused(f"{record} cannot be purged: {problem}")
    record_event(AuditKind.ADMIN_ACTION, "purge allowed", person=by, detail=detail)
    return ends


def purge_file(file_id: int, *, by: str, reason: str, today: date | None = None) -> PurgeRecord:
    """Purge one stored file (Administrator, reason, after the bid's clock ends, no hold).
    Every attempt is an audit entry; the register row and the purge record are kept."""
    row = BidFile.objects.get(pk=file_id)
    record = f"file {row.file_id} ({row.name}, revision {row.revision})"
    if PurgeRecord.objects.filter(file=row).exists():
        record_event(
            AuditKind.ADMIN_ACTION,
            "purge refused: already purged",
            person=by,
            outcome=Outcome.REFUSED,
            detail={"bid_ref": row.bid_ref, "record": record, "why": "already purged"},
            warning=True,
        )
        raise RetentionRefused(f"{record} is already purged")
    authorize_purge(row.bid_ref, record, by=by, reason=reason, today=today)
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason):
        purged = PurgeRecord.objects.create(file=row, purged_by=by, reason=reason.strip())
        record_event(
            AuditKind.ADMIN_ACTION,
            "file purged (11.6)",
            person=by,
            detail={
                "bid_ref": row.bid_ref,
                "record": record,
                "reason": reason.strip(),
                "purged": True,
            },  # fmt: skip
        )
        (files_root() / row.path).unlink(missing_ok=True)
    return purged
