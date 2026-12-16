"""Contract changes after award (block B74a; design 7.13, 11.6 legal hold, AT-CC1).

record_change() opens a contract_change (CC-<NNNN>) on an AWARDED bid: source, the T1 row of
the clause, and the notice deadline the clause states, read from a regulatory_check (Unknown
when the clause states none). The owner is notified when the change is recorded and again
at 24 hours and 1 hour before the deadline (run()). set_status() moves the change along the
7.13 statuses; "Disputed or claim" needs the bid's Contracts Lead and puts the contract on
legal hold (core.retention), which stays until the Contracts Lead releases it with a reason.

Built in B74b, not here: AI task EST-17 (effects), the link from a package revision to its
change, and the READY FOR AUTHORIZED RELEASE rule for a revision caused by a change (7.13, 9.9).

TODO(design): 7.13 gives no designation for recording a change or moving its status (bid
team); no status order (any status except out of Withdrawn or Closed); no ID form (CC-<NNNN>).
TODO(design): 7.13 "Deadlines notify their owner at the 11.6 intervals": 11.6 lead_days comes
from a T3 event; a change has none, so the owner is notified at recording (point lead_days),
then at 24 hours and 1 hour; run() is not yet called by the worker command (B62b).
TODO(design): 7.13 does not say whether a verified regulatory_check is needed for the deadline:
an unverified check is shown "Not verified" (regulatory.state) and still notifies.
TODO(design): 11.6 does not say a hold ends when the dispute does: it stays until released.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from app.core import retention
from app.core.audit import audit_context
from app.core.models import User
from app.estimating import deadlines, home, regulatory, steps
from app.estimating.models import (
    CHANGE_SOURCES,
    CHANGE_STATUSES,
    Bid,
    BidTeamMember,
    ComplianceReq,
    ContractChange,
    DeadlineNotice,
    RegulatoryCheck,
)
from app.rules.contracts import Marker
from app.rules.status import BidStatus

SOURCE = "Contract change"  # change_log source (6.1)
DISPUTED = "Disputed or claim"
ENDED = ("Withdrawn", "Closed")
OPEN_STATUSES = tuple(s for s in CHANGE_STATUSES if s not in ("Executed", *ENDED))


class ChangeRefused(ValueError):
    """A contract change was refused; the message says why."""


def _team(bid: Bid, by: User) -> None:
    if not BidTeamMember.objects.filter(bid=bid, user=by).exists():
        raise ChangeRefused("only the bid team records contract changes")


def _next_no(bid: Bid) -> str:
    return f"CC-{ContractChange.objects.filter(bid=bid).count() + 1:04d}"


def deadline(change: ContractChange) -> tuple[datetime | None, Marker, str]:
    """(notice due, marker, words): Unknown when the clause states none; Not verified while
    its regulatory_check is not verified (4D.4 D)."""
    if change.notice_due is None or change.notice_check is None:
        return None, Marker.UNKNOWN, "Unknown: the clause states no notice deadline"
    marker, why = regulatory.state(change.notice_check)
    due = deadlines._local(change.notice_due, change.bid.due_tz)
    return (
        change.notice_due,
        marker,
        due if marker is Marker.NONE else f"{due} (Not verified: {why})",
    )


def _notice(change: ContractChange, point: str) -> DeadlineNotice | None:
    due = change.notice_due
    if due is None or not home.reaches(change.bid, change.owner):  # B82b2 (11.2a)
        return None
    keys = {
        "bid": change.bid,
        "event_id": f"change:{change.change_no}",
        "point": point,
        "recipient": change.owner,
        "due_at": due,
    }
    if DeadlineNotice.objects.filter(**keys).exists():
        return None
    text = (
        f"Contract change {change.change_no} on bid {change.bid.bid_no} {change.bid.name}: "
        f"notice deadline {deadline(change)[2]}. Status {change.status}."
    )
    notice = DeadlineNotice(
        **keys,
        due_tz=change.bid.due_tz,
        not_verified=deadline(change)[1] is not Marker.NONE,
        text=text,
    )
    try:
        with transaction.atomic():
            notice.save()
    except IntegrityError:
        return None
    notice.email = deadlines._email(notice)
    notice.save(update_fields=["email"])
    return notice


def record_change(
    bid: Bid,
    *,
    by: User,
    source: str,
    description: str,
    owner: User,
    clause_req_id: str = "",
    notice_check: RegulatoryCheck | None = None,
    notice_due: datetime | None = None,
) -> ContractChange:
    """Record a change (status Identified) and notify its owner of the notice deadline."""
    _team(bid, by)
    if bid.status != BidStatus.AWARDED.value:
        raise ChangeRefused(f"contract changes follow award; the bid is {bid.status}")
    if source not in CHANGE_SOURCES:
        raise ChangeRefused(f"source must be one of: {', '.join(CHANGE_SOURCES)}")
    if not description.strip():
        raise ChangeRefused("a contract change needs a description")
    if clause_req_id and not ComplianceReq.objects.filter(bid=bid, req_id=clause_req_id).exists():
        raise ChangeRefused(f"{clause_req_id} is not a T1 row of this bid")
    if notice_due is not None and (notice_check is None or notice_check.bid_id != bid.bid_id):
        raise ChangeRefused("a notice deadline comes from a regulatory_check of this bid")
    known = notice_due is not None
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        change = ContractChange.objects.create(
            bid=bid,
            change_no=_next_no(bid),
            source=source,
            description=description.strip(),
            clause_req_id=clause_req_id,
            notice_check=notice_check if known else None,
            notice_due=notice_due,
            notice_due_m="" if known else Marker.UNKNOWN.value,
            owner=owner,
            created_by=by,
        )
        _notice(change, deadlines.LEAD)
    return change


def set_status(
    change: ContractChange, status: str, *, by: User, reason: str = ""
) -> ContractChange:
    """Move the change to a 7.13 status; Disputed or claim puts the bid on legal hold."""
    bid = change.bid
    _team(bid, by)
    if status not in CHANGE_STATUSES:
        raise ChangeRefused(f"{status} is not a contract change status")
    if change.status in ENDED:
        raise ChangeRefused(f"{change.change_no} is {change.status} and is not reopened")
    if status == DISPUTED:
        if not steps._may_act(bid, str(by.pk), "Contracts Lead"):
            raise ChangeRefused(f"{DISPUTED} puts the contract on legal hold: Contracts Lead only")
        if not reason.strip():
            raise ChangeRefused(f"{DISPUTED} needs a reason (it is the legal hold reason)")
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE, reason=reason):
        change.status, change.status_reason, change.updated_by = status, reason.strip(), by
        change.save()
        if status == DISPUTED:
            try:
                retention.place_hold(
                    str(bid.bid_id),
                    f"{change.change_no}: {reason.strip()}",
                    by=str(by.pk),
                    source=f"contract_change:{change.change_no}",
                )
            except retention.RetentionRefused as refused:
                raise ChangeRefused(str(refused)) from refused
    return change


def run(now: datetime | None = None) -> list[DeadlineNotice]:
    """The 24 hour and 1 hour notices to each owner of an open change with a deadline."""
    now = now or timezone.now()
    made: list[DeadlineNotice | None] = []
    open_rows = ContractChange.objects.filter(
        status__in=OPEN_STATUSES, notice_due__gt=now
    ).select_related("bid", "owner", "notice_check")
    with audit_context(person="", source="system", reason="contract change deadline (7.13)"):
        for row in open_rows:
            due = row.notice_due or now  # the filter keeps only rows with a deadline
            passed = [
                point
                for point, before in ((deadlines.DAY, 24), (deadlines.HOUR, 1))
                if due - timedelta(hours=before) <= now
            ]
            if passed:
                made.append(_notice(row, passed[-1]))  # the latest point, as B62b
    return [n for n in made if n is not None]


def open_changes(bid: Bid) -> Iterable[ContractChange]:
    return ContractChange.objects.filter(bid=bid, status__in=OPEN_STATUSES).order_by("change_no")
