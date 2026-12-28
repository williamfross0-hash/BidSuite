"""Step 10 closeout records and gate G-8 (block B63a; design 4D.4 F, 4D.5 G-8, 7.4e
closeout_record and lesson, 4D.6 closeout_deadline).

record_result() records the result (AWARDED, NOT AWARDED or WITHDRAWN) with the protest,
mistake-claim and withdrawal deadlines, which 4D.4 F requires when the result is recorded.
A deadline's day count is Not verified unless it has a verified DayCount regulatory_check
(4D.4 D). G-8 blocks nothing: each unverified deadline notifies its owner and the bid's
Contracts Lead (in-app deadline_notice and email, as B62b).

TODO(design): 4D.4 F "unless it has a regulatory_check": read as a linked DayCount check of
this bid that is itself verified (regulatory.state); a linked check still Not verified does
not count.
TODO(design): 4D.4 F "Approver = authorized designation": the bid's Authorized Official
records the extension as its approver (as for WITHDRAWN, 5.3).
TODO(design): a deadline with an Unknown due time gets no G-8 notice (deadline_notice needs
a due time); the page still shows it Unknown and its day count Not verified. The email
subject is B62b's "Lead time Not verified"; the text names the day count.
B105: run() gives each step 10 deadline with a known due time the 11.6 timed notices (24 hours
and 1 hour before; closeout_deadline has no lead time, so no lead-days point) to its owner,
or to the bid's Contracts Leads when it has no owner; send_deadline_notifications calls it.
TODO(design): 11.6 names the points for T3 events; reading them for closeout_deadline, and
the Contracts Lead as the stand-in owner, are the build's. Report A3 still does not read
closeout_deadline. A validity extension does not move the Validity deadline's due time.
TODO(design): WITHDRAWN is recorded after transitions.withdraw() (5.3 evidence there).
Who records the result: the bid team, as transitions.record_outcome. Lessons and debriefs:
the bid team. A result is recorded once; 4D.4 F gives no correction path.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import deadlines, home, regulatory, steps, transitions
from app.estimating.models import (
    Bid,
    BidAction,
    BidApproval,
    BidTeamMember,
    CloseoutDeadline,
    CloseoutRecord,
    DeadlineNotice,
    Lesson,
    RegulatoryCheck,
    ValidityExtension,
)
from app.rules.contracts import Marker
from app.rules.status import BidStatus, TransitionRefused

REQUIRED_KINDS = ("Protest", "MistakeClaim", "Withdrawal")  # 4D.4 F, at the result
KIND_WORDS = {
    "Protest": "Protest deadline",
    "MistakeClaim": "Mistake-claim deadline",
    "Withdrawal": "Withdrawal deadline",
    "Validity": "Bid validity",
}
GATE_ID = "G-8"


class CloseoutRefused(ValueError):
    """A closeout record was refused; the message says what to fix."""


@dataclass(frozen=True)
class DeadlineIn:
    """One deadline given with the result: due (None = Unknown), owner, the DayCount
    regulatory_check behind its day count (None = Not verified)."""

    due: datetime | None
    owner: User | None = None
    check: RegulatoryCheck | None = None


def _team(bid: Bid, by: User, what: str) -> None:
    if not BidTeamMember.objects.filter(bid=bid, user=by).exists():
        raise CloseoutRefused(f"only the bid team {what}")


def day_count(deadline: CloseoutDeadline) -> tuple[Marker, str]:
    """(marker, words) for the deadline's day count: Not verified unless it has a verified
    DayCount regulatory_check (4D.4 F)."""
    check = deadline.regulatory_check
    if check is None:
        return Marker.NOT_VERIFIED, "Not verified: no regulatory check (4D.4 F)"
    marker, why = regulatory.state(check)
    if marker is Marker.NOT_VERIFIED:
        return Marker.NOT_VERIFIED, f"Not verified: {check.citation}: {why}"
    return Marker.NONE, f"Verified: {check.citation} ({check.section})"


def _contracts_leads(bid: Bid) -> list[User]:
    """People on the bid team who may act as its Contracts Lead (as deadlines.py)."""
    ids = {
        bid.created_by_id,
        *BidTeamMember.objects.filter(bid=bid).values_list("user_id", flat=True),
    }
    lead = Designation.CONTRACTS_LEAD.value
    return [
        user
        for user in User.objects.filter(pk__in=ids).order_by("pk")
        if steps._may_act(bid, str(user.pk), lead)
    ]


def _text(deadline: CloseoutDeadline, why: str) -> str:
    bid = deadline.bid
    due = "Unknown" if deadline.due is None else deadlines._local(deadline.due, bid.due_tz)
    return (
        f"{GATE_ID} closeout deadline unverified: {KIND_WORDS[deadline.kind]} on bid "
        f"{bid.bid_no} {bid.name} is due {due}. Day count {why}. Nothing is blocked; "
        f"please verify the day count."
    )


def notify(deadline: CloseoutDeadline) -> list[DeadlineNotice]:
    """G-8: notify the owner and each Contracts Lead once when the day count is Not
    verified (4D.5). Returns the new notices; nothing is blocked."""
    marker, why = day_count(deadline)
    if marker is not Marker.NOT_VERIFIED or deadline.due is None:
        return []
    people = {u.pk: u for u in _contracts_leads(deadline.bid)}
    if deadline.owner is not None:
        people.setdefault(deadline.owner.pk, deadline.owner)
    made: list[DeadlineNotice] = []
    for person in people.values():
        if not home.reaches(deadline.bid, person):  # B82b2 (11.2a)
            continue
        keys = {
            "bid": deadline.bid,
            "event_id": f"closeout:{deadline.kind}",
            "point": deadlines.NOT_VERIFIED,
            "recipient": person,
            "due_at": deadline.due,
        }
        if DeadlineNotice.objects.filter(**keys).exists():
            continue
        notice = DeadlineNotice(
            **keys, due_tz=deadline.bid.due_tz, not_verified=True, text=_text(deadline, why)
        )
        try:
            with transaction.atomic():
                notice.save()
        except IntegrityError:  # made by another run first
            continue
        notice.email = deadlines._email(notice)
        notice.save(update_fields=["email"])
        made.append(notice)
    return made


def _check(bid: Bid, check: RegulatoryCheck | None, kind: str) -> RegulatoryCheck | None:
    if check is not None and (check.bid_id != bid.bid_id or check.subject_type != "DayCount"):
        raise CloseoutRefused(f"{KIND_WORDS[kind]}: the check must be a DayCount check of this bid")
    return check


def record_result(
    bid: Bid,
    result: str,
    *,
    notice_file_id: str,
    dates: dict[str, DeadlineIn],
    by: User,
) -> CloseoutRecord:
    """Record the step 10 result with its closeout deadlines (4D.4 F); AWARDED and NOT
    AWARDED move the bid through transitions.record_outcome (5.3). Then G-8 notifies."""
    _team(bid, by, "records the result")
    missing = [KIND_WORDS[k] for k in REQUIRED_KINDS if k not in dates]
    if missing:
        raise CloseoutRefused("required when the result is recorded: " + ", ".join(missing))
    unknown = [k for k in dates if k not in KIND_WORDS]
    if unknown:
        raise CloseoutRefused("unknown deadline kind: " + ", ".join(unknown))
    if CloseoutRecord.objects.filter(bid=bid).exists():
        raise CloseoutRefused("the result is already recorded")
    checks = {kind: _check(bid, given.check, kind) for kind, given in dates.items()}
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        if result == "WITHDRAWN":
            if bid.status != BidStatus.WITHDRAWN.value:
                raise CloseoutRefused("withdraw the bid first (Authorized Official, 5.3)")
            approval = (
                BidApproval.objects.filter(bid=bid, action=BidAction.WITHDRAW)
                .order_by("-created_at")
                .first()
            )
            doc = "" if approval is None else str(approval.evidence_id)
        elif result in ("AWARDED", "NOT AWARDED"):
            if bid.status == result:  # BS-053: the outcome was recorded on the status page
                version = bid.versions.order_by("-seq").first()
            else:
                try:
                    version = transitions.record_outcome(
                        bid, awarded=result == "AWARDED", notice_file_id=notice_file_id, by=by
                    )
                except TransitionRefused as exc:
                    raise CloseoutRefused(str(exc)) from exc
            doc = "" if version is None else version.outcome_attachment_id
        else:
            raise CloseoutRefused("result must be AWARDED, NOT AWARDED or WITHDRAWN")
        record = CloseoutRecord.objects.create(
            bid=bid, result=result, result_doc_id=doc or notice_file_id, created_by=by
        )
        rows = [
            CloseoutDeadline.objects.create(
                bid=bid,
                kind=kind,
                due=given.due,
                due_m="" if given.due is not None else Marker.UNKNOWN.value,
                regulatory_check=checks[kind],
                owner=given.owner,
                created_by=by,
            )
            for kind, given in dates.items()
        ]
    for row in rows:
        notify(row)
    return record


def add_lesson(
    bid: Bid, lesson_id: str, lesson: str, *, owner: User | None, by: User,
    action: str = "", status: str = "",
) -> Lesson:  # fmt: skip
    """A lesson with its owner (4D.4 F: owner required per lesson)."""
    _team(bid, by, "records lessons")
    errors = [
        why
        for why, bad in (
            ("a lesson needs an owner", owner is None),
            ("a lesson needs an ID", not lesson_id.strip()),
            ("a lesson needs its text", not lesson.strip()),
        )
        if bad
    ]
    if Lesson.objects.filter(bid=bid, lesson_id=lesson_id.strip()).exists():
        errors.append(f"lesson {lesson_id.strip()} already exists")
    if errors or owner is None:
        raise CloseoutRefused("; ".join(errors))
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return Lesson.objects.create(
            bid=bid, lesson_id=lesson_id.strip(), lesson=lesson.strip(), owner=owner,
            action=action.strip(), status=status.strip(), created_by=by,
        )  # fmt: skip


def record_debrief(
    bid: Bid, *, by: User, offered: bool | None = None, requested: bool | None = None,
    held: date | None = None, notes: str = "",
) -> CloseoutRecord:  # fmt: skip
    """Debrief offered / requested / held and notes (4D.4 F, optional), after the result."""
    _team(bid, by, "records the debrief")
    record = CloseoutRecord.objects.filter(bid=bid).first()
    if record is None:
        raise CloseoutRefused("record the result first")
    record.debrief_offered, record.debrief_requested = offered, requested
    record.debrief_held_date, record.debrief_notes = held, notes.strip()
    record.updated_by = by
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        record.save()
    return record


def record_extension(
    bid: Bid, *, requested: date, new_expiry: date, aligned: bool, by: User
) -> ValidityExtension:
    """A validity extension, approved by the person recording it, who must hold the
    authorized designation on this bid (4D.4 F; read as the Authorized Official)."""
    if not transitions.is_authorized_official(bid, by):
        raise CloseoutRefused(
            "the approver must hold the authorized designation on this bid (Authorized Official)"
        )
    if new_expiry < requested:
        raise CloseoutRefused("the new expiry is before the requested date")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return ValidityExtension.objects.create(
            bid=bid, requested_date=requested, new_expiry=new_expiry, approver=by,
            aligned=aligned, created_by=by,
        )  # fmt: skip


def local(at: datetime | None, tz: str) -> str:
    """A due time in the bid's time zone, or Unknown."""
    return "Unknown" if at is None else at.astimezone(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M")


def _timed_text(deadline: CloseoutDeadline, point: str, due: datetime) -> str:
    bid = deadline.bid
    return (
        f"{deadlines.POINT_WORDS[point]}: {KIND_WORDS[deadline.kind]} on bid {bid.bid_no} "
        f"{bid.name} is due {deadlines._local(due, bid.due_tz)}."
    )


def run(now: datetime | None = None) -> list[DeadlineNotice]:
    """B105 (11.6): the 24-hour and 1-hour notices before each step 10 deadline, once each
    (the deadline_notice key), in-app and by email when SMTP is set. A late run sends only
    the latest point passed, as deadlines.run."""
    now = now or timezone.now()
    made: list[DeadlineNotice] = []
    rows = CloseoutDeadline.objects.filter(due__gt=now).select_related("bid", "owner")
    with audit_context(person="", source="system", reason="closeout deadline notice (11.6)"):
        for deadline in rows.order_by("bid__bid_no", "kind"):
            due = deadline.due
            if due is None:
                continue
            passed = [
                p for p, at in ((deadlines.DAY, due - timedelta(hours=24)),
                                (deadlines.HOUR, due - timedelta(hours=1))) if at <= now
            ]  # fmt: skip
            if not passed:
                continue
            point = passed[-1]
            people = [deadline.owner] if deadline.owner else _contracts_leads(deadline.bid)
            for person in people:
                if not home.reaches(deadline.bid, person):
                    continue
                keys = {"bid": deadline.bid, "event_id": f"closeout:{deadline.kind}",
                        "point": point, "recipient": person, "due_at": due}  # fmt: skip
                if DeadlineNotice.objects.filter(**keys).exists():
                    continue
                notice = DeadlineNotice(**keys, due_tz=deadline.bid.due_tz,
                                        not_verified=False,
                                        text=_timed_text(deadline, point, due))  # fmt: skip
                try:
                    with transaction.atomic():
                        notice.save()
                except IntegrityError:  # made by another run first
                    continue
                notice.email = deadlines._email(notice)
                notice.save(update_fields=["email"])
                made.append(notice)
    return made
