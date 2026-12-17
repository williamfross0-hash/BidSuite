"""AI task EST-18 Wage determination read (design 7.8, 7.4d, 4D.4 C, 10.2a, 10.4; block B78a).

7.8: "EST-18 Wage determination read | step 3 | The attached wage determination or state rate
sheet (T2) | Proposed wage_decision header and wage_rate rows (classification, base rate,
fringe), each citing its page | Contracts Lead" and "EST-18 copies values from the
determination; the program does every total, and gate G-5 still decides which determination
governs."

- Offer, never a call: a T2 row of type "Wage determination" or "State rate sheet" offers
  EST-18 (offer_on_document, apps.py; source document:<bid>:<doc_id>). A button start names
  no document, so the gate slot "determination" is Unknown and stops the call (as EST-08).
- Input: the bid, the offered T2 row, its text (WAGE_TEXT, filled by ai.doctext,
  B106; None = Unknown without a PDF text layer, as midtasks.QUOTE_TEXT) and the decisions
  already recorded.
- Accepting a row (Contracts Lead, row by row): the row's decision (identifier / Mod) is
  found on the latest version or recorded through wagedecisions.add_decision (status
  Proposed), then its classification through wagedecisions.add_rate. A base rate or fringe
  with a value must cite a page of the determination; a blank one is Unknown. Nothing sets
  a status, a check or a determination: G-5 still holds until the Contracts Lead determines.

TODO(design): 7.4c T2 Document Type is free text: "Wage determination" and "State rate sheet"
(any case) are read as the 7.8 wage files.
TODO(design): 7.8 does not say what an accepted row may change: a row adds a classification to
a Proposed decision only; it never replaces a rate already recorded or changes a Governing or
Superseded decision (those stay the person's entries, 7.4d rule 1).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from app.ai import esttasks, midtasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask, SlotSpec
from app.ai.esttemplates import ASSET, NO_STATUS, NO_TOTALS
from app.ai.prompting import TaskTemplate
from app.ai.schemas.estimating import WageReadOut
from app.core.models import User
from app.estimating import wagedecisions
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, Document, WageRate
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

CONTRACTS_LEAD = "Contracts Lead"
TASK_ID = "EST-18"
WAGE_TYPES = ("wage determination", "state rate sheet")
NO_G5 = (
    "Never say which determination governs, never mark one checked and never apply a rate: "
    "gate G-5 and the Contracts Lead decide that (7.4d)."
)

EST_18 = TaskTemplate(
    template_id="TPL-EST-18",
    version="1.0",
    role="Contracts analyst reading a prevailing wage determination or state rate sheet",
    task=(
        "Copy each classification of the determination in the Determination slot, with its "
        "base rate and fringe as printed, one row per classification, each citing its page. "
        "The Contracts Lead accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=WageReadOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, owner"),
        SlotSpec("document", "Document", "the T2 row of the determination: Doc ID, title, type"),
        SlotSpec("determination", "Determination", "text of the determination, page by page"),
        SlotSpec("recorded", "Recorded decisions", "wage_decision rows already on the bid"),
    ),
    gate_slots=frozenset({"determination"}),
    task_rules=(
        "Set source_doc_id to the Doc ID in the Document slot; copy identifier, modification "
        "number, locality, construction type and published date exactly as printed.",
        "Copy each base rate and fringe as a decimal string exactly as printed, citing the "
        "document and page; when a value is not printed, leave it null with marker Unknown.",
        "Never repeat a classification already recorded for the same decision and "
        "modification; never invent a classification.",
        NO_G5,
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"source_doc_id": "D-020", "identifier": "SAMPLE-WD-0001", '
        '"modification_no": "0", "locality": "SAMPLE County", "construction_type": '
        '"Building", "classification": "SAMPLE Pipefitter", "base_rate": {"value": "40.00", '
        '"citations": [{"document_id": "D-020", "page": 2}]}, "fringe": {"value": "10.00", '
        '"citations": [{"document_id": "D-020", "page": 2}]}}',
    ),
)
TASK_18 = AiTask(TASK_ID, EST_18.template_id, ASSET, WageReadOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {EST_18.template_id: EST_18}

# Text of the offered determination; None = not extracted yet (Unknown, the gate stops it).
WAGE_TEXT: dict[str, Callable[[Bid, Document], object]] = {"determination": lambda b, d: None}


def is_wage_document(doc: Document) -> bool:
    return doc.document_type.strip().casefold() in WAGE_TYPES


def offer_on_document(sender: object, instance: Document, created: bool, **_: object) -> None:
    """post_save on Document: a new wage determination or state rate sheet offers EST-18."""
    if created and is_wage_document(instance):
        tasks.offer(
            instance.bid,
            TASK_ID,
            f"New wage determination: {instance.doc_id} {instance.title}".strip(),
            f"document:{instance.bid_id}:{instance.doc_id}",
        )


def input_18(bid: Bid) -> AiInput:
    doc = midtasks._offered_document(bid)
    slots: dict[str, object] = {
        "bid": esttasks._bid(bid),
        "document": None,
        "determination": None,  # Unknown: the gate slot stops the call
        "recorded": [
            {
                "decision": wagedecisions.label(d),
                "status": d.status,
                "classifications": [r.classification for r in d.rates.all()],
            }
            for d in wagedecisions.decisions(bid)
        ],
    }
    if doc is None or not is_wage_document(doc):
        return AiInput(slots=slots, categories=esttasks._categories(bid, []))
    slots["document"] = {
        "doc_id": doc.doc_id,
        "title": doc.title,
        "document_type": doc.document_type,
    }
    slots["determination"] = WAGE_TEXT["determination"](bid, doc)
    files = [f for f in esttasks._files(bid) if f.pk == doc.attachment_id]
    return AiInput(
        slots=slots,
        categories=esttasks._categories(bid, files),
        file_ids=tuple(str(f.file_id) for f in files),
    )


def _amount(name: str, value: Mapping[str, Any], doc_id: str) -> Tracked:
    """A TrackedOut as a wage_rate Tracked: blank = Unknown; a value needs a page citation of
    the determination read (7.8 "each citing its page")."""
    if value.get("value") is None or value.get("marker") == Marker.UNKNOWN.value:
        return Tracked.unknown(f"{name} not shown in {doc_id} (EST-18)")
    pages = [
        c["page"]
        for c in value.get("citations") or []
        if c.get("document_id") == doc_id and c.get("page") is not None
    ]
    if not pages:
        raise tasks.DecisionRefused(f"{name} needs a citation to its page in {doc_id}")
    return Tracked(Decimal(str(value["value"])), Marker.NONE, source_ref=f"{doc_id} p.{pages[0]}")


def _published(text: str) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        raise tasks.DecisionRefused(f"published date {text!r} is not an ISO date") from None


def write_18(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted row adds one wage_rate to its (Proposed) wage_decision on the latest
    version, recording the decision first when it is new."""
    doc_id = str(row.get("source_doc_id") or "")
    doc = Document.objects.filter(bid=bid, doc_id=doc_id).first()
    if doc is None or not is_wage_document(doc):
        raise tasks.DecisionRefused(
            f"{doc_id or '(blank)'} is not a wage determination or state rate sheet of this bid"
        )
    base = _amount("base rate", row.get("base_rate") or {}, doc_id)
    fringe = _amount("fringe", row.get("fringe") or {}, doc_id)
    ident, mod = (str(row.get(k) or "").strip() for k in ("identifier", "modification_no"))
    name = f"{ident} / Mod {mod}"
    classification = str(row.get("classification") or "").strip()
    try:
        decision = wagedecisions.resolve(wagedecisions.decisions(bid), name)
        if decision is None:
            decision = wagedecisions.add_decision(
                bid,
                by=user,
                identifier=str(row.get("identifier") or ""),
                modification_no=str(row.get("modification_no") or ""),
                locality=str(row.get("locality") or ""),
                construction_type=str(row.get("construction_type") or ""),
                source_doc_id=doc_id,
                published_date=_published(str(row.get("published_date") or "")),
                issuing_authority=str(row.get("issuing_authority") or "Federal"),
            )
        elif decision.status != "Proposed":
            raise tasks.DecisionRefused(
                f"{name} is {decision.status}: G-5 has decided it; change its rates by hand"
            )
        if WageRate.objects.filter(decision=decision, classification=classification).exists():
            raise tasks.DecisionRefused(f"{classification} is already recorded for {name}")
        wagedecisions.add_rate(decision, classification, by=user, base_rate=base, fringe=fringe)
    except GridInputError as error:
        raise tasks.DecisionRefused(f"The wage decision refused it: {error}") from None


SPEC = tasks.TaskSpec(
    TASK_18, "Read the wage determination", (3,), (CONTRACTS_LEAD,), "rates", input_18
)


def load() -> None:
    """Called from apps.py: registers EST-18 and its record writer."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_ID] = write_18
