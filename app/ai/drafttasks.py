"""AI tasks EST-22 Qualifications draft and EST-24 Debrief summary (design 7.8, 7.4f, 4D.4 F,
7.4e lesson, 7.9b A6, 10.2a, 10.4; block B78b).

7.8: "EST-22 Qualifications draft | 8 | Accepted assumptions and exclusions, open RFIs, scope
map (7.4f) | Draft clarifications and exclusions list for the bid, each item citing its record
| Bid Manager"; "EST-24 Debrief summary | 10 | Award debrief, public award document, variance
report A6 (7.9b), closeout lessons (4D.4 F) | Proposed lessons-learned entries with citations
| Bid Manager". Offers: "the Package step offers EST-22 ... a closed bid with a debrief or
public award document offers EST-24". AT-E35, AT-E38.

- EST-22 is offered when step 8 (Package) starts (post_save BidStep, while no EST-22 offer of
  the bid is open). Each item names the records it rests on (RecordCite). Accepting an item
  (Bid Manager) checks that every record named is on the bid (an Assumption qualification or
  scope-map row of the latest version, an exclusion, an open RFI); an item with no record, or
  naming one the bid does not hold, is refused. An accepted item writes no record: the
  accepted rows are the bid's qualifications draft (qualifications_draft()).
- EST-24 is offered when the closeout record of a closed bid (result recorded) holds a debrief
  (notes or a held date), or when an award document is linked to such a bid's award setup.
  Each lesson names its source and cites it: the debrief (citation record "Debrief"), the award
  document (its Doc ID) or the variance report (citation record "A6"); the source must exist on
  the bid. Accepting a lesson (Bid Manager) adds it through closeout.add_lesson with the
  accepting Bid Manager as its owner.
- Nothing here sets a status, an approval or a price; the program does every total.

TODO(design): 7.8 "accepted assumptions": 7.4f qualification rows of kind Assumption on the
latest version (EST-20 writes them only when accepted). "Open RFIs": T8 rows with no response
(7.4c Status is free text). "Scope map": 7.4f scope_assignment rows of the latest version.
TODO(design): 7.8 names no record for an accepted EST-22 draft: the accepted review rows are
the draft (qualifications_draft); no qualification or exclusion row is written. B91b shows
the draft on its own page (app.ai.draftpages).
TODO(design): "a closed bid": one with a 7.4e closeout_record (AWARDED, NOT AWARDED or
WITHDRAWN). The award document's text needs extraction (AWARD_TEXT; None = Unknown). The A6
input is the bid's own A6 job row (AWARDED bids only). The lesson owner is the accepting Bid
Manager (4D.4 F "owner required"; the model never names a person).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from app.ai import esttasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask, SlotSpec
from app.ai.esttemplates import ASSET, NO_STATUS, NO_TOTALS
from app.ai.models import AiOffer
from app.ai.prompting import TaskTemplate
from app.ai.schemas.estimating import DebriefOut, QualDraftOut
from app.core.models import User
from app.estimating import closeout
from app.estimating.models import (
    AwardSetup,
    Bid,
    BidStep,
    CloseoutRecord,
    Document,
    Exclusion,
    Lesson,
    Qualification,
    Rfi,
    ScopeAssignment,
    StepState,
)
from app.estimating.release import latest_version
from app.purchasing import variancereport
from app.purchasing.buyout import variance
from app.rules.status import BidStatus

MANAGER = "Bid Manager"
PACKAGE_STEP = 8
NO_INVENTED_RECORDS = (
    "Never invent a record, document or ID: cite only records and documents in the slots."
)

EST_22 = TaskTemplate(
    template_id="TPL-EST-22",
    version="1.0",
    role="Bid manager drafting the bid's clarifications and exclusions",
    task=(
        "Draft the clarifications and exclusions list for the bid package from the recorded "
        "assumptions, exclusions, open RFIs and scope map; each item names the records it "
        "rests on. The Bid Manager accepts each item."
    ),
    system_prompt_id=ASSET,
    schema=QualDraftOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, owner"),
        SlotSpec("assumptions", "Assumptions", "7.4f qualifications of kind Assumption"),
        SlotSpec("exclusions", "Exclusions", "7.4 exclusion rows: ID, description, reason"),
        SlotSpec("rfis", "Open RFIs", "T8 rows with no response: RFI ID, question"),
        SlotSpec("scope_map", "Scope map", "7.4f scope assignments: Item ID, package, performer"),
    ),
    task_rules=(
        "Each item has kind Clarification or Exclusion and names in records at least one "
        "record from the slots: Assumption (qual_id), Exclusion (exclusion_id), RFI (rfi_id) "
        "or Scope map (Item ID). An item with no record is refused.",
        "Word each item as it would appear in the bid package; never add scope, money or "
        "terms that no record states.",
        NO_INVENTED_RECORDS,
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"kind": "Exclusion", "text": "SAMPLE: Valves furnished by the owner.", '
        '"records": [{"record": "Assumption", "record_id": "A-SAMPLE-1"}]}',
    ),
)
EST_24 = TaskTemplate(
    template_id="TPL-EST-24",
    version="1.0",
    role="Bid manager summarising what a closed bid teaches",
    task=(
        "From the debrief, the award document and the variance report A6, propose lessons "
        "learned for the closeout record, each naming its source and citing it. The Bid "
        "Manager accepts each lesson."
    ),
    system_prompt_id=ASSET,
    schema=DebriefOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, owner"),
        SlotSpec("closeout", "Closeout record", "7.4e closeout_record: result, debrief notes"),
        SlotSpec("award", "Award document", "the award document's Doc ID, title and text"),
        SlotSpec("variance", "Variance report A6", "the bid's A6 job row (7.9b)"),
        SlotSpec("lessons", "Recorded lessons", "7.4e lesson rows already on the bid"),
    ),
    gate_slots=frozenset({"closeout"}),
    task_rules=(
        'Each lesson names its source: Debrief (cite record "Debrief"), Award document '
        '(cite its Doc ID and page) or Variance report (cite record "A6").',
        "Propose only what the source states; never repeat a recorded lesson or its ID.",
        NO_INVENTED_RECORDS,
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"lesson_id": "L-SAMPLE-1", "lesson": "SAMPLE: price was 8% above award", '
        '"source": "Variance report", "citations": [{"document_id": "", "record": "A6"}]}',
    ),
)
TOP = CATEGORY_ORDER[-1]
TASK_22 = AiTask("EST-22", EST_22.template_id, ASSET, QualDraftOut, False, TOP)
TASK_24 = AiTask("EST-24", EST_24.template_id, ASSET, DebriefOut, False, TOP)
TEMPLATES = {EST_22.template_id: EST_22, EST_24.template_id: EST_24}

# Text of the award document; None = not extracted yet (Unknown).
AWARD_TEXT: dict[str, Callable[[Bid, Document], object]] = {"award": lambda b, d: None}


def _offer_once(bid: Bid, task_id: str, reason: str, prefix: str) -> None:
    """Offer the task unless one of its offers on the bid is still open (no AI call)."""
    offers = AiOffer.objects.filter(task_id=task_id, bid=bid)
    if not offers.filter(accepted_by__isnull=True).exists():
        tasks.offer(bid, task_id, reason, f"{prefix}:{bid.bid_id}:{offers.count() + 1}")


# --- EST-22 Qualifications draft ---------------------------------------------------------


def offer_on_step(sender: object, instance: BidStep, **_: object) -> None:
    """post_save on BidStep: the Package step (8) in progress offers EST-22 (7.8)."""
    if instance.step_id == PACKAGE_STEP and instance.state == StepState.IN_PROGRESS:
        _offer_once(instance.bid, TASK_22.task_id, "Package step: draft the qualifications",
                    "package-step")  # fmt: skip


def _records(bid: Bid) -> dict[str, dict[str, str]]:
    """Record kind → {ID: words} of every record an EST-22 item may cite."""
    version = latest_version(bid)
    quals = Qualification.objects.filter(bid=bid, version=version, kind="Assumption")
    scope = ScopeAssignment.objects.filter(bid=bid, version=version)
    return {
        "Assumption": {q.qual_id: q.text for q in quals.order_by("qual_id")},
        "Exclusion": {
            e.exclusion_id: f"{e.description} ({e.reason})"
            for e in Exclusion.objects.filter(bid=bid).order_by("exclusion_id")
        },
        "RFI": {
            r.rfi_id: r.question
            for r in Rfi.objects.filter(bid=bid, response="").order_by("rfi_id")
        },
        "Scope map": {
            s.item_id: f"package {s.package_id or 'Unknown'}, {s.performer}"
            for s in scope.order_by("item_id")
        },
    }


def input_22(bid: Bid) -> AiInput:
    found = _records(bid)
    slots: dict[str, object] = {
        "bid": esttasks._bid(bid),
        "assumptions": found["Assumption"],
        "exclusions": found["Exclusion"],
        "rfis": found["RFI"],
        "scope_map": found["Scope map"],
    }
    return AiInput(slots=slots, categories=esttasks._categories(bid, []))


def write_22(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted item must rest on records the bid holds; it writes no record."""
    cited = list(row.get("records") or [])
    if not cited:
        raise tasks.DecisionRefused("The item cites no record: reject it or edit in a record")
    found = _records(bid)
    for cite in cited:
        kind, record_id = str(cite.get("record") or ""), str(cite.get("record_id") or "")
        if record_id not in found.get(kind, {}):
            raise tasks.DecisionRefused(f"{kind} {record_id or '(blank)'} is not on this bid")


def qualifications_draft(bid: Bid) -> list[dict[str, Any]]:
    """The bid's qualifications draft: the EST-22 items the Bid Manager accepted."""
    return tasks.accepted_rows(bid, TASK_22.task_id)


# --- EST-24 Debrief summary --------------------------------------------------------------


def _debrief(record: CloseoutRecord | None) -> bool:
    return record is not None and bool(record.debrief_notes or record.debrief_held_date)


def _award_doc(bid: Bid) -> Document | None:
    setup = AwardSetup.objects.filter(bid=bid).first()
    if setup is None or not setup.award_doc_id:
        return None
    return Document.objects.filter(bid=bid, doc_id=setup.award_doc_id).first()


def _offer_24(bid: Bid) -> None:
    record = CloseoutRecord.objects.filter(bid=bid).first()
    if record is not None and (_debrief(record) or _award_doc(bid) is not None):
        _offer_once(bid, TASK_24.task_id, "Closed bid: summarise the debrief", "debrief")


def offer_on_closeout(sender: object, instance: CloseoutRecord, **_: object) -> None:
    """post_save on CloseoutRecord: a closed bid with a debrief or award document (7.8)."""
    _offer_24(instance.bid)


def offer_on_award(sender: object, instance: AwardSetup, **_: object) -> None:
    """post_save on AwardSetup: an award document linked to a closed bid (7.8)."""
    _offer_24(instance.bid)


def _variance(bid: Bid) -> dict[str, str] | None:
    if bid.status != BidStatus.AWARDED.value:
        return None
    row = variancereport._job(bid, variance(bid.bid_id).items)
    return dict(zip(variancereport.HEADERS, row, strict=True))


def input_24(bid: Bid) -> AiInput:
    record = CloseoutRecord.objects.filter(bid=bid).first()
    doc = _award_doc(bid)
    slots: dict[str, object] = {
        "bid": esttasks._bid(bid),
        "closeout": None,  # Unknown until the result is recorded: the gate stops the call
        "award": None,
        "variance": _variance(bid),
        "lessons": [
            {"lesson_id": x.lesson_id, "lesson": x.lesson}
            for x in Lesson.objects.filter(bid=bid).order_by("lesson_id")
        ],
    }
    if record is not None:
        slots["closeout"] = {
            "result": record.result,
            "debrief_held_date": str(record.debrief_held_date or ""),
            "debrief_notes": record.debrief_notes,
        }
    files = []
    if doc is not None:
        slots["award"] = {"doc_id": doc.doc_id, "title": doc.title,
                          "text": AWARD_TEXT["award"](bid, doc)}  # fmt: skip
        files = [f for f in esttasks._files(bid) if f.pk == doc.attachment_id]
    return AiInput(
        slots=slots,
        categories=esttasks._categories(bid, files),
        file_ids=tuple(str(f.file_id) for f in files),
    )


def _cites(row: Mapping[str, Any], *, record: str = "", doc_id: str = "") -> bool:
    for c in row.get("citations") or []:
        if record and str(c.get("record") or "").strip().casefold() == record.casefold():
            return True
        if doc_id and str(c.get("document_id") or "") == doc_id:
            return True
    return False


def write_24(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted lesson, citing a source the bid holds, enters the closeout lessons with the
    accepting Bid Manager as owner."""
    record = CloseoutRecord.objects.filter(bid=bid).first()
    source = row.get("source")
    doc = _award_doc(bid)
    if source == "Debrief":
        ok = _debrief(record) and _cites(row, record="Debrief")
    elif source == "Award document":
        ok = doc is not None and _cites(row, doc_id=doc.doc_id)
    elif source == "Variance report":
        ok = _variance(bid) is not None and _cites(row, record="A6")
    else:
        ok = False
    if record is None or not ok:
        raise tasks.DecisionRefused(
            "A lesson must cite the debrief, the award document or the variance report "
            "that this closed bid holds"
        )
    try:
        closeout.add_lesson(
            bid, str(row.get("lesson_id") or ""), str(row.get("lesson") or ""),
            owner=user, by=user, action=str(row.get("action") or ""),
        )  # fmt: skip
    except closeout.CloseoutRefused as error:
        raise tasks.DecisionRefused(f"The closeout record refused it: {error}") from None


SPECS = (
    tasks.TaskSpec(TASK_22, "Draft the qualifications", (8,), (MANAGER,), "items", input_22),
    tasks.TaskSpec(TASK_24, "Summarise the debrief", (10,), (MANAGER,), "lessons", input_24),
)


def load() -> None:
    """Called from apps.py: registers EST-22 and EST-24 and their record writers."""
    for spec in SPECS:
        tasks.register(spec)
    tasks.WRITERS[TASK_22.task_id] = write_22
    tasks.WRITERS[TASK_24.task_id] = write_24
