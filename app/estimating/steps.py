"""Step engine (design 7.3, 7.3b, Appendix D3/D4, 11.6 permission matrix; block B18a).

Public: start_step(), start_offers() (B117), try_accept(), record_review() and
approve_price() (step 7 parts 1 and 2, 7.3b), fail_step(), record_change() / reopen()
(7.3 reopen rules), steps_for(), states(), register_output(). Every refusal raises
StepRefused with the reason in words.

Build choices (B18a plan, standing approval 2026-11-29), each a TODO(design):
- 11.6 "Estimator" and "Bid Coordinator" are not 4A designations: an Estimator step is
  accepted by a User on the bid team; a Bid Coordinator step by a team member named in
  the bid unit's "Bid Coordinator group" role default (4D.3).
- 7.3 "hold the step's designation on this bid": Second Reviewer, Pricing Approver and
  Authorized Official need the bid team row with that designation; other designations
  need the role table and any bid team row.
- Q5–Q8 steps are read from the bid's own snapshot of the Appendix B defaults (4D.6);
  the price-change, bid-type and step 7 failure rows are build rules (7.3 table, 7.3b).
- 7.3b: step 5 starts after the scope map AND the bid decision (owner decision 2026-12-27,
  BS-029: 7.3b's scope map comes from step 4 or step 2, which both wait for the decision).
- Reopening is per step; 7.3 "only the rows each change affects" needs the T1–T12 rows.
"""

import re
import uuid
from collections.abc import Callable
from decimal import Decimal

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation, Role
from app.core.models import CompanyRole
from app.core.roledefaults import role_default
from app.estimating import acceptance, evaluation
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.contracts import BID_TEAM_DESIGNATIONS
from app.estimating.models import (
    ApprovalAction,
    Bid,
    BidCaptureValue,
    BidStep,
    BidTeamMember,
    ChangeEvent,
    ChangeTrigger,
    StepApproval,
    StepDefinition,
    StepState,
)
from app.rules.approvals import ApprovalRecord
from app.rules.contracts import Marker
from app.rules.status import BidStatus

ESTIMATOR = "Estimator"
BID_COORDINATOR = "Bid Coordinator"
PRICE_STEP = 7
DEFAULT_KEYS = {
    ChangeTrigger.ADDENDUM: "Q5",
    ChangeTrigger.REVISED_DRAWING: "Q6",
    ChangeTrigger.LATE_QUOTE: "Q7",
    ChangeTrigger.WAGE_CHANGE: "Q8",
}
BUILD_RULES = {
    ChangeTrigger.PRICE_CHANGE: (6, 7),
    ChangeTrigger.BID_TYPE_CHANGE: (3,),
    # Owner decision 2026-12-26 (B129): 7.3 has no row for it; step 3 as for the bid type.
    ChangeTrigger.ELIGIBILITY_CHANGE: (3,),
    ChangeTrigger.STEP7_FAILURE: (4, 5, 6),
}
# 7.3 table "Approvals cleared": these also clear the Pricing Approver approval.
CLEARS_PRICE = frozenset(DEFAULT_KEYS) | {ChangeTrigger.PRICE_CHANGE, ChangeTrigger.STEP7_FAILURE}
EARLY_START = {6: ("decision:bid",)}  # 7.3b: step 6 may be drafted early, accepted later
QUALIFICATIONS_FREE = frozenset({5, 6, 7})  # 7.3b G-3: start_after not enforced
STARTABLE = (StepState.NOT_STARTED, StepState.REOPENED, StepState.FAILED)
PRICE_APPROVED, QUALIFICATIONS_REVIEWED = "decision:price_approved", "step:7"
LIVE = (StepState.ACCEPTED, StepState.AWAITING_APPROVAL, StepState.FAILED)


class StepRefused(Exception):
    """A step action refused; the message says why."""


def _not_built(bid: Bid) -> bool:
    return False


# Named outputs (start_after "output:<key>"). The block that builds an output registers
# its probe; until then the output does not exist. scope.load() registers both (B95).
OUTPUT_PROBES: dict[str, Callable[[Bid], bool]] = {
    "scope_map": _not_built,
    "preliminary_scope_map": _not_built,
}


def register_output(key: str, probe: Callable[[Bid], bool]) -> None:
    OUTPUT_PROBES[key] = probe


def _bid(bid_id: uuid.UUID) -> Bid:
    return Bid.objects.select_for_update().get(bid_id=bid_id)


def _definition(number: int) -> StepDefinition:
    try:
        return StepDefinition.objects.get(number=number)
    except StepDefinition.DoesNotExist:
        raise StepRefused(f"there is no step {number}") from None


def _row(bid: Bid, number: int) -> BidStep:
    row, _ = BidStep.objects.get_or_create(
        bid=bid, step_id=number, defaults={"created_by_id": bid.created_by_id}
    )
    return row


def states(bid: Bid) -> dict[int, str]:
    """Every step's state on the bid (not_started when never touched)."""
    found = dict(BidStep.objects.filter(bid=bid).values_list("step_id", "state"))
    numbers = StepDefinition.objects.order_by("number").values_list("number", flat=True)
    return {n: found.get(n, StepState.NOT_STARTED.value) for n in numbers}


def _active(bid: Bid, number: int, action: str | None = None) -> QuerySet[StepApproval]:
    found = StepApproval.objects.filter(bid=bid, step_id=number, cleared_at__isnull=True)
    return found if action is None else found.filter(action=action)


def _accepted(bid: Bid, number: int) -> bool:
    return BidStep.objects.filter(bid=bid, step_id=number, state=StepState.ACCEPTED).exists()


def _met(bid: Bid, entry: str) -> bool:
    if "|" in entry:
        return any(_met(bid, part) for part in entry.split("|"))
    kind, _, name = entry.partition(":")
    if kind == "step":
        return _accepted(bid, int(name))
    if kind == "decision" and name == "bid":
        return (
            _accepted(bid, 1)
            and _active(bid, 1, ApprovalAction.ACCEPT).filter(decision="Bid").exists()
        )
    if kind == "decision" and name == "price_approved":
        return _active(bid, PRICE_STEP, ApprovalAction.PRICE_APPROVAL).exists()
    if kind == "status":
        if name == "SUBMITTED":  # BS-054: a bid with a recorded result was submitted
            # TODO(design): D3 step 10 "after submission" names no later status.
            return bid.status in (BidStatus.SUBMITTED, BidStatus.AWARDED, BidStatus.NOT_AWARDED)
        return bool(bid.status == getattr(BidStatus, name, None))
    if kind == "output":
        return OUTPUT_PROBES.get(name, _not_built)(bid)
    raise StepRefused(f"unknown start condition {entry!r}")


def _unmet(bid: Bid, entries: list[str] | tuple[str, ...], number: int) -> list[str]:
    if number in QUALIFICATIONS_FREE and evaluation.qualifications_only(bid):
        return []
    if number == 8 and evaluation.qualifications_only(bid):
        # 7.3a.3 (B61a): step 7 is the qualifications review; no price approval exists.
        entries = [QUALIFICATIONS_REVIEWED if e == PRICE_APPROVED else e for e in entries]
    return [e for e in entries if not _met(bid, e)]


def _on_team(bid: Bid, person: str) -> bool:
    if not person.isdecimal():
        return False
    return BidTeamMember.objects.filter(bid=bid, user_id=int(person)).exists()


def _may_act(bid: Bid, person: str, designation: str) -> bool:
    """11.6 permission matrix, with the plan's build choices for Estimator/Coordinator."""
    if not _on_team(bid, person):
        return False
    if designation == ESTIMATOR:
        return DbRoleTable().role_of(person) == Role.USER
    if designation == BID_COORDINATOR:
        group = role_default(CompanyRole.BID_COORDINATOR.value, bid.business_unit_id)
        return person in group.members
    if not DbRoleTable().holds(person, designation):
        return False
    if designation in {d.value for d in BID_TEAM_DESIGNATIONS}:
        return BidTeamMember.objects.filter(
            bid=bid, user_id=int(person), designation=designation
        ).exists()
    return True


def _team(bid: Bid) -> set[str]:
    rows = BidTeamMember.objects.filter(bid=bid).values_list("user_id", flat=True)
    return {str(user_id) for user_id in rows}


def _check_approval(bid: Bid, approval: ApprovalRecord, designation: str) -> None:
    if approval.designation != designation:
        raise StepRefused(f"this approval needs the {designation} designation")
    if not _may_act(bid, approval.person, designation):
        if not any(_may_act(bid, person, designation) for person in _team(bid)):
            # 4D.5 G-2 (B57a; AT-C2): nobody on the bid holds the step's designation.
            raise StepRefused(
                f"G-2 Role not assigned: no {designation} on this bid (Unknown owner)"
            )
        raise StepRefused(f"the approver does not hold {designation} on this bid")


def _save_approval(
    bid: Bid,
    number: int,
    action: str,
    approval: ApprovalRecord,
    result: TestResult | None,
    decision: str = "",
    price_seen: Decimal | None = None,
) -> StepApproval:
    return StepApproval.objects.create(
        bid=bid,
        step_id=number,
        action=action,
        person_id=int(approval.person),
        official_name=approval.official_name,
        designation=approval.designation,
        on=approval.on,
        evidence_file=approval.evidence_file,
        decision=decision,
        test_id="" if result is None else acceptance.test_for(_definition(number)).id,
        test_outcome="" if result is None else result.outcome.value,
        test_notes="" if result is None else "; ".join(result.reasons),
        price_seen=price_seen,
        created_by_id=int(approval.person),
    )


def _set(row: BidStep, state: StepState, by: str, note: str = "") -> None:
    row.state, row.note, row.updated_by_id = state.value, note, int(by)
    row.save()


def start_step(bid_id: uuid.UUID, number: int, *, by: str) -> BidStep:
    """Start a step once its start_after conditions hold (7.3b; AT-E5)."""
    defn = _definition(number)
    with transaction.atomic(), audit_context(person=by, source="user"):
        bid = _bid(bid_id)
        if not _on_team(bid, by):
            raise StepRefused("only the bid team starts steps")
        row = _row(bid, number)
        if row.state not in STARTABLE:
            raise StepRefused(f"step {number} is already {row.get_state_display().lower()}")
        unmet = _unmet(bid, EARLY_START.get(number, tuple(defn.start_after)), number)
        if unmet:
            raise StepRefused(f"step {number} cannot start before: {', '.join(unmet)}")
        _set(row, StepState.IN_PROGRESS, by)
        return row


# Plain words for the start_after entries (11.2a); "step:<n>" is worded in _words().
CONDITION_WORDS = {
    "decision:bid": "step 1 is accepted with the decision Bid",
    PRICE_APPROVED: "the price is approved (step 7)",
    "output:scope_map": "a scope assignment names who performs it",
    "output:preliminary_scope_map": "a trade package has a scope description",
    "status:SUBMITTED": "the bid is submitted",
}


def _words(entry: str) -> str:
    if "|" in entry:
        return " or ".join(_words(part) for part in entry.split("|"))
    kind, _, name = entry.partition(":")
    return f"step {name} is accepted" if kind == "step" else CONDITION_WORDS.get(entry, entry)


def start_offers(bid: Bid, person: str) -> dict[int, str]:
    """B117 (BS-006): each step that is not running or accepted, with "" when the person may
    start it now, or the reason in plain words why not (11.2a "Only what the person can
    do"). Read-only: start_step() checks the same rules again."""
    now, on_team = states(bid), _on_team(bid, person)
    offers = {}
    for defn in StepDefinition.objects.order_by("number"):
        if now[defn.number] not in STARTABLE:
            continue
        unmet = _unmet(bid, EARLY_START.get(defn.number, tuple(defn.start_after)), defn.number)
        if unmet:
            offers[defn.number] = f"Starts once {' and '.join(_words(e) for e in unmet)}."
        else:
            offers[defn.number] = "" if on_team else "Only the bid team starts steps."
    return offers


def try_accept(
    bid_id: uuid.UUID, number: int, approval: ApprovalRecord, *, decision: str = ""
) -> TestResult:
    """7.3 try_accept: the approver must hold the step's designation on this bid; the
    step's acceptance test runs; a failed test sets the D3 failure action."""
    defn = _definition(number)
    if number == PRICE_STEP:
        raise StepRefused("step 7 is accepted by the second review and the price approval")
    with transaction.atomic(), audit_context(person=approval.person, source="user"):
        bid = _bid(bid_id)
        row = _row(bid, number)
        if row.state not in (StepState.IN_PROGRESS, StepState.AWAITING_APPROVAL):
            raise StepRefused(f"step {number} is not in progress")
        unmet = _unmet(bid, tuple(defn.start_after), number)
        if unmet:
            raise StepRefused(f"step {number} cannot be accepted before: {', '.join(unmet)}")
        _check_approval(bid, approval, defn.accountable_designation)
        if number == 1 and decision not in ("Bid", "No bid"):
            raise StepRefused("step 1 records the decision: Bid or No bid")
        result = acceptance.run(bid, defn)
        if result.outcome is Outcome.FAILED:
            _set(row, StepState.FAILED, approval.person, defn.failure_action)
            return result
        _save_approval(bid, number, ApprovalAction.ACCEPT, approval, result, decision)
        _set(row, StepState.ACCEPTED, approval.person)
        return result


def _before_price(bid: Bid) -> list[str]:
    needed = StepDefinition.objects.filter(
        required_before_price_approval=True, number__lt=PRICE_STEP
    ).order_by("number")
    return [f"step:{d.number}" for d in needed if not _accepted(bid, d.number)]


def record_review(bid_id: uuid.UUID, approval: ApprovalRecord) -> StepApproval:
    """Step 7 part 1: the Second Reviewer's review record (7.3b). The reviewer is not the
    preparer (taken as the bid's starter, B17a) nor the person who accepted step 6."""
    with transaction.atomic(), audit_context(person=approval.person, source="user"):
        bid = _bid(bid_id)
        row = _row(bid, PRICE_STEP)
        if row.state != StepState.IN_PROGRESS:
            raise StepRefused("step 7 is not in progress")
        missing = _before_price(bid)
        if missing:
            raise StepRefused(f"the second review waits for: {', '.join(missing)}")
        _check_approval(bid, approval, Designation.SECOND_REVIEWER.value)
        step6 = _active(bid, 6, ApprovalAction.ACCEPT).values_list("person_id", flat=True)
        if approval.person in {str(bid.created_by_id), *(str(p) for p in step6)}:
            raise StepRefused("the Second Reviewer cannot be the preparer")
        saved = _save_approval(bid, PRICE_STEP, ApprovalAction.SECOND_REVIEW, approval, None)
        _set(row, StepState.AWAITING_APPROVAL, approval.person)
        return saved


def _not_verified_lines(bid: Bid) -> list[str]:
    """B148 (BS-058): the bid lines whose amount is Not verified; 5.1: not usable for
    approval."""
    from app.estimating import reconcile  # noqa: PLC0415 (reconcile imports steps' users)

    return [
        row.bid_line
        for row in reconcile.lines(bid)
        if reconcile.tracked(row, "extended").marker is Marker.NOT_VERIFIED
    ]


def second_price_approver(bid: Bid) -> str:
    """B120: the tier designation whose approval step 7 waits for, or "" while it waits for
    the Pricing Approver. A first approval counts only for the price it was given for."""
    from app.estimating import pricetier

    tier, refusal = pricetier.required(bid)
    first = _active(bid, PRICE_STEP, ApprovalAction.PRICE_FIRST).order_by("-created_at").first()
    if refusal or not tier or first is None or first.price_seen != pricetier.price_cents(bid):
        return ""
    return tier


def approve_price(bid_id: uuid.UUID, approval: ApprovalRecord) -> TestResult:
    """Step 7 part 2: the Pricing Approver approves only after steps 2–6 (and the other
    steps required before price approval) are accepted and a review exists (AT-E6).

    B97: the bid price's threshold tier names an approver (5.4, 4D.2 3; pricetier.required).
    B120 (owner decision 2026-12-22, BS-025): a Pricing Approver who does not hold that
    designation on the bid gives the first of two approvals; the price is approved when a
    holder of the tier's designation also approves the same price.
    """
    from app.estimating import pricetier

    defn = _definition(PRICE_STEP)
    pricing = Designation.PRICING_APPROVER.value
    with transaction.atomic(), audit_context(person=approval.person, source="user"):
        bid = _bid(bid_id)
        missing = _before_price(bid)
        if missing:
            raise StepRefused(f"price approval waits for: {', '.join(missing)}")
        if not _active(bid, PRICE_STEP, ApprovalAction.SECOND_REVIEW).exists():
            raise StepRefused("price approval waits for the Second Reviewer's review record")
        unsure = _not_verified_lines(bid)
        if unsure:
            raise StepRefused(
                f"price approval waits: bid line {', '.join(unsure)} is Not verified (5.1)"
            )
        second = second_price_approver(bid)
        as_second = bool(second) and approval.designation == second
        _check_approval(bid, approval, second if as_second else pricing)
        tier, refusal = pricetier.required(bid)
        if refusal:
            raise StepRefused(refusal)
        final = as_second or not tier or _may_act(bid, approval.person, tier)
        if not final and not any(_may_act(bid, p, str(tier)) for p in _team(bid)):
            raise StepRefused(
                f"the bid price falls in the threshold tier approved by the {tier}; "
                f"nobody holds {tier} on this bid (5.4, 4D.2)"
            )
        result = acceptance.run(bid, defn)
        row = _row(bid, PRICE_STEP)
        if result.outcome is Outcome.FAILED:
            _set(row, StepState.FAILED, approval.person, defn.failure_action)
            return result
        action = ApprovalAction.PRICE_APPROVAL if final else ApprovalAction.PRICE_FIRST
        seen = pricetier.price_cents(bid)
        _save_approval(bid, PRICE_STEP, action, approval, result, price_seen=seen)
        if final:
            _set(row, StepState.ACCEPTED, approval.person)
        return result


def fail_step(bid_id: uuid.UUID, number: int, *, by: str, reason: str) -> ChangeEvent | None:
    """A step fails with its D3 failure action; a step 7 failure reopens 4–6 (AT-E7)."""
    defn = _definition(number)
    if not reason.strip():
        raise StepRefused("give the reason the step failed")
    with transaction.atomic(), audit_context(person=by, source="user", reason=reason):
        bid = _bid(bid_id)
        row = _row(bid, number)
        if row.state not in (StepState.IN_PROGRESS, StepState.AWAITING_APPROVAL):
            raise StepRefused(f"step {number} is not in progress")
        allowed = (
            (Designation.SECOND_REVIEWER.value, Designation.PRICING_APPROVER.value)
            if number == PRICE_STEP
            else (defn.accountable_designation,)
        )
        if not any(_may_act(bid, by, d) for d in allowed):
            raise StepRefused(f"only {' or '.join(allowed)} on this bid fails step {number}")
        _set(row, StepState.FAILED, by, defn.failure_action)
        if number != PRICE_STEP:
            return None
        return _record(bid, ChangeTrigger.STEP7_FAILURE, by=by, detail=reason.strip())


def _bid_defaults(bid: Bid) -> dict[str, str]:
    row = (
        BidCaptureValue.objects.filter(bid=bid, field_id="company_defaults")
        .order_by("-version__seq")
        .first()
    )
    values = None if row is None else row.value_json.get("values")
    return values if isinstance(values, dict) else {}


def steps_for(bid: Bid, trigger: str) -> tuple[int, ...]:
    """The steps a trigger reopens on this bid (7.3 reopen rules)."""
    trigger = ChangeTrigger(trigger)
    if trigger in BUILD_RULES:
        return BUILD_RULES[trigger]
    key = DEFAULT_KEYS[trigger]
    text = _bid_defaults(bid).get(key, "")
    found = sorted({int(n) for n in re.findall(r"\b(10|[0-9])\b", text)})
    if not found:
        raise StepRefused(f"the bid's {key} (steps reopened) is Unknown")
    return tuple(found)


def reopen(bid: Bid, change: ChangeEvent) -> None:
    """7.3 reopen: clear the approvals of the reopened steps (and the Pricing Approver
    approval where the 7.3 table says so); live steps become reopened."""
    now, by = timezone.now(), str(change.created_by_id)
    numbers = list(change.steps_reopened)
    if change.trigger in CLEARS_PRICE and PRICE_STEP not in numbers:
        numbers.append(PRICE_STEP)
    for number in numbers:
        for approval in _active(bid, number):  # one save each, so the change log sees it
            approval.cleared_at, approval.cleared_by_change = now, change
            approval.updated_by_id = int(by)
            approval.save()
        row = BidStep.objects.filter(bid=bid, step_id=number).first()
        keep_failed = number == PRICE_STEP and change.trigger == ChangeTrigger.STEP7_FAILURE
        if row is not None and row.state in LIVE and not keep_failed:
            _set(row, StepState.REOPENED, by, f"{change.trigger}: {change.detail}")


def _record(bid: Bid, trigger: str, *, by: str, detail: str) -> ChangeEvent:
    change = ChangeEvent.objects.create(
        bid=bid,
        trigger=ChangeTrigger(trigger).value,
        detail=detail,
        steps_reopened=list(steps_for(bid, trigger)),
        created_by_id=int(by),
    )
    reopen(bid, change)
    return change


# Called after record_change() in its transaction: fn(change, rows) (B57c: the 7.3
# late-addendum escalation). rows = the rows the recorder says the change reopened.
AFTER_CHANGE: list[Callable[[ChangeEvent, tuple[str, ...]], object]] = []


def register_after_change(fn: Callable[[ChangeEvent, tuple[str, ...]], object]) -> None:
    if fn not in AFTER_CHANGE:
        AFTER_CHANGE.append(fn)


def record_change(
    bid_id: uuid.UUID, trigger: str, *, by: str, detail: str, rows: tuple[str, ...] = ()
) -> ChangeEvent:
    """A bid team member records a change (addendum, drawing, quote, wage, price) and
    confirms the steps it reopens (7.3; AT-E4), optionally listing the rows it reopens."""
    if not detail.strip():
        raise StepRefused("describe the change")
    with transaction.atomic(), audit_context(person=by, source="user", reason=detail):
        bid = _bid(bid_id)
        if not _on_team(bid, by):
            raise StepRefused("only the bid team records changes")
        change = _record(bid, trigger, by=by, detail=detail.strip())
        listed = tuple(r.strip() for r in rows if r.strip())
        for after in AFTER_CHANGE:
            after(change, listed)
        return change


def record_new_version(bid: Bid, *, by: str, detail: str) -> ChangeEvent:
    """Called by versions.new_version() inside its transaction (4D.5 G-11, AT-C11).

    TODO(design): 7.3 has no "new bid version" row and approvals are kept per bid (not
    per version): the row "Any change to the approved price" is used (steps 6 and 7
    reopened, the Pricing Approver approval cleared), so the version needs a new price
    approval. Whether earlier steps' approvals belong to the old version is not stated.
    """
    return _record(bid, ChangeTrigger.PRICE_CHANGE, by=by, detail=detail)


def eligibility_reopens(bid: Bid) -> bool:
    """Correcting the set-aside type or NAICS code would reopen work on step 3 now."""
    (number,) = BUILD_RULES[ChangeTrigger.ELIGIBILITY_CHANGE]
    return states(bid).get(number) in {s.value for s in LIVE}


def record_eligibility_change(bid: Bid, *, by: str, detail: str) -> ChangeEvent | None:
    """Called by set_routing_fact() inside its transaction (B129): a corrected set-aside type
    or NAICS code reopens step 3. None when step 3 has no work to reopen yet."""
    if not eligibility_reopens(bid):
        return None
    return _record(bid, ChangeTrigger.ELIGIBILITY_CHANGE, by=by, detail=detail)


def record_bid_type_change(bid: Bid, *, by: str, detail: str) -> ChangeEvent:
    """Called by confirm_bid_type() inside its transaction (AT-E28: reopens step 3).

    TODO(design): AT-E28 "re-evaluates the release checks": the T12 block.
    """
    return _record(bid, ChangeTrigger.BID_TYPE_CHANGE, by=by, detail=detail)
