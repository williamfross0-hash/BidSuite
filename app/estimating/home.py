"""Home pages (block B62a): My Bids and the Approvals inbox (design 7.9, 11.2, 11.2a).

Read-only services for the pages in homepages.py; approve() records an approval only
through the services that already own it (steps.try_accept, record_review, approve_price,
latechange.decide), so every rule of those services still applies.

TODO(design): 7.9 / 11.2a "each open bid": "open" is not defined; read as status HOLD,
READY FOR AUTHORIZED SUBMISSION or SUBMITTED (no result recorded yet).
TODO(design): 7.9 "items waiting for the signed-in user's designations": the inbox lists
step acceptances (7.3, 11.6 permission matrix), the step 7 second review and price
approval, and late-addendum decisions (B57c). Other human-only actions (plug approval,
price-cut request, ethics decisions, release) keep their own pages until their blocks
list them here.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from app.core import notify
from app.core.access import DbRoleTable
from app.core.models import BidFile, Notification, User
from app.estimating import evaluation, latechange, missing, phases, steps
from app.estimating.contracts import BidType
from app.estimating.models import (
    Bid,
    BidStep,
    BidTeamMember,
    BidVersion,
    LateChangeDecision,
    ReleaseCheck,
    StepApproval,
    StepDefinition,
    StepState,
)
from app.estimating.release import FEDERAL_ONLY
from app.rules.approvals import ApprovalRecord
from app.rules.status import BidStatus

OPEN = (BidStatus.HOLD.value, BidStatus.READY.value, BidStatus.SUBMITTED.value)
WAITING = (StepState.IN_PROGRESS.value, StepState.AWAITING_APPROVAL.value)
DECIDED = (BidStatus.AWARDED.value, BidStatus.NOT_AWARDED.value)
CLOSEOUT_STEP = 10
SECOND_REVIEW, PRICE_APPROVAL, LATE = "review", "price", "late"


class InboxRefused(Exception):
    """The approval was refused; the message says what to fix."""


@dataclass(frozen=True)
class InboxItem:
    """One item waiting on the person: key is "<bid>:<kind>:<ref>"."""

    key: str
    bid: Bid
    kind: str  # "step", "review", "price" or "late"
    ref: str  # step number, or the late decision's change_id
    title: str  # plain words
    code: str  # secondary text: step number, designation, section
    designation: str

    @property
    def can_return(self) -> bool:
        """Step 7 may go back to steps 4–6 instead of being approved (7.3b, B138)."""
        return self.kind in (SECOND_REVIEW, PRICE_APPROVAL)

    @property
    def needs_decision(self) -> bool:
        return self.kind == "step" and self.ref == "1"


@dataclass(frozen=True)
class BidRow:
    """One row of My Bids (7.9, 11.2a, AT-E18, AT-UI1)."""

    bid: Bid
    bid_type: str
    due_local: str
    countdown: str
    step: str
    status_words: str
    status: str  # official 5.3 name
    phase: str  # 7.3a.5 badge, "" when not phased
    holds: tuple[evaluation.HoldReason, ...]
    material: tuple[missing.MissingEntry, ...]
    next_action: str
    waiting_on_me: bool
    step_number: int | None = None  # B127: the current step, None when every step is accepted
    step_owner: str = ""  # B127: who is accountable for it


def _person(user: User) -> str:
    return str(user.pk)


def reaches(bid: Bid, person: User) -> bool:
    """B82b2 (11.2a, 6.3): a practice bid's notifications and inbox items go to nobody but
    the person who started it."""
    return not bid.is_practice or person.pk == bid.created_by_id


def _bids_for(user: User) -> list[Bid]:
    """Bids the person may open (4A: created or on the team), open ones only."""
    mine = Q(created_by=user) | Q(team__user=user, team__removed_at__isnull=True)
    # BS-054: step 10 is accepted with the result document, so after the result is recorded.
    closing = BidStep.objects.filter(step_id=CLOSEOUT_STEP, state__in=WAITING).values("bid_id")
    shown = Q(status__in=OPEN) | Q(status__in=DECIDED, bid_id__in=closing)
    rows = Bid.objects.filter(mine, shown).distinct().order_by("due_utc", "bid_no")
    return list(rows)


def countdown(due: datetime, now: datetime) -> str:
    """Time left to the due date; whole days and hours (the bid's zone shows the date)."""
    seconds = int((due - now).total_seconds())
    days, rest = divmod(abs(seconds), 86400)
    hours, minutes = rest // 3600, rest % 3600 // 60
    text = f"{days} day{'s' if days != 1 else ''} {hours} h" if days else f"{hours} h {minutes} min"
    return f"{text} left" if seconds >= 0 else f"past due by {text}"


def due_local(bid: Bid) -> str:
    local = bid.due_utc.astimezone(ZoneInfo(bid.due_tz))
    zone = "" if local.tzname() == bid.due_tz else f" ({bid.due_tz})"
    return f"{local:%d %b %Y %H:%M} {local.tzname()}{zone}"


def _status(bid: Bid, ev: evaluation.BidEvaluation) -> tuple[str, str]:
    """The latest version's status (HOLD / READY worked out by the evaluation service)."""
    version = BidVersion.objects.filter(bid=bid).order_by("-seq").first()
    stored = bid.status if version is None else version.status
    if stored in (BidStatus.HOLD.value, BidStatus.READY.value):
        return ev.status_words, ev.status
    return evaluation.STATUS_WORDS[BidStatus(stored)], stored


def _step_words(bid: Bid) -> str:
    number = missing.current_step(bid)
    if number is None:
        return "Every step accepted"
    name = StepDefinition.objects.filter(number=number).values_list("name", flat=True).first()
    return f"Step {number} {name or ''}".rstrip()


def _waiting(bid: Bid, user: User) -> list[InboxItem]:
    """What on this bid waits for a designation the person may act for (11.6 matrix)."""
    me, items = _person(user), []
    rows = BidStep.objects.filter(bid=bid, state__in=WAITING).select_related("step")
    for row in rows.order_by("step_id"):
        defn = row.step
        if defn.number == steps.PRICE_STEP:
            reviewed = StepApproval.objects.filter(
                bid=bid, step_id=steps.PRICE_STEP, action="Second review", cleared_at=None
            ).exists()
            second = steps.second_price_approver(bid) if reviewed else ""
            kind, designation = (
                (PRICE_APPROVAL, second or "Pricing Approver")
                if reviewed
                else (SECOND_REVIEW, "Second Reviewer")
            )
            words = "Approve the price" if reviewed else "Review the price (second review)"
            if second:  # B120: the Pricing Approver has approved this price
                words = "Approve the price (second of two approvals)"
        else:
            kind, designation = "step", defn.accountable_designation
            words = f"Accept step {defn.number}: {defn.name}"
        if steps._may_act(bid, me, designation):
            code = f"Step {defn.number} · {designation} · 7.3"
            items.append(
                InboxItem(
                    f"{bid.bid_id}:{kind}:{defn.number}",
                    bid,
                    kind,
                    str(defn.number),
                    words,
                    code,
                    designation,
                )
            )
    if steps._may_act(bid, me, "Bid Manager"):
        for d in latechange.open_decisions(bid):
            items.append(
                InboxItem(
                    f"{bid.bid_id}:{LATE}:{d.change_id}",
                    bid,
                    LATE,
                    str(d.change_id),
                    f"Decide on a late addendum: {d.change.detail}",
                    "Bid Manager · 7.3 late-addendum escalation",
                    "Bid Manager",
                )
            )
    return items


def waiting_items(bid: Bid, user: User) -> list[InboxItem]:
    """B127: the bid's items in this person's Approvals inbox (as inbox(), for one bid)."""
    return _waiting(bid, user) if bid.status in (*OPEN, *DECIDED) and reaches(bid, user) else []


def waiting_steps(bid: Bid, user: User) -> set[int]:
    """B117: the bid's steps waiting in this person's Approvals inbox."""
    return {int(i.ref) for i in waiting_items(bid, user) if i.kind != LATE}


def inbox(user: User) -> list[InboxItem]:
    """Every item waiting for the person, bid by bid in due-date order (AT-E19)."""
    return [item for bid in _bids_for(user) if reaches(bid, user) for item in _waiting(bid, user)]


def notify_waiting(now: datetime | None = None) -> list[Notification]:
    """B83d1 (11.2a "Notifications", 6.3): one "Waiting on you" notification for each new
    Approvals inbox item, which arrives at once whatever the person's mode. Made once per
    person and item key, so a rerun sends nothing twice.

    TODO(design): an item that is cleared and later waits again under the same key is not
    notified a second time (11.2a names no rule for repeats)."""
    bids = Bid.objects.filter(status__in=OPEN)
    ids = set(bids.values_list("created_by_id", flat=True))
    ids |= set(BidTeamMember.objects.filter(bid__in=bids).values_list("user_id", flat=True))
    made: list[Notification] = []
    for person in User.objects.filter(pk__in=ids, is_active=True).order_by("pk"):
        items = inbox(person)
        notify.settle(person, {f"waiting:{item.key}" for item in items}, now)
        for item in items:
            row = notify.notify(
                person,
                f"Waiting on you: {item.title} – bid {item.bid.bid_no} {item.bid.name}",
                kind=notify.WAITING,
                link=reverse("approvals"),
                bid_id=item.bid.bid_id,
                key=f"waiting:{item.key}",
                now=now,
            )
            if row is not None:
                made.append(row)
    return made


def _next_action(
    items: list[InboxItem], material: tuple[missing.MissingEntry, ...], user: User
) -> str:
    if items:
        return items[0].title
    held = {d.value for d in DbRoleTable().designations_of(_person(user))}
    for entry in material:
        if entry.blocks_now and entry.owner in held:
            return f"Enter {entry.label}"
    return "Nothing waiting on you"


def my_bids(user: User, now: datetime | None = None) -> list[BidRow]:
    """One row per open bid, items waiting on the person first (11.2a "One home page")."""
    now, rows = now or timezone.now(), []
    owners = dict(StepDefinition.objects.values_list("number", "accountable_designation"))
    for bid in _bids_for(user):
        ev = evaluation.evaluation_for(bid)
        words, status = _status(bid, ev)
        items = _waiting(bid, user)
        number = missing.current_step(bid)
        material = tuple(m for m in missing.missing_inputs(bid) if m.blocks)
        rows.append(
            BidRow(
                bid,
                BidType(bid.bid_type).label(),
                due_local(bid),
                countdown(bid.due_utc, now),
                _step_words(bid),
                words,
                status,
                phases.phase_badge(bid),
                ev.hold_reasons,
                material,
                _next_action(items, material, user),
                bool(items),
                number,
                "" if number is None else owners.get(number, ""),
            )
        )
    return sorted(rows, key=lambda r: not r.waiting_on_me)  # stable: due-date order kept


def current_files(bid: Bid) -> list[BidFile]:
    """Evidence choices: the bid's current files (4C)."""
    return list(BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False).order_by("name"))


def not_applicable(bid: Bid) -> list[tuple[str, str]]:
    """11.2a "Not applicable to this bid": release checks the bid type makes N/A (T12 7–9
    on Commercial and State and local bids), with their recorded reasons (AT-UI2).
    TODO(design): only release checks exist as bid-type N/A items today; screens and forms
    the bid type makes N/A join this list when their blocks build them."""
    if bid.bid_type in (BidType.FEDERAL.value, BidType.DEFENSE.value):
        return []
    version = BidVersion.objects.filter(bid=bid).order_by("-seq").first()
    rows = ReleaseCheck.objects.filter(
        bid=bid, version=version, check_id__in=FEDERAL_ONLY, result="N/A"
    )
    return [(r.check_id, r.na_reason) for r in rows.order_by("check_id")]


def send_back(user: User, key: str, *, reason: str) -> InboxItem:
    """7.3b "Return to steps 4–6": the Second Reviewer or the Pricing Approver does not
    agree with the price (BS-023). steps.fail_step() keeps the rules."""
    item = next((i for i in inbox(user) if i.key == key), None)
    if item is None or not item.can_return:
        raise InboxRefused("this item is not waiting for you (it may already be done)")
    try:
        steps.fail_step(item.bid.bid_id, steps.PRICE_STEP, by=_person(user), reason=reason)
    except steps.StepRefused as refused:
        raise InboxRefused(str(refused)) from refused
    return item


def approve(
    user: User, key: str, *, evidence: str, decision: str = "", note: str = ""
) -> InboxItem:
    """Record the approval for one inbox item: name, designation, today, an evidence file
    of the bid (7.9, AT-E19). Refusals of the owning service come back as InboxRefused."""
    item = next((i for i in inbox(user) if i.key == key), None)
    if item is None:
        raise InboxRefused("this item is not waiting for you (it may already be done)")
    bid = item.bid
    file = BidFile.objects.filter(
        bid_ref=str(bid.bid_id),
        superseded=False,
        file_id=int(evidence) if evidence.isdecimal() else -1,
    ).first()
    if file is None:
        raise InboxRefused("choose the evidence file: a current file of this bid")
    try:
        if item.kind == LATE:
            row = LateChangeDecision.objects.get(change_id=uuid.UUID(item.ref))
            latechange.decide(row, decision, by=user, note=note)
            return item
        record = ApprovalRecord(
            action=item.title,
            person=_person(user),
            official_name=user.get_full_name() or user.get_username(),
            designation=item.designation,
            on=date.today(),
            evidence_file=str(file.file_id),
        )
        if item.kind == SECOND_REVIEW:
            steps.record_review(bid.bid_id, record)
        elif item.kind == PRICE_APPROVAL:
            result = steps.approve_price(bid.bid_id, record)
            if not result.ok:
                raise InboxRefused("; ".join(result.reasons) or "the price approval failed")
        else:
            result = steps.try_accept(bid.bid_id, int(item.ref), record, decision=decision)
            if not result.ok:
                raise InboxRefused(
                    "the step's acceptance test failed: " + "; ".join(result.reasons)
                )
    except (steps.StepRefused, latechange.DecisionRefused, ValueError) as refused:
        raise InboxRefused(str(refused)) from refused
    return item
