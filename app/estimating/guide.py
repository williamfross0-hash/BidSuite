"""What needs doing, in order (block B127; design 11.2a "One home page", "How to clear a hold",
"Only what the person can do"; 7.9 My Bids).

tasks() turns what BidSuite already knows (the Approvals inbox, Missing Inputs, HOLD reasons
and the step engine) into one list for the person signed in. Each task says what to do, why it
matters and which page to do it on. Nothing here writes, approves or changes a rule.

The order (the owner asked for "by priority", 2026-12-26; the design gives none):
1. The bid due soonest comes first. A bid that passed its due date without being submitted
   comes after them, with one task: move the due date or close the bid. Submitted bids follow,
   and practice bids come last.
2. Within a bid: decisions other people wait for (second review, price approval, late
   addendum), inputs that stop the current step, holds the current step can clear, accepting
   the step, then starting the next one.
Holds of later steps are counted, not listed: they cannot be cleared yet.

TODO(design): 7.9 and 11.2a say items waiting on the person come first but give no order among
them; the order above uses no invented threshold (no "urgent" number of days).
TODO(design): most gates name no owner ("Unknown", 4D.5): their holds are shown to the whole
bid team, and say so.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from django.urls import reverse
from django.utils import timezone

from app.core.access import DbRoleTable, person_id
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import evaluation, home, missing, navigation, pricingterms, steps
from app.estimating.models import Bid, StepDefinition, StepState
from app.rules.status import BidStatus

LATE, DECIDE, ENTER, CLEAR, ACCEPT, START = range(6)  # the order within one bid
ESTIMATOR, UNKNOWN = "Estimator", "Unknown"
# Inputs entered on the Bid facts page (B129), and the part of the page that takes each.
FACT_PARTS = {
    "host_country": "location",
    "host_country_verifier": "location",
    "evaluated_price_rule": "fact-evaluated_price_rule",
    "responsiveness_criteria": "criteria",
}
SHOWN = 5  # tasks listed on My Bids; the rest are folded

# What each step is for, in one plain sentence (from the step names and D3 acceptance tests).
STEP_WHY: dict[int, str] = {
    0: "It records what kind of information the files hold. Uploads and AI stay closed until then.",
    1: "It settles the bid type and the decision to bid or not.",
    2: "It turns the solicitation into requirements, questions and dates the team can work from.",
    3: "It checks the clauses, wages and eligibility before money is spent on the estimate.",
    4: "It fixes what is in the job and how much of it, so quotes and prices have a base.",
    5: "It gets supplier prices onto the same scope so they can be compared.",
    6: "It turns quantities, quotes and rates into the price on the bid form.",
    7: "A second person checks the price before it is approved.",
    8: "It puts together what the buyer asked for.",
    9: "It confirms every release check before the bid leaves the company.",
    10: "It records the result and the lessons while they are fresh.",
}


@dataclass(frozen=True)
class Task:
    """One thing the person can do now."""

    bid: Bid
    rank: int
    title: str  # what to do, starting with a verb
    why: str
    url: str
    button: str
    due: str
    past_due: bool
    who: str = ""  # "Anyone on the bid team" when no one person owns it
    work_url: str = ""  # accepting a step: the page where its work is done
    work_label: str = ""


@dataclass(frozen=True)
class Waiting:
    """A bid the person has nothing to do on, and who it waits for."""

    bid: Bid
    step: str
    owner: str
    url: str


@dataclass(frozen=True)
class Guide:
    tasks: tuple[Task, ...]
    waiting: tuple[Waiting, ...]
    later: int  # holds that belong to later steps, over all the bids
    nowhere: int  # inputs and holds of the current steps that no page clears

    def on(self, bid: Bid) -> Task | None:
        """The person's first task on one bid (the "Your next step" column)."""
        return next((t for t in self.tasks if t.bid.bid_id == bid.bid_id), None)

    @property
    def first(self) -> Task | None:
        return self.tasks[0] if self.tasks else None

    @property
    def next(self) -> tuple[Task, ...]:
        return self.tasks[1:SHOWN]

    @property
    def more(self) -> tuple[Task, ...]:
        return self.tasks[SHOWN:]


def _owned(owner: str, held: frozenset[str]) -> bool:
    """The owner text names a designation the person holds, or any User of the team."""
    names = {part.strip() for part in owner.split("/")}
    return bool(names & held) or ESTIMATOR in names or UNKNOWN in names


def _who(owner: str) -> str:
    return "Anyone on the bid team can do this" if owner in (UNKNOWN, ESTIMATOR) else ""


def late(bid: Bid, now: datetime) -> bool:
    """Past its due date and not submitted."""
    return bid.due_utc < now and bid.status != BidStatus.SUBMITTED.value


def _due(row: home.BidRow) -> str:
    return "submitted" if row.bid.status == BidStatus.SUBMITTED.value else row.countdown


def input_page(bid: Bid, entry: missing.MissingEntry) -> str:
    """The page that takes this input, or "" when BidSuite has none (bsbugs BS-042)."""
    key = entry.field_key.split(pricingterms.SEP)[0]
    if key == "bid_type":
        return navigation.bid_url(bid, "bid_type")
    if key in FACT_PARTS:
        return f"{navigation.bid_url(bid, navigation.FACTS_PAGE)}#{FACT_PARTS[key]}"
    if key in pricingterms.SPECS:
        return navigation.bid_url(bid, "bid_pricing_inputs")
    return entry.url


def _approvals(row: home.BidRow, user: User, now: datetime) -> list[Task]:
    """What waits in the person's Approvals inbox for this bid."""
    found, url = [], reverse("approvals")
    for item in home.waiting_items(row.bid, user):
        task = Task(row.bid, DECIDE, item.title, "", url, "Open approvals", _due(row),
                    late(row.bid, now))  # fmt: skip
        if item.kind != "step":
            why = f"The bid waits for your decision as {item.designation}."
            found.append(replace(task, why=why))
            continue
        number = int(item.ref)
        target = navigation.STEP_PAGES[number]
        found.append(
            replace(
                task,
                rank=ACCEPT,
                why=f"{STEP_WHY[number]} Accept it once its work is done.",
                work_url=navigation.bid_url(row.bid, target),
                work_label=f"Work on it first: {navigation.label(target)}",
            )
        )
    return found


def _inputs(row: home.BidRow, held: frozenset[str], now: datetime) -> tuple[list[Task], int]:
    """Missing inputs that stop the current or next step and are the person's to enter: one
    task per page that takes them, and the count of those no page takes."""
    pages: dict[str, list[missing.MissingEntry]] = {}
    for entry in row.material:
        if entry.blocks_now and _owned(entry.owner, held):
            pages.setdefault(input_page(row.bid, entry), []).append(entry)
    nowhere = len(pages.pop("", []))
    found = []
    for url, needed in pages.items():
        names = ", ".join(m.label for m in needed[:3]) + (" and more" if len(needed) > 3 else "")
        one = len(needed) == 1
        title = f"Enter {names}" if one else f"Enter {len(needed)} missing inputs: {names}"
        if needed[0].field_key == "bid_type":
            title = "Confirm the bid type"
        why = f"{needed[0].step_words} cannot be finished without {'it' if one else 'them'}."
        found.append(Task(row.bid, ENTER, title, why, url, "Open the page", _due(row),
                          late(row.bid, now), _who(needed[0].owner)))  # fmt: skip
    return found, nowhere


def _holds(row: home.BidRow, held: frozenset[str], now: datetime) -> tuple[list[Task], int, int]:
    """One task per page that clears holds of the current step, the count of later ones, and
    the count of those no page clears."""
    places: dict[str, tuple[navigation.HoldPlace, list[evaluation.HoldReason]]] = {}
    later = nowhere = 0
    for hold in row.holds:
        place = navigation.hold_place(row.bid, hold)
        if row.step_number is None or place.step > row.step_number:
            later += 1
        elif not hold.link.startswith("#step-") and _owned(hold.owner, held):
            if place.target.startswith("#"):
                nowhere += 1
            else:
                places.setdefault(place.url, (place, []))[1].append(hold)
    found = []
    for place, holds in places.values():
        name = holds[0].text.split(" ", 1)[1]  # the gate's words, without its number
        title = (
            f"Clear {len(holds)} holds on {place.label}"
            if len(holds) > 1
            else f"Clear a hold: {name}"
        )
        found.append(
            Task(row.bid, CLEAR, title, _short(holds[0].clears),
                 place.url, "Open the page", _due(row), late(row.bid, now),
                 _who(holds[0].owner))
        )  # fmt: skip
    return found, later, nowhere


def _start(row: home.BidRow, user: User, now: datetime) -> list[Task]:
    """The next step the person can start: their own, or any on a bid they created."""
    if row.step_number is None:
        return []
    mine = navigation.my_steps(row.bid, user)
    for number, reason in steps.start_offers(row.bid, person_id(user)).items():
        if reason or number < row.step_number:
            continue
        if number in mine or row.bid.created_by_id == user.pk:
            name = StepDefinition.objects.values_list("name", flat=True).get(number=number)
            url = f"{reverse('bid_page', args=[row.bid.bid_id])}#step-{number}"
            return [Task(row.bid, START, f"Start step {number}: {name}", STEP_WHY[number], url,
                         "Go to the step", _due(row), late(row.bid, now))]  # fmt: skip
    return []


def bid_tasks(
    row: home.BidRow, user: User, held: frozenset[str], now: datetime
) -> tuple[list[Task], int, int]:
    """The person's tasks on one bid, in order; how many holds belong to later steps; and how
    many inputs and holds of the current step no page clears."""
    if late(row.bid, now) and not row.bid.is_practice:
        if row.bid.created_by_id != user.pk and Designation.BID_MANAGER.value not in held:
            return [], 0, 0
        why = (
            "Move the due date if the buyer extended it. If the bid was not sent, its Authorized "
            "Official withdraws it."
        )
        page = navigation.bid_url(row.bid, "bid_due_date")
        task = Task(row.bid, LATE, "Decide what happens to a bid past its due date", why, page,
                    "Move the due date", _due(row), True,
                    work_url=navigation.bid_url(row.bid, "bid_status"),
                    work_label="Submit or withdraw page")  # fmt: skip
        return [task], 0, 0
    holds, later, no_hold_page = _holds(row, held, now)
    inputs, no_input_page = _inputs(row, held, now)
    found = [*_approvals(row, user, now), *inputs, *holds, *_start(row, user, now)]
    return sorted(found, key=lambda t: t.rank), later, no_hold_page + no_input_page


def _short(text: str, limit: int = 160) -> str:
    text = text.strip()[:1].upper() + text.strip()[1:]
    cut = text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"
    return cut if cut.endswith((".", "…")) else f"{cut}."


def guide(user: User, rows: list[home.BidRow], now: datetime | None = None) -> Guide:
    """Every task of the person, most pressing first, and what waits for other people."""
    now = now or timezone.now()
    held = frozenset(d.value for d in DbRoleTable().designations_of(person_id(user)))
    ordered = sorted(
        rows,
        key=lambda r: (
            r.bid.is_practice,
            r.bid.status == BidStatus.SUBMITTED.value,
            r.bid.due_utc < now,
            r.bid.due_utc,
            r.bid.bid_no,
        ),
    )
    tasks: list[Task] = []
    waiting: list[Waiting] = []
    later = nowhere = 0
    for row in ordered:
        found, after, stuck = bid_tasks(row, user, held, now)
        later += after
        nowhere += stuck
        tasks += found
        if not found and row.step_number is not None:
            state = steps.states(row.bid).get(row.step_number, StepState.NOT_STARTED.value)
            owner = (
                "the Bid Manager to decide on its due date"
                if late(row.bid, now)
                else ("the bid team to start it" if state in steps.STARTABLE else row.step_owner)
            )
            url = reverse("bid_page", args=[row.bid.bid_id])
            waiting.append(Waiting(row.bid, row.step, owner, f"{url}#step-{row.step_number}"))
    return Guide(tuple(tasks), tuple(waiting), later, nowhere)
