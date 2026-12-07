"""AI tasks EST-02 Missing inputs, EST-03 Bid/no-bid draft and EST-04 Route (design 7.8 rows
EST-02 to EST-04 and the EST-04 extension, 4D.7, 4D.4 A, 10.2a; block B29b).

Each task registers its TaskSpec (B28b) and runs only through tasks.start_task; its input is
built from the bid's records (10.2a "Filling the template").

- EST-02 merges the registry gaps (B57c panel), the other AI tasks' missing_inputs (their
  ai_call_log answers on this bid) and the T1 requirements into one prioritized list
  (4D.7 4). The Bid Manager's accepted lines join the Missing Inputs panel
  (missing.register_entries).
- EST-03 drafts reasons to bid, hold or decline from eligibility, capacity and the T3
  calendar. The Bid Manager decides bid or no bid at step 1; nothing is written.
- EST-04 proposes routing facts with page citations. The Contracts Lead's accepted rows
  are written to bid_routing through bids.set_routing_fact; the bid type and the size
  standard are proposals only (confirm_bid_type; the company size status row).

TODO(design): 7.8 EST-02 / 4D.7 4: no stored missing-input record exists; the accepted
Review rows are the record. They carry "No default" (4D.7 1 forbids a typical value) and do
not block a step; how a non-registry line is closed once answered is not stated.
TODO(design): 7.8 EST-03 "Reasons to bid / hold / decline": no record holds them; they stay
as accepted Review rows (tasks.accepted_rows(bid, "EST-03")), no writer.
TODO(design): 7.8 EST-03 "capacity": read as the company bonding capacity (4B B.3); no
workforce or backlog capacity record exists.
TODO(design): 4D.4 A EST-04 "proposes the bid type" and "size_standard": accepting those rows
writes nothing; the Contracts Lead confirms the bid type on its own control, and the size
standard is copied from the company row for the NAICS code at the bid version.
TODO(design): 7.8 gives no max_category per task: the highest, as B29a; the 5.5 gate decides.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Any
from uuid import UUID

from django.db import models
from django.utils import timezone

from app.ai import esttasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask
from app.ai.esttemplates import EST_02, EST_03, EST_04, STEP1_ASSET
from app.ai.models import AiCallLog, CallOutcome
from app.ai.schemas.estimating import REVIEW_ONLY, BidNoBidOut, MissingOut, RouteOut
from app.core.certifications import certifications
from app.core.licences import licences, registration_in_effect
from app.core.markupbonding import bonding_in_effect
from app.estimating import missing
from app.estimating.bids import ROUTING_FACTS, RoutingRefused, set_routing_fact
from app.estimating.models import BidRouting, CalendarEvent, ComplianceReq, StepDefinition
from app.estimating.typedsnapshots import company_size_status
from app.rules.tracked import Tracked, TrackedDate

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

MANAGER = "Bid Manager"
CONTRACTS_LEAD = "Contracts Lead"
TASK_02 = AiTask("EST-02", EST_02.template_id, STEP1_ASSET, MissingOut, False, CATEGORY_ORDER[-1])
TASK_03 = AiTask("EST-03", EST_03.template_id, STEP1_ASSET, BidNoBidOut, False, CATEGORY_ORDER[-1])
TASK_04 = AiTask("EST-04", EST_04.template_id, STEP1_ASSET, RouteOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {t.template_id: t for t in (EST_02, EST_03, EST_04)}
_SKIP = frozenset({"version", "evidence"})  # model rows and evidence files are not sent


def _plain(node: object) -> object:
    """Company records as JSON: Unknown stays {"value": null, "marker": ...}, never 0."""
    if isinstance(node, Tracked | TrackedDate):
        value = node.value
        text = (
            None
            if value is None
            else (value.isoformat() if isinstance(value, date) else str(value))
        )
        return {"value": text, "marker": node.marker.value}
    if dataclasses.is_dataclass(node) and not isinstance(node, type):
        out: dict[str, object] = {
            f.name: _plain(getattr(node, f.name))
            for f in dataclasses.fields(node)
            if f.name not in _SKIP
        }
        if "evidence" in {f.name for f in dataclasses.fields(node)}:
            out["evidence_on_file"] = getattr(node, "evidence") is not None  # noqa: B009
        return out
    if isinstance(node, Enum):
        return node.value
    if isinstance(node, date):
        return node.isoformat()
    if isinstance(node, UUID | Decimal):
        return str(node)
    if isinstance(node, list | tuple):
        return [_plain(x) for x in node]
    if isinstance(node, models.Model):
        return str(node.pk)
    return node


def _base(bid: Bid) -> tuple[dict[str, object], frozenset[Any], tuple[str, ...]]:
    files = esttasks._files(bid)
    categories = esttasks._categories(bid, files)
    record = esttasks._bid(bid)
    routing = BidRouting.objects.filter(bid=bid).first()
    for name in ("funding_source", *sorted(ROUTING_FACTS - set(record))):
        record[name] = (getattr(routing, name, "") or None) if routing else None  # "" = Unknown
    return record, categories, tuple(str(f.file_id) for f in files)


def _ai_missing(bid: Bid) -> list[object]:
    """The missing_inputs of the other tasks' answers on this bid (4D.7 4)."""
    out: list[object] = []
    logs = AiCallLog.objects.filter(bid=bid, outcome=CallOutcome.OK).exclude(task_id="EST-02")
    for log in logs.order_by("at", "pk"):
        try:
            answer = json.loads(log.output)
        except ValueError:
            continue  # not kept as text (hash-only tasks)
        for item in answer.get("missing_inputs", []) if isinstance(answer, dict) else []:
            out.append({"task": log.task_id, **item} if isinstance(item, dict) else item)
    return out


def input_02(bid: Bid) -> AiInput:
    record, categories, file_ids = _base(bid)
    gaps = [
        {
            "field_key": e.field_key,
            "label": e.label,
            "marker": e.marker,
            "owner": e.owner,
            "step": e.step,
            "why": e.why,
        }  # fmt: skip
        for e in missing.missing_inputs(bid)
    ]
    reqs = ComplianceReq.objects.filter(bid=bid).order_by("req_id")
    slots = {
        "bid": record,
        "register": esttasks._register(bid),
        "gaps": gaps,
        "ai_missing": _ai_missing(bid),
        "requirements": [
            {
                "req_id": r.req_id,
                "source_doc_id": r.source_doc_id,
                "section_page_clause": r.section_page_clause,
                "obligation": r.obligation,
            }  # fmt: skip
            for r in reqs
        ],
    }
    return AiInput(slots=slots, categories=categories, file_ids=file_ids)


def input_03(bid: Bid) -> AiInput:
    record, categories, file_ids = _base(bid)
    day = timezone.localdate()
    size = company_size_status(bid, day)
    eligibility = {
        "licences": _plain(licences(day)),
        "certifications": _plain(certifications(day)),
        "registration": _plain(registration_in_effect(bid.business_unit_id, day)),
        "size_status": None if size is None else _plain(size),  # None = NAICS Unknown
    }
    events = CalendarEvent.objects.filter(bid=bid).order_by("due_date", "event_id")
    calendar = [
        {
            "event_id": e.event_id,
            "event": e.event,
            "due_date": _plain(e.due_date),
            "due_time": None if e.due_time is None else e.due_time.isoformat(),
            "due_tz": e.due_tz,
        }  # fmt: skip
        for e in events
    ]
    slots = {
        "bid": record,
        "eligibility": eligibility,
        "capacity": _plain(bonding_in_effect(day)),
        "calendar": calendar,
    }
    return AiInput(slots=slots, categories=categories, file_ids=file_ids)


def input_04(bid: Bid) -> AiInput:
    record, categories, file_ids = _base(bid)
    slots = {
        "bid": record,
        "register": esttasks._register(bid),
        "solicitation": esttasks.TEXT_SOURCES["solicitation"](bid),
    }
    return AiInput(slots=slots, categories=categories, file_ids=file_ids)


def _cites(row: Mapping[str, Any]) -> str:
    parts = []
    for c in row.get("citations") or []:
        where = c.get("document_id") or c.get("record") or ""
        parts.append(f"{where} p.{c['page']}" if c.get("page") is not None else where)
    return "; ".join(p for p in parts if p)


def missing_entries(bid: Bid) -> Iterable[missing.MissingEntry]:
    """The Bid Manager's accepted EST-02 lines, in priority order, one per field key."""
    names = dict(StepDefinition.objects.values_list("number", "name"))
    seen: set[str] = set()
    for row in tasks.accepted_rows(bid, TASK_02.task_id):
        key = row["field_key"]
        if key in seen:
            continue
        seen.add(key)
        step = row.get("step")
        cite = "; ".join(x for x in (row.get("document_hint", ""), _cites(row)) if x)
        yield missing.MissingEntry(
            label=row["label"],
            field_key=key,
            marker=missing.UNKNOWN,
            owner=row.get("owner") or missing.UNKNOWN,
            step=step,
            step_name=names.get(step, "") if step is not None else "",
            blocks=False,
            blocks_now=False,
            due=None,
            materiality=missing.UNKNOWN,
            why=row["why_needed"],
            cite=cite or "EST-02 (4D.7 4)",
            default="No default",
        )


def write_04(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted EST-04 row sets its routing fact; bid type and size standard write nothing."""
    if row["field"] in REVIEW_ONLY:
        return
    cites = _cites(row)
    if not cites:
        raise tasks.DecisionRefused("A routing answer needs a page citation (7.8 EST-04)")
    try:
        set_routing_fact(
            bid, row["field"], row["value"], by=str(user.pk), source_ref=f"EST-04: {cites}"
        )
    except RoutingRefused as error:
        raise tasks.DecisionRefused(f"The routing refused it: {error}") from None


SPECS = (
    tasks.TaskSpec(TASK_02, "List the missing inputs", (1,), (MANAGER,), "inputs", input_02),
    tasks.TaskSpec(TASK_03, "Draft the bid/no-bid reasons", (1,), (MANAGER,), "reasons", input_03),
    tasks.TaskSpec(
        TASK_04, "Route the solicitation", (1, 2), (CONTRACTS_LEAD,), "answers", input_04
    ),
)


def load() -> None:
    """Called from apps.py: registers the three tasks, EST-04's writer and the EST-02 lines."""
    for spec in SPECS:
        tasks.register(spec)
    tasks.WRITERS[TASK_04.task_id] = write_04
    missing.register_entries("EST-02", missing_entries)
