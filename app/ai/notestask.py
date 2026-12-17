"""AI tasks EST-19 RFI draft and EST-20 Meeting notes (design 7.8, T8, T3, T1, 7.4f, 10.2a,
10.4; block B78a).

7.8: "EST-19 RFI draft | Any | One recorded conflict, Unknown or missing input, with its
documents | Draft RFI (question, conflict between, impact on quantity, suggested resolution)
with citations (T8) | Estimator or Bid Coordinator"; "EST-20 Meeting notes | 1-4 | Uploaded
pre-bid minutes, site-visit notes or typed notes | Proposed RFIs, assumptions, calendar
events and compliance rows, each citing the notes | Bid Coordinator". Offers: "a recorded
conflict, Unknown or missing input shows Draft RFI (EST-19) beside it; uploaded meeting
minutes or site-visit notes offer EST-20".

- EST-19 starts from draft_rfi(bid, user, field_key): the person presses Draft RFI beside one
  Missing Inputs panel line (app.estimating.missing). A plain button start names no line, so
  the gate slot "subject" is Unknown and stops the call. An accepted row becomes a T8 RFI
  (origin Estimating) through the grid; it must still answer a line of the panel and cite a
  T2 document of the bid.
- EST-20 is offered when a T2 row of a notes type is added (offer_on_notes; source
  document:<bid>:<doc_id>). The notes text comes from NOTES_TEXT (filled by ai.doctext, B106;
  None = Unknown when the PDF has no text layer; the gate slot "notes" stops the call). An
  accepted row, which must cite a notes document of the bid, becomes a T8 RFI, a 7.4f
  qualification of kind Assumption, a T3 calendar event or a T1 row (Applicability Not
  verified), each through its own service, so every register rule applies as to a typed row.
- Nothing here sets a status, an approval, a selection or a price.

TODO(design): 7.8 EST-19 "recorded conflict, Unknown or missing input": the Missing Inputs
panel lines (4D.2 5, 4D.7: Unknown or Not verified registry fields, EST-02 and company lines)
are the recorded subjects; a conflict found in documents already becomes an RFI (EST-05), and
no other conflict record exists. 7.4c gives no RFI ID format: the model proposes one, unused.
TODO(design): 7.4c T2 Document Type is free text: "Meeting minutes", "Pre-bid minutes",
"Site-visit notes" and "Site visit notes" (any case) are the 7.8 notes. "Typed notes" have no
stored record yet, so EST-20 reads uploaded notes only.
TODO(design): 7.8 "assumptions" names no record: a 7.4f qualification of kind Assumption on
the latest version (disclosed, as add_qualification's default).
"""

from __future__ import annotations

import contextvars
from collections.abc import Callable, Mapping
from typing import Any

from app.ai import esttasks, midtasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask, SlotSpec
from app.ai.esttemplates import ASSET, NO_STATUS, NO_TOTALS
from app.ai.models import AiTaskStart
from app.ai.prompting import TaskTemplate
from app.ai.schemas.estimating import NotesOut, RfiDraftOut
from app.core.models import User
from app.estimating import missing, scopeterms
from app.estimating.grids import GridInputError
from app.estimating.models import (
    Bid,
    CalendarEvent,
    ComplianceReq,
    Document,
    Qualification,
    Rfi,
)

ESTIMATOR = "Estimator"
COORDINATOR = "Bid Coordinator"
NOTES_TYPES = ("meeting minutes", "pre-bid minutes", "site-visit notes", "site visit notes")
NO_INVENTED_IDS = (
    "Never invent a document, page or ID: cite only documents in the slots, and propose IDs "
    "that are not already used on the bid."
)

EST_19 = TaskTemplate(
    template_id="TPL-EST-19",
    version="1.0",
    role="Estimator drafting a request for information to the owner",
    task=(
        "Draft one RFI (T8) that would resolve the one recorded missing or Unknown input in "
        "the Subject slot: the question, what conflicts, the impact on quantity and a "
        "suggested resolution, citing the bid documents. A person accepts it."
    ),
    system_prompt_id=ASSET,
    schema=RfiDraftOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, owner"),
        SlotSpec("subject", "Subject", "one Missing Inputs panel line (4D.2 5): key, label, why"),
        SlotSpec("register", "Document register", "T2 rows of the bid: Doc ID, title, revision"),
        SlotSpec("rfis", "Existing RFIs", "T8 rows already on the bid: RFI ID, question"),
    ),
    gate_slots=frozenset({"subject"}),
    task_rules=(
        "Set subject to the field_key in the Subject slot; draft an RFI only for that input.",
        "Cite at least one document of the Document register; doc_id, when set, is one of "
        "its Doc IDs.",
        "Never repeat a question already asked in Existing RFIs.",
        NO_INVENTED_IDS,
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"subject": "bid.site_visit", "rfi_id": "RFI-SAMPLE-01", "question": '
        '"SAMPLE: Is the site visit mandatory?", "citations": [{"document_id": "D-001", '
        '"page": 4}]}',
    ),
)
EST_20 = TaskTemplate(
    template_id="TPL-EST-20",
    version="1.0",
    role="Bid coordinator turning pre-bid meeting or site-visit notes into bid records",
    task=(
        "From the notes in the Notes slot, propose RFIs (T8), assumptions, calendar events "
        "(T3) and compliance requirements (T1), one row each, every row citing the notes. "
        "The Bid Coordinator accepts each."
    ),
    system_prompt_id=ASSET,
    schema=NotesOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, due date, zone"),
        SlotSpec("document", "Document", "the T2 row of the notes: Doc ID, title, type"),
        SlotSpec("notes", "Notes", "text of the uploaded notes, page by page"),
        SlotSpec("recorded", "Recorded IDs", "RFI, event, requirement and qualification IDs"),
    ),
    gate_slots=frozenset({"notes"}),
    task_rules=(
        "Each row has kind RFI, Assumption, Calendar event or Compliance row and fills only "
        "the matching part (rfi, assumption, event or requirement).",
        "Every row cites the Doc ID in the Document slot, with its page.",
        "A calendar event is one of Questions Due, Site Visit, Addenda Check, Quote Cutoff, "
        "Surety Request, Price Approval, Sign-off, Delivery; dates are ISO, times HH:MM.",
        "Propose only what the notes say; never repeat a recorded ID.",
        NO_INVENTED_IDS,
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"kind": "Calendar event", "event": {"event_id": "E-SAMPLE-01", "event": '
        '"Questions Due", "due_date": "2026-12-01", "due_time": "14:00"}, "citations": '
        '[{"document_id": "D-030", "page": 1}]}',
    ),
)
TOP = CATEGORY_ORDER[-1]
TASK_19 = AiTask("EST-19", EST_19.template_id, ASSET, RfiDraftOut, False, TOP)
TASK_20 = AiTask("EST-20", EST_20.template_id, ASSET, NotesOut, False, TOP)
TEMPLATES = {EST_19.template_id: EST_19, EST_20.template_id: EST_20}

# Text of the offered notes; None = not extracted yet (Unknown, the gate stops it).
NOTES_TEXT: dict[str, Callable[[Bid, Document], object]] = {"notes": lambda b, d: None}

_SUBJECT: contextvars.ContextVar[str | None] = contextvars.ContextVar("est19", default=None)


# --- EST-19 RFI draft ------------------------------------------------------------------------


def _entries(bid: Bid) -> dict[str, missing.MissingEntry]:
    return {e.field_key: e for e in missing.missing_inputs(bid)}


def draft_rfi(bid: Bid, user: User, field_key: str) -> AiTaskStart:
    """The person pressed Draft RFI beside one Missing Inputs line (7.8)."""
    if not field_key or field_key not in _entries(bid):
        raise tasks.StartRefused(f"{field_key} is not a missing or Unknown input on this bid")
    token = _SUBJECT.set(field_key)
    try:
        return tasks.start_task(TASK_19.task_id, bid, user)
    finally:
        _SUBJECT.reset(token)


def _register(bid: Bid) -> list[dict[str, object]]:
    return [
        {"doc_id": d.doc_id, "title": d.title, "revision": d.revision}
        for d in Document.objects.filter(bid=bid).order_by("doc_id")
    ]


def input_19(bid: Bid) -> AiInput:
    key = _SUBJECT.get()
    entry = _entries(bid).get(key) if key else None
    slots: dict[str, object] = {
        "bid": esttasks._bid(bid),
        "subject": None,  # Unknown without a Draft RFI press: the gate stops the call
        "register": _register(bid),
        "rfis": [
            {"rfi_id": r.rfi_id, "question": r.question}
            for r in Rfi.objects.filter(bid=bid).order_by("rfi_id")
        ],
    }
    if entry is not None:
        slots["subject"] = {
            "field_key": entry.field_key,
            "label": entry.label,
            "marker": entry.marker,
            "owner": entry.owner,
            "step": entry.step_words,
            "why": entry.why,
            "cite": entry.cite,
        }
    return AiInput(slots=slots, categories=esttasks._categories(bid, []))


def _cited_docs(bid: Bid, row: Mapping[str, Any]) -> list[Document]:
    ids = {str(c.get("document_id") or "") for c in row.get("citations") or []} - {""}
    return list(Document.objects.filter(bid=bid, doc_id__in=ids).order_by("doc_id"))


def _rfi(bid: Bid, user: User, rfi: Mapping[str, Any]) -> None:
    fields = ("rfi_id", "doc_id", "location", "question", "conflict_between",
              "impact_quantity", "suggested_resolution")  # fmt: skip
    data = {k: rfi.get(k) for k in fields if rfi.get(k)}
    esttasks._save("rfi", bid, user, {**data, "origin": "Estimating"})


def write_19(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted draft becomes a T8 RFI: it must answer a current Missing Inputs line and
    cite a T2 document of this bid."""
    subject = str(row.get("subject") or "")
    if not subject or subject not in _entries(bid):
        raise tasks.DecisionRefused(f"{subject or '(blank)'} is no longer a missing input")
    if not _cited_docs(bid, row):
        raise tasks.DecisionRefused("The RFI needs a citation to a document of this bid")
    _rfi(bid, user, row)


# --- EST-20 Meeting notes --------------------------------------------------------------------


def is_notes_document(doc: Document) -> bool:
    return doc.document_type.strip().casefold() in NOTES_TYPES


def offer_on_notes(sender: object, instance: Document, created: bool, **_: object) -> None:
    """post_save on Document: new meeting minutes or site-visit notes offer EST-20 (7.8)."""
    if created and is_notes_document(instance):
        tasks.offer(
            instance.bid,
            TASK_20.task_id,
            f"New meeting notes: {instance.doc_id} {instance.title}".strip(),
            f"document:{instance.bid_id}:{instance.doc_id}",
        )


def _recorded(bid: Bid) -> dict[str, list[str]]:
    return {
        "rfi_ids": sorted(r.rfi_id for r in Rfi.objects.filter(bid=bid)),
        "event_ids": sorted(e.event_id for e in CalendarEvent.objects.filter(bid=bid)),
        "req_ids": sorted(r.req_id for r in ComplianceReq.objects.filter(bid=bid)),
        "qual_ids": sorted(q.qual_id for q in Qualification.objects.filter(bid=bid)),
    }


def input_20(bid: Bid) -> AiInput:
    doc = midtasks._offered_document(bid)
    slots: dict[str, object] = {
        "bid": esttasks._bid(bid),
        "document": None,
        "notes": None,  # Unknown: the gate slot stops the call
        "recorded": _recorded(bid),
    }
    if doc is None or not is_notes_document(doc):
        return AiInput(slots=slots, categories=esttasks._categories(bid, []))
    slots["document"] = {"doc_id": doc.doc_id, "title": doc.title, "type": doc.document_type}
    slots["notes"] = NOTES_TEXT["notes"](bid, doc)
    files = [f for f in esttasks._files(bid) if f.pk == doc.attachment_id]
    return AiInput(
        slots=slots,
        categories=esttasks._categories(bid, files),
        file_ids=tuple(str(f.file_id) for f in files),
    )


def _assumption(bid: Bid, user: User, part: Mapping[str, Any]) -> None:
    try:
        scopeterms.add_qualification(
            bid,
            str(part.get("qual_id") or ""),
            "Assumption",
            str(part.get("text") or ""),
            by=user,
            applies_to=str(part.get("applies_to") or ""),
        )
    except GridInputError as error:
        raise tasks.DecisionRefused(f"The qualifications list refused it: {error}") from None


def write_20(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted notes row becomes the record its kind names; it must cite the notes."""
    notes = [d for d in _cited_docs(bid, row) if is_notes_document(d)]
    if not notes:
        raise tasks.DecisionRefused("The row needs a citation to the meeting or site-visit notes")
    kind, source = row.get("kind"), notes[0].doc_id
    if kind == "RFI":
        rfi = dict(row.get("rfi") or {})
        _rfi(bid, user, {**rfi, "doc_id": rfi.get("doc_id") or source})
    elif kind == "Assumption":
        _assumption(bid, user, row.get("assumption") or {})
    elif kind == "Calendar event":
        event = {k: v for k, v in (row.get("event") or {}).items() if v}
        esttasks._save("calendar", bid, user, {"controlling_source": f"Notes {source}", **event})
    elif kind == "Compliance row":
        req = {k: v for k, v in (row.get("requirement") or {}).items() if v}
        data = {"source_doc_id": source, **req, "applicability": "Not verified"}
        esttasks._save("compliance", bid, user, data)
    else:
        raise tasks.DecisionRefused(f"{kind!r} is not a meeting-notes proposal kind")


SPECS = (
    tasks.TaskSpec(TASK_19, "Draft an RFI", (), (ESTIMATOR, COORDINATOR), "rfis", input_19),
    tasks.TaskSpec(
        TASK_20, "Read the meeting notes", (1, 2, 3, 4), (COORDINATOR,), "proposals", input_20
    ),
)


def load() -> None:
    """Called from apps.py: registers EST-19 and EST-20 and their record writers."""
    for spec in SPECS:
        tasks.register(spec)
    tasks.WRITERS[TASK_19.task_id] = write_19
    tasks.WRITERS[TASK_20.task_id] = write_20
