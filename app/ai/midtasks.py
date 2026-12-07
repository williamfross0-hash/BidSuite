"""AI tasks EST-06 Legal screen, EST-07 Scope map and EST-08 Quote extract (design 7.8 rows
EST-06 to EST-08, 10.2a; block B30a).

Each task registers its TaskSpec (B28b), runs only through tasks.start_task (or an accepted
offer) and writes its own record through tasks.WRITERS when a person accepts a row:

- EST-06 (Contracts Lead, step 3): an accepted screen becomes a 4D.4 D regulatory_check row
  (regulatory.add_check). It stays Not verified until the Contracts Lead verifies it on
  official sources (regulatory.verify); G-6 still holds on it.
- EST-07 (Estimator, step 4): an accepted mapping sets the T5 line's Bid Item/CLIN through
  the T5 grid; an unmapped item (blank bid item) writes nothing.
- EST-08 (Estimator, step 5): offered when a T2 document of type "Quote" is added (never run
  by itself); one quote per call, naming its one supplier (5.5). An accepted row becomes a
  T7 quote_level row with that quote's file as the original; never a selection, a selection
  reason or an adjustment.

No task sets an approval, a status or a bid price; nothing here totals anything (10.4 3).

TODO(design): 7.8 EST-06 "triggers" is not defined: read as the bid type, the 4D.4 A
routing facts (funding, defense buyer, DFARS clauses, set-aside, subcontracting plan) and the
bid's information categories.
TODO(design): 7.8 EST-07 names no record for "Item -> bid item/CLIN mapping": T5 Bid
Item/CLIN; "takeoff items" are the T5 lines until the takeoff register exists (Section 8).
An item with no T5 line is refused; unmapped items stay accepted Review rows.
TODO(design): 7.8 "a newly uploaded quote offers EST-08": no file marks itself a quote; a T2
row whose Document Type is "Quote" (any case) offers it. The quote text has no extraction
yet (B29a), so the gate slot stays Unknown and the call stops (MissingGateInputs).
TODO(design): 7.8 "no task can set ... a price used in the bid": EST-08's original quote
amount is read as a copy of the supplier's document (T7 K), not a bid price; selection and
leveling stay with the Estimator. An amount without a citation is refused when accepted.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from app.ai import esttasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask
from app.ai.esttemplates import ASSET, EST_06, EST_07, EST_08
from app.ai.models import CURRENT_START, AiTaskStart
from app.ai.schemas.estimating import QuoteOut, ScopeMapOut, ScreenOut
from app.estimating import regulatory
from app.estimating.grids import GRIDS, GridInputError, raw, save_row
from app.estimating.models import (
    BidRouting,
    ComplianceReq,
    Document,
    EstimateLine,
    QuoteLevel,
    RegulatoryCheck,
)
from app.estimating.reconcile import lines
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

CONTRACTS_LEAD = "Contracts Lead"
ESTIMATOR = "Estimator"
QUOTE_TYPE = "quote"  # T2 Document Type that offers EST-08 (casefolded)
TASK_06 = AiTask("EST-06", EST_06.template_id, ASSET, ScreenOut, False, CATEGORY_ORDER[-1])
TASK_07 = AiTask("EST-07", EST_07.template_id, ASSET, ScopeMapOut, False, CATEGORY_ORDER[-1])
TASK_08 = AiTask("EST-08", EST_08.template_id, ASSET, QuoteOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {t.template_id: t for t in (EST_06, EST_07, EST_08)}
TRIGGER_FACTS = (
    "funding_source",
    "defense_buyer",
    "dfars_clauses",
    "set_aside_type",
    "subcontracting_plan_required",
)

# The quote file's text by page; None = not available (Unknown, the gate slot stops the call).
QUOTE_TEXT: dict[str, Callable[[Bid, Document], object]] = {"quote": lambda bid, doc: None}


def input_06(bid: Bid) -> AiInput:
    routing = BidRouting.objects.filter(bid=bid).first()
    categories = esttasks._categories(bid, [])
    triggers: dict[str, object] = {"bid_type": bid.bid_type}
    for name in TRIGGER_FACTS:
        value = getattr(routing, name, None) if routing else None
        triggers[name] = None if value in (None, "") else value  # "" = Unknown
    triggers["categories"] = sorted(c.value for c in categories)
    reqs = ComplianceReq.objects.filter(bid=bid).order_by("req_id")
    checks = RegulatoryCheck.objects.filter(bid=bid).order_by("pk")
    slots = {
        "bid": esttasks._bid(bid),
        "triggers": triggers,
        "requirements": [
            {
                "req_id": r.req_id,
                "source_doc_id": r.source_doc_id,
                "section_page_clause": r.section_page_clause,
                "obligation": r.obligation,
            }  # fmt: skip
            for r in reqs
        ],
        "existing": [
            {"subject_type": c.subject_type, "citation": c.citation, "req_id": c.req_id}
            for c in checks
        ],
    }
    return AiInput(slots=slots, categories=categories)


def input_07(bid: Bid) -> AiInput:
    items = EstimateLine.objects.filter(bid=bid).order_by("item_id")
    slots = {
        "bid": esttasks._bid(bid),
        "items": [
            {
                "item_id": e.item_id,
                "description": e.description,
                "unit": e.unit,
                "work_package": e.work_package,
                "bid_item": e.bid_item or None,  # "" = not mapped yet
            }  # fmt: skip
            for e in items
        ],
        "bid_form": [
            {"bid_line": b.bid_line, "bid_item": b.bid_item, "description": b.description}
            for b in lines(bid)
        ],
    }
    return AiInput(slots=slots, categories=esttasks._categories(bid, []))


def _offered_document(bid: Bid) -> Document | None:
    """The quote document of the offer this start accepted (None for a button start)."""
    start_pk = CURRENT_START.get()
    if start_pk is None:
        return None
    start = AiTaskStart.objects.filter(pk=start_pk).select_related("offer").first()
    source = start.offer.source if start and start.offer else ""
    prefix = f"document:{bid.bid_id}:"
    if not source.startswith(prefix):
        return None
    return Document.objects.filter(bid=bid, doc_id=source[len(prefix) :]).first()


def input_08(bid: Bid) -> AiInput:
    doc = _offered_document(bid)
    used = QuoteLevel.objects.filter(bid=bid).order_by("level_id")
    slots: dict[str, object] = {
        "bid": esttasks._bid(bid),
        "document": None,
        "quote": None,  # Unknown: the gate slot stops the call
        "packages": {
            "work_packages": sorted({q.work_package for q in used if q.work_package}),
            "level_ids": [q.level_id for q in used],
        },
    }
    if doc is None:
        return AiInput(slots=slots, categories=esttasks._categories(bid, []))
    supplier = doc.received_from or f"sender of {doc.doc_id} (Unknown)"
    slots["document"] = {
        "doc_id": doc.doc_id,
        "title": doc.title,
        "received_from": doc.received_from or None,
        "date_received": doc.date_received.isoformat(),
    }
    slots["quote"] = QUOTE_TEXT["quote"](bid, doc)
    files = [f for f in esttasks._files(bid) if f.pk == doc.attachment_id]
    categories = esttasks._categories(bid, files) | {InformationCategory.PROPRIETARY_QUOTES}
    return AiInput(
        slots=slots,
        categories=categories,
        file_ids=tuple(str(f.file_id) for f in files),
        supplier=supplier,
        quote_suppliers=(supplier,),
    )


def write_06(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted screen becomes a regulatory_check row, Not verified until verified."""
    try:
        regulatory.add_check(
            bid,
            row["subject_type"],
            row["citation"],
            by=user,
            req_id=row.get("req_id") or "",
            material=row.get("material") or "Unknown",
        )
    except GridInputError as error:
        raise tasks.DecisionRefused(f"The regulatory check refused it: {error}") from None


def write_07(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted mapping sets the T5 line's Bid Item/CLIN; an unmapped item writes nothing."""
    if not (row.get("bid_item") or "").strip():
        return
    line = EstimateLine.objects.filter(bid=bid, item_id=row["item_id"]).first()
    if line is None:
        raise tasks.DecisionRefused(f"No estimate (T5) line for item {row['item_id']}")
    grid = GRIDS["estimate"]
    data = {c.name: raw(line, c) for c in grid.columns if c.kind != "formula"}
    data["bid_item"] = row["bid_item"].strip()
    try:
        save_row(grid, bid, user, data, row=line)
    except GridInputError as error:
        raise tasks.DecisionRefused(
            f"The {grid.title} ({grid.template}) refused it: {error}"
        ) from None


def _amount(name: str, value: Mapping[str, Any]) -> str:
    """A TrackedOut as T7 grid text: blank = Unknown; an uncited number is refused (10.4 2)."""
    if value.get("value") is None:
        return ""
    if value.get("marker") == Marker.NOT_VERIFIED.value or not value.get("citations"):
        raise tasks.DecisionRefused(f"{name} needs a citation to the quote page, or leave it blank")
    return str(value["value"])


def write_08(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted quote row becomes a T7 quote_level row; its original file is the cited
    quote document's attachment. Selection and adjustments are left to the Estimator."""
    docs = {c.get("document_id") for c in row.get("citations") or []}
    for key in ("original_amount", "freight", "tax", "bond"):
        docs |= {c.get("document_id") for c in (row.get(key) or {}).get("citations") or []}
    quotes = [
        d
        for d in Document.objects.filter(bid=bid, doc_id__in=docs - {None, ""})
        if d.document_type.strip().casefold() == QUOTE_TYPE
    ]
    if len(quotes) != 1:
        raise tasks.DecisionRefused("Cite exactly one quote document (T2 type Quote) of this bid")
    data: dict[str, Any] = {
        k: v for k, v in row.items() if k != "citations" and not isinstance(v, Mapping)
    }
    for key in ("original_amount", "freight", "tax", "bond"):
        data[key] = _amount(key, row.get(key) or {})
    data["original_attachment"] = str(quotes[0].attachment_id)
    esttasks._save("quotes", bid, user, data)


def offer_on_quote(sender: object, instance: Document, created: bool, **_: object) -> None:
    """post_save on Document: a new T2 row of type Quote offers EST-08 (7.8). No AI call."""
    if created and instance.document_type.strip().casefold() == QUOTE_TYPE:
        tasks.offer(
            instance.bid,
            TASK_08.task_id,
            f"New quote: {instance.doc_id} {instance.title}".strip(),
            f"document:{instance.bid_id}:{instance.doc_id}",
        )


SPECS = (
    tasks.TaskSpec(
        TASK_06, "Screen legal obligations", (3,), (CONTRACTS_LEAD,), "screens", input_06
    ),
    tasks.TaskSpec(TASK_07, "Map items to the bid form", (4,), (ESTIMATOR,), "mappings", input_07),
    tasks.TaskSpec(TASK_08, "Extract the quote", (5,), (ESTIMATOR,), "quotes", input_08),
)


def load() -> None:
    """Called from apps.py: registers the three tasks and their record writers."""
    for spec in SPECS:
        tasks.register(spec)
    tasks.WRITERS[TASK_06.task_id] = write_06
    tasks.WRITERS[TASK_07.task_id] = write_07
    tasks.WRITERS[TASK_08.task_id] = write_08
