"""The AI evaluation kit run (design 10.7; block B69b2): manage.py ai_eval grades one connector
on the SYNTHETIC SAMPLE drawings S01 to S10 (app.ai.evaldrawings) and stores the graded
Markdown and JSON report (app.exports.evalreport) in the Documents area (4C) of the kit's own
SAMPLE evaluation bid.

- Only an active Administrator runs it (10.7). The kit opens only the bid recorded in
  ai_eval_bid (EvaluationBid), which it created itself; it never opens another bid and never
  reads a real drawing.
- Every call goes through the normal gateway (tasks.gateway()) inside a recorded
  AiTaskStart, so the 5.5 data gate, the budgets (10.5) and ai_call_log apply as for any task.
  With no gateway factory the kit stops with "AI is not available" before it creates anything.
- Answers are graded (app.ai.evalgrade) and never enter the Review panel: no AiReviewRow is
  written, nothing is accepted and no record of the bid changes except its Documents.

TODO(design): start_bid() takes only a User as the starter, and 10.7 does not say who starts
the SAMPLE evaluation bid: the kit creates it itself (bid number SAMPLE-AI-EVAL, Commercial,
no categories, no team, the first active business unit, due one year after it is created).
B82b1: the kit's bid is created as a practice bid (bid.is_practice, 6.3, 11.2a), so it is
marked PRACTICE on its pages and files; ai_eval_bid still records which bid the kit owns.
TODO(design): TKO-03 and TKO-04 normally read the accepted legend rows and the package's
takeoff lines; the kit accepts nothing, so it fills those slots from the sample's key (its
symbol list) and one SAMPLE package, with no lines or answers.
TODO(design): a gate or budget refusal stops the run (later calls are reported as not run);
any other failed call is reported and its items graded wrong.
B162 (BS-090): the evaluation bid passes the same data gate as any bid (5.5), so a Compliance
Officer approves its data handling once. The kit's bid has no other team, so every active
Compliance Officer joins it as a plain member and can open the page; until the approval stands
for the connector being graded the kit stops before the first call and says what to do.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, timedelta
from typing import Any

from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from pydantic import BaseModel

from app.ai import dataapproval, evalgrade, tasks, tkotasks
from app.ai.chat import CHAT_01
from app.ai.contracts import (
    AiGateway,
    AiInput,
    AiTask,
    BudgetExceeded,
    Connector,
    DataGateError,
    MissingGateInputs,
    TaskFailed,
)
from app.ai.evaldrawings import QUESTIONS, SAMPLES, Question, Sample, Symbol, drawing
from app.ai.models import CURRENT_START, AiConnector, AiTaskStart, EvaluationBid, StartedBy
from app.ai.tkocount import TASK_TKO03, _png_size
from app.ai.tkoscan import TASK_TKO04
from app.ai.transport import ProviderError
from app.core.access import person_id
from app.core.audit import audit_context
from app.core.companysettings import business_units
from app.core.contracts import Designation, Role
from app.core.models import BidFile, DesignationGrant, User
from app.estimating.contracts import BidRole, BidType, ProcurementPhase
from app.estimating.models import Bid, BidTeamMember
from app.estimating.outputs import _store
from app.estimating.rawdata import banner
from app.exports.evalreport import EvalReport, Failure, Graded, as_json, markdown
from app.takeoff import checklist
from app.takeoff.models import Sheet
from app.takeoff.register import register_file

BID_NO = "SAMPLE-AI-EVAL"
NOT_AVAILABLE = "AI is not available: no AI gateway is set up on this install"
PACKAGE = {
    "prefix": "SAMPLE-MECH",
    "scope": "SAMPLE mechanical, plumbing and fire protection work shown on the sheet",
    "inclusions": "",
    "exclusions": "",
}
STOPPING = (DataGateError, BudgetExceeded)
REPORTED = (TaskFailed, MissingGateInputs, ProviderError, tasks.StartRefused)


class KitRefused(Exception):
    """The kit did not run; the message says why in plain words."""


@dataclass(frozen=True)
class KitResult:
    report: EvalReport
    markdown: BidFile
    json: BidFile


def administrator(username: str) -> User:
    user = User.objects.filter(username=username).first()
    if user is None or not user.is_active or user.role != Role.ADMINISTRATOR:
        raise KitRefused("Only an active Administrator can run the AI evaluation kit (10.7)")
    return user


def connector(name: str) -> Connector:
    row = AiConnector.objects.filter(name=name, enabled=True).first()
    if row is None:
        raise KitRefused(f"No enabled AI connector is named {name!r}")
    return row.as_connector()


def samples(only: tuple[str, ...]) -> tuple[Sample, ...]:
    known = {s.sample_id for s in SAMPLES}
    unknown = [o for o in only if o not in known]
    if unknown:
        raise KitRefused(f"Unknown sample {', '.join(unknown)}: choose from S01 to S10")
    return tuple(s for s in SAMPLES if not only or s.sample_id in only)


def evaluation_bid(user: User) -> Bid:
    """The kit's own SAMPLE bid, created on the first run and reused after."""
    recorded = EvaluationBid.objects.select_related("bid").first()
    if recorded is not None:
        return recorded.bid
    if Bid.objects.filter(bid_no=BID_NO).exists():
        raise KitRefused(f"Bid {BID_NO} exists but was not created by the kit: it is not opened")
    units = business_units()
    if not units:
        raise KitRefused("Add a business unit in company settings before running the kit")
    with transaction.atomic(), audit_context(person=person_id(user), source="user"):
        bid = Bid.objects.create(
            bid_no=BID_NO, project_id=BID_NO, name="SAMPLE AI evaluation bid (10.7)",
            location="SAMPLE", owner_agency="SAMPLE", business_unit_id=units[0].unit_id,
            procurement_phase=ProcurementPhase.RFQ.value, price_required_this_phase=False,
            due_utc=timezone.now() + timedelta(days=365), due_tz="UTC",
            role=BidRole.PRIME.value, derived_bid_type=BidType.COMMERCIAL.value,
            bid_type=BidType.COMMERCIAL.value, is_practice=True, created_by=user,
        )  # fmt: skip
        EvaluationBid.objects.create(bid=bid, created_by=user)
    return bid


def _opened(bid: Bid) -> Bid:
    """Every bid the kit touches passes here: only the recorded evaluation bid (AT-T23)."""
    if not EvaluationBid.objects.filter(bid=bid).exists():
        raise KitRefused(f"{bid} is not the kit's SAMPLE evaluation bid: it is not opened")
    return bid


def _sheet(bid: Bid, s: Sample, user: User) -> Sheet:
    """The sample's drawing, stored in the bid's Documents and registered once."""
    name = f"SAMPLE_{s.sample_id}.pdf"
    row = BidFile.objects.filter(bid_ref=str(bid.bid_id), name=name, superseded=False).first()
    found = Sheet.objects.filter(bid_file=row).first() if row else None
    if found is not None:
        return found
    with transaction.atomic():
        return register_file(bid, _store(bid, name, drawing(s), user), user)[0]


def approval_needed(bid: Bid, conn: Connector, by: User) -> str:
    """What a person must do before the kit can call conn (5.5), else ""."""
    officers = User.objects.filter(
        pk__in=DesignationGrant.objects.filter(
            designation=Designation.COMPLIANCE_OFFICER.value, revoked_at__isnull=True
        ).values("user"), is_active=True,
    )  # fmt: skip
    for officer in officers.exclude(pk__in=bid.team.values("user_id")):
        BidTeamMember.objects.create(bid=bid, user=officer, created_by=by)
    chosen = dataapproval.connector(bid)
    if chosen is not None and chosen.connector_id == conn.connector_id:
        if dataapproval.decision(bid).allowed:
            return ""
    page = reverse("bid_data_handling", args=[bid.bid_id])
    return (
        f"Nothing was graded. A Compliance Officer first opens {page} on this BidSuite, chooses "
        f"the connector {conn.name}, saves the ticks and approves the data handling of the "
        f"SAMPLE bid {BID_NO}. Then run this again."
    )


@dataclass
class _Run:
    bid: Bid
    user: User
    gateway: AiGateway
    conn: Connector
    calls: int = 0
    stopped: str = ""
    failures: list[Failure] = dataclasses.field(default_factory=list)

    def call(self, label: str, task: AiTask, ai_input: AiInput) -> Mapping[str, Any] | None:
        """One recorded start and one gateway call; the payload as JSON data, else None."""
        if self.stopped:
            self.failures.append(Failure(label, task.task_id, f"Not run: {self.stopped}"))
            return None
        self.calls += 1
        start = AiTaskStart.objects.create(
            task_id=task.task_id, bid=self.bid, user=self.user, how=StartedBy.BUTTON
        )
        bid = self.bid if task.needs_bid else None
        token = CURRENT_START.set(start.pk)
        try:
            proposal = self.gateway.run(task, bid, ai_input, self.user, self.conn)
        except (*STOPPING, *REPORTED) as error:
            if isinstance(error, STOPPING):
                self.stopped = str(error)
            self.failures.append(Failure(label, task.task_id, str(error)))
            return None
        finally:
            CURRENT_START.reset(token)
        payload: BaseModel = proposal.payload
        return payload.model_dump(mode="json")


def _symbols(s: Sample, sheet: Sheet) -> list[dict[str, str]]:
    return [{"tag": y.tag, "description": y.description, "kind": "Legend",
             "from_sheet": str(sheet)} for y in s.symbols]  # fmt: skip


def _count(run: _Run, s: Sample, sheet: Sheet, y: Symbol) -> list[Graded]:
    slots: dict[str, object] = {"sheet": tkotasks._entry(sheet), "legends": _symbols(s, sheet),
                                "symbol": {"tag": y.tag, "description": y.description}}  # fmt: skip
    built = tkotasks._input(run.bid, [sheet], slots)
    width, height = _png_size(built.images[0])
    image = {"width_px": width, "height_px": height, "origin": "top-left",
             "pixels_per_inch": 72 * tkotasks.IMAGE_SCALE}  # fmt: skip
    built = dataclasses.replace(built, slots={**built.slots, "image": image})
    payload = run.call(s.sample_id, TASK_TKO03, built) or {}
    rows = list(payload.get("counts", []))
    row = next((r for r in rows if r.get("tag") == y.tag), rows[0] if rows else None)
    return evalgrade.tko03(s, y, row, tkotasks.IMAGE_SCALE)


def _sample(run: _Run, s: Sample, tko04: bool) -> list[Graded]:
    sheet = _sheet(run.bid, s, run.user)
    entry = tkotasks._entry(sheet)
    one = tkotasks._input(run.bid, [sheet], {"sheets": [entry]})
    read = run.call(s.sample_id, tkotasks.TASK_TKO01, one) or {}
    graded = evalgrade.tko01(s, (read.get("sheets") or [None])[0])
    two = tkotasks._input(
        run.bid, [sheet], {"sheet": entry, "recorded": tkotasks._recorded(run.bid)}
    )
    graded += evalgrade.tko02(s, run.call(s.sample_id, tkotasks.TASK_TKO02, two))
    for y in s.symbols:
        graded += _count(run, s, sheet, y)
    if tko04 and s.easy:
        slots: dict[str, object] = {
            "package": PACKAGE, "sheets": [entry], "notes": [], "lines": [], "answers": [],
            "categories": [{"code": c.code, "label": c.label, "hint": c.hint or ""}
                           for c in checklist.categories()],
        }  # fmt: skip
        found = run.call(s.sample_id, TASK_TKO04, tkotasks._input(run.bid, [sheet], slots))
        graded += evalgrade.tko04(s, found)
    return graded


def _ask(run: _Run, q: Question) -> Graded:
    slots: dict[str, object] = {"question": q.text, "history": [], "bid_summary": None}
    answer = run.call("Ask AI", CHAT_01, AiInput(slots=slots))
    return evalgrade.chat(q, None if answer is None else str(answer.get("answer", "")))


def run(
    connector_name: str,
    username: str,
    *,
    only: tuple[str, ...] = (),
    tko04: bool = True,
    chat: bool = True,
) -> KitResult:
    """10.7: grade the connector on the SAMPLE drawings and store the report (AT-T23)."""
    user = administrator(username)
    conn = connector(connector_name)
    chosen = samples(only)
    try:
        gateway = tasks.gateway()
    except tasks.StartRefused:
        raise KitRefused(NOT_AVAILABLE) from None
    with audit_context(person=person_id(user), source="user"):
        bid = _opened(evaluation_bid(user))
        if isinstance(getattr(gateway, "gate", None), dataapproval.DbDataGate):
            todo = approval_needed(bid, conn, user)
            if todo:
                raise KitRefused(todo)
        started = timezone.now().astimezone(UTC)
        state = _Run(bid, user, gateway, conn)
        graded: list[Graded] = []
        for s in chosen:
            graded += _sample(state, s, tko04)
        if chat:
            graded += [_ask(state, q) for q in QUESTIONS]
        finished = timezone.now().astimezone(UTC)
        narrowed = ((f"--only {','.join(only)}",) if only else ()) + (
            ("--no-tko04",) if not tko04 else ()
        ) + (("--no-chat",) if not chat else ())  # fmt: skip
        report = EvalReport(
            connector=conn.name, service=conn.service.value, model=conn.model,
            started=started.isoformat(timespec="seconds"),
            finished=finished.isoformat(timespec="seconds"), calls=state.calls,
            graded=tuple(graded), failures=tuple(state.failures), banner=banner(bid),
            narrowed=narrowed,
        )  # fmt: skip
        stem = f"SAMPLE_AI_Evaluation_{started:%Y%m%dT%H%M%SZ}"
        with transaction.atomic():
            md = _store(bid, f"{stem}.md", markdown(report).encode(), user)
            js = _store(bid, f"{stem}.json", as_json(report), user)
    return KitResult(report, md, js)
