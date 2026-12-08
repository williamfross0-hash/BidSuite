"""AI task SVC-01, service-quote requirements and flowdowns (design 7.11 step 2, 9.6, 10.2a;
block B33b).

SVC-01 extracts the customer's quality clauses, cleanliness and test requirements,
packaging, certification and FAI requirements into T1 rows with page citations. It runs
only through tasks.start_task (B28b) on a bid with a service-quote header (B33a). An accepted
row is written to T1, Not verified, through the grid engine (as EST-05), linked to the
quote's SVC- lines it names; a row naming a deliverable (CoC, Test Report, FAI, CDRL) adds it
to column W of each of those lines, where the estimator prices it in column X (9.6, 7.4b
T5-S). Nothing is priced, totalled or set Applicable by the task.

TODO(design): 7.11 names no step or acceptor for SVC-01 (7.8 lists only EST tasks): step 2
and the Bid Coordinator, as EST-05 (the T1 task); the estimator prices the deliverables.
TODO(design): 7.11 / 7.8 name no event that offers SVC-01: it starts from its button only.
TODO(design): no block extracts text from bid files yet (B29a): TEXT_SOURCES["rfq"] gives
None, so the rfq gate slot stops the call in production until the extraction block fills it.
TODO(design): 9.6 "Customer quality flowdowns ... extracted into Flowdowns" is the
Purchasing Flowdowns sheet (Section 9, not built): the clauses stay T1 rows here.
TODO(design): 7.8 gives no max_category per task: the highest; the 5.5 gate and the
connector's CUI/ITAR mark decide (as B29a).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from app.ai import tasks
from app.ai.contracts import CATEGORY_ORDER, UNKNOWN_SLOT, AiInput, AiTask
from app.ai.esttasks import COORDINATOR, _bid, _categories, _files, _register, _save
from app.ai.esttemplates import ASSET, SVC_01
from app.ai.schemas.servicequote import ServiceReqOut
from app.estimating.models import ComplianceReq
from app.rules.tracked import Tracked
from app.servicequote import deliverables
from app.servicequote.contracts import Deliverable, LineRefused, QuoteRefused
from app.servicequote.lines import lines, quote_of, tracked

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TASK_SVC01 = AiTask("SVC-01", SVC_01.template_id, ASSET, ServiceReqOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {SVC_01.template_id: SVC_01}

# Text extracted from the customer's RFQ / PO files; None = not available (Unknown).
TEXT_SOURCES: dict[str, Callable[[Bid], object]] = {"rfq": lambda bid: None}

# T5-S columns sent for each line (7.4b); blank text is sent as Unknown (4D.7 2).
LINE_TEXTS = ("part", "part_number", "material", "process", "test_type", "customer_spec",
              "cleanliness_requirement", "test_medium", "shop_field", "documentation")  # fmt: skip
LINE_VALUES = ("quantity", "test_pressure")


def _text(value: str) -> object:
    return value or dict(UNKNOWN_SLOT)


def _tracked(value: Tracked) -> object:
    if value.value is None:
        return dict(UNKNOWN_SLOT)
    return {"value": str(value.value), "marker": value.marker.value or None}


def input_svc01(bid: Bid) -> AiInput:
    try:
        quote = quote_of(bid)
    except QuoteRefused:
        raise tasks.StartRefused("SVC-01 runs on a service quote: this bid has none") from None
    files = _files(bid)
    header = {
        "customer": _text(quote.customer),
        "rfq_po_ref": _text(quote.rfq_po_ref),
        "po_terms": _text(quote.po_terms),
        "strategy": _text(quote.strategy or ""),
    }
    sent = [
        {"item_id": line.item_id}
        | {n: _text(getattr(line, n)) for n in LINE_TEXTS}
        | {n: _tracked(tracked(line, n)) for n in LINE_VALUES}
        for line in lines(bid)
    ]
    existing = ComplianceReq.objects.filter(bid=bid).order_by("req_id")
    slots = {
        "bid": _bid(bid),
        "quote": header,
        "register": _register(bid),
        "rfq": TEXT_SOURCES["rfq"](bid),
        "lines": sent,
        "existing": [{"req_id": r.req_id, "source_doc_id": r.source_doc_id} for r in existing],
    }
    file_ids = tuple(str(f.file_id) for f in files)
    return AiInput(slots=slots, categories=_categories(bid, files), file_ids=file_ids)


def _check(bid: Bid, row: Mapping[str, Any]) -> tuple[list[str], Deliverable | None]:
    cites = row.get("citations") or []
    if not any(c.get("page") is not None for c in cites):
        raise tasks.DecisionRefused("7.11 step 2: a requirement needs a page citation")
    item_ids = list(row.get("item_ids") or [])
    known = {line.item_id for line in lines(bid)}
    strangers = [i for i in item_ids if i not in known]
    if strangers:
        raise tasks.DecisionRefused(f"Not a line of this quote: {', '.join(strangers)}")
    wanted = row.get("deliverable") or ""
    if not wanted:
        return item_ids, None
    if wanted not in {d.value for d in Deliverable}:
        names = ", ".join(d.value for d in Deliverable)
        raise tasks.DecisionRefused(f"Deliverable must be one of {names}")
    if not item_ids:
        raise tasks.DecisionRefused("A deliverable needs the quote lines it applies to")
    return item_ids, Deliverable(wanted)


def write_svc01(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted SVC-01 row becomes a T1 row, Not verified, linked to its SVC- lines; its
    deliverable, if any, is added to column W of each linked line (9.6)."""
    item_ids, deliverable = _check(bid, row)
    skip = ("citations", "item_ids", "deliverable")
    data = {k: v for k, v in row.items() if k not in skip}
    if item_ids:
        data["item_links"] = ", ".join(item_ids)
    _save("compliance", bid, user, {**data, "applicability": "Not verified"})
    if deliverable is None:
        return
    for item_id in item_ids:
        try:
            deliverables.add_deliverable(bid, item_id, deliverable, by=user)
        except LineRefused as exc:
            raise tasks.DecisionRefused(f"The T5-S line refused it: {exc}") from None


SPEC = tasks.TaskSpec(
    TASK_SVC01,
    "Extract service-quote requirements and flowdowns",
    (2,),
    (COORDINATOR,),
    "requirements",
    input_svc01,
)


def load() -> None:
    """Called from apps.py: registers SVC-01 and its record writer."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_SVC01.task_id] = write_svc01
