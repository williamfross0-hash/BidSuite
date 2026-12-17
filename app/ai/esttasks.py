"""AI tasks EST-01 Register and EST-05 Compliance extract (design 7.8; block B29a).

Each task registers its TaskSpec (B28b) and runs only through tasks.start_task. Its input
is built from the bid's records (10.2a "Filling the template"); its accepted rows are
written to the bid's register through the grid engine (B19a/B19b grids.save_row), inside
the Review panel decision (tasks.WRITERS), so every T1/T2/T8 rule applies to them as to a
typed row and a refused row leaves the decision undone.

B106: ai.doctext fills TEXT_SOURCES from the PDF text layer of the bid's current files
(title blocks = page 1 of drawing-size sheets; first pages and solicitation = other PDFs).
TODO(design): 7.8 EST-01 / EST-05: scanned pages without a text layer are not OCRed here
(Tesseract is named in 4.1 but no step defines when OCR runs), so they go as Unknown
(10.2a). EST-05's solicitation slot is a gate input: with no text the call stops and raises
the Missing Inputs entry.
TODO(design): 7.8 EST-05 "(chunked)": no chunk size or checkpoint rule exists here (11.6
background jobs, not built); EST-05 runs as one call.
TODO(design): 7.8 gives no max_category per task: both take the bid's documents, so the
highest category (CATEGORY_ORDER[-1]) is allowed and the 5.5 gate and the connector's
CUI/ITAR mark decide (10.1).
TODO(design): 7.8 "conflicts as RFIs": 7.4c gives no RFI ID format (B19b); the model
proposes one (the Bid Coordinator may edit it) and it must be unused on the bid.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from app.ai import tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask
from app.ai.esttemplates import ASSET, EST_01, EST_05
from app.ai.schemas.estimating import ComplianceOut, RegisterOut
from app.core.models import BidFile
from app.estimating.grids import GRIDS, GridInputError, save_row
from app.estimating.models import BidCategory, ComplianceReq, Document
from app.rules.categories import InformationCategory

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

COORDINATOR = "Bid Coordinator"
TASK_01 = AiTask("EST-01", EST_01.template_id, ASSET, RegisterOut, False, CATEGORY_ORDER[-1])
TASK_05 = AiTask("EST-05", EST_05.template_id, ASSET, ComplianceOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {EST_01.template_id: EST_01, EST_05.template_id: EST_05}

# Text extracted from the bid's files, per slot; None = not available (Unknown).
TEXT_SOURCES: dict[str, Callable[[Bid], object]] = {
    "title_blocks": lambda bid: None,
    "first_pages": lambda bid: None,
    "solicitation": lambda bid: None,
}


def _bid(bid: Bid) -> dict[str, object]:
    out: dict[str, object] = {
        "bid_no": bid.bid_no,
        "name": bid.name,
        "owner_agency": bid.owner_agency,
        "procurement_phase": bid.procurement_phase,
        "bid_type": bid.bid_type,
        "due_utc": bid.due_utc.isoformat(),
        "due_tz": bid.due_tz,
    }
    routing = getattr(bid, "routing", None)
    if routing is not None:
        for name in ("q1_buyer", "q2_selection", "q3_delivery", "q3_ordering", "q4_payment"):
            out[name] = getattr(routing, name) or None  # "" = Unknown
    return out


def _categories(bid: Bid, files: list[BidFile]) -> frozenset[InformationCategory]:
    found = {c.category for c in BidCategory.objects.filter(bid=bid)}
    found |= {c for f in files for c in f.categories}
    return frozenset(InformationCategory(c) for c in found)


def _files(bid: Bid) -> list[BidFile]:
    return list(BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False).order_by("pk"))


def _register(bid: Bid) -> list[dict[str, object]]:
    rows = Document.objects.filter(bid=bid).order_by("doc_id")
    return [
        {
            "doc_id": d.doc_id,
            "attachment": str(d.attachment_id),
            "title": d.title,
            "revision": d.revision,
            "precedence_rank": d.precedence_rank,
        }
        for d in rows
    ]


def input_01(bid: Bid) -> AiInput:
    files = _files(bid)
    listed = [
        {
            "file_id": str(f.file_id),
            "name": f.name,
            "revision": f.revision,
            "uploaded": f.uploaded_at.date().isoformat(),
        }
        for f in files
    ]
    slots = {
        "bid": _bid(bid),
        "files": listed,
        "title_blocks": TEXT_SOURCES["title_blocks"](bid),
        "first_pages": TEXT_SOURCES["first_pages"](bid),
        "register": _register(bid),
    }
    file_ids = tuple(str(f.file_id) for f in files)
    return AiInput(slots=slots, categories=_categories(bid, files), file_ids=file_ids)


def input_05(bid: Bid) -> AiInput:
    files = _files(bid)
    existing = ComplianceReq.objects.filter(bid=bid).order_by("req_id")
    slots = {
        "bid": _bid(bid),
        "register": _register(bid),
        "solicitation": TEXT_SOURCES["solicitation"](bid),
        "existing": [{"req_id": r.req_id, "source_doc_id": r.source_doc_id} for r in existing],
    }
    file_ids = tuple(str(f.file_id) for f in files)
    return AiInput(slots=slots, categories=_categories(bid, files), file_ids=file_ids)


def _save(key: str, bid: Bid, user: User, data: Mapping[str, Any]) -> None:
    grid = GRIDS[key]
    values = {**grid.initial(bid), **{k: str(v) for k, v in data.items() if v is not None}}
    try:
        save_row(grid, bid, user, values)
    except GridInputError as error:
        raise tasks.DecisionRefused(
            f"The {grid.title} ({grid.template}) refused it: {error}"
        ) from None


def write_01(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted EST-01 row becomes a T2 document register row."""
    _save("documents", bid, user, {k: v for k, v in row.items() if k != "citations"})


def write_05(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted EST-05 row becomes a T1 compliance row, Not verified; its conflict, if
    any, becomes a T8 RFI first and the T1 row links to it."""
    data = {k: v for k, v in row.items() if k not in ("citations", "conflict")}
    conflict = row.get("conflict")
    if conflict:
        _save("rfi", bid, user, {**conflict, "origin": "Estimating"})
        data["rfi_id"] = conflict["rfi_id"]
    _save("compliance", bid, user, {**data, "applicability": "Not verified"})


SPECS = (
    tasks.TaskSpec(
        TASK_01, "Draft the document register", (1,), (COORDINATOR,), "documents", input_01
    ),
    tasks.TaskSpec(
        TASK_05, "Extract compliance requirements", (2,), (COORDINATOR,), "requirements", input_05
    ),
)


def load() -> None:
    """Called from apps.py: registers both tasks and their record writers."""
    for spec in SPECS:
        tasks.register(spec)
    tasks.WRITERS[TASK_01.task_id] = write_01
    tasks.WRITERS[TASK_05.task_id] = write_05
