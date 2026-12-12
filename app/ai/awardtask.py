"""AI task EST-16 Award comparison (design 7.8, 7.12, 10.2a, 10.4; block B49b).

7.8: "EST-16 Award comparison (7.12): the award document plus the submitted snapshot;
output is the differences in price, quantities, scope, options and terms, with citations;
the Bid Manager accepts each." 7.12: "AI task EST-16 proposes the comparison with
citations; a person accepts it."

- Offer, never a call (7.8 "an uploaded award document offers EST-16"): linking the award
  document to the bid's award setup (app.estimating.award.link_award_document) offers
  EST-16 once per document (offer_on_award, connected in apps.py; source
  award:<bid>:<doc_id>). The Bid Manager runs it from the offer or the button.
- Input (10.2a slots): the bid, the award setup and its T2 row, the award text (gate slot;
  Unknown stops the call), the submission snapshot of the awarded version (7.4e; Unknown
  when there is none), the awarded version's T10 bid lines and the differences already
  recorded.
- Accepting a row (Bid Manager only, row by row in the Review panel) adds one
  award_difference through award.add_difference with source "EST-16" and the row's
  citations. It still needs its owner and the Bid Manager's approval, and the Pricing
  Approver's when the price differs, exactly as a manual difference (B49a), so the setup
  stays open (G-14, AT-A1). A rejected row adds nothing. Nothing here approves, accepts the
  setup, sets a status or sets a price; nothing is totalled (10.4 3).

TODO(design): 7.8 "an uploaded award document offers EST-16": no file marks itself an award;
the offer is made when the award document is linked to the award setup (7.12 "uploaded to
T2 and linked").
TODO(design): 7.12 "Each difference gets an owner": the model cannot know the team; owner is
left blank and becomes the Bid Manager who accepts the row, unless the Bid Manager's edit
names another bid-team member's person ID.
TODO(design): 7.12 places the award setup on Bid Map step 11, which has no step definition
(7.3 seeds steps 1 to 10): the task is on step 10 (Bid Manager) and only the Bid Manager
accepts its rows (7.8).
TODO(design): no text extraction from award files yet (as EST-08, B29a): AWARD_TEXT gives
None in production, so the gate slot stops the call (MissingGateInputs) until a
text-extraction block supplies it. An accepted row must cite the linked award document.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from app.ai import esttasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask, SlotSpec
from app.ai.esttemplates import ASSET, NO_TOTALS
from app.ai.prompting import TaskTemplate
from app.ai.schemas.estimating import AwardCompareOut
from app.core.models import User
from app.estimating import award
from app.estimating.models import (
    AwardDifference,
    AwardSetup,
    BidformLine,
    Document,
    SubmissionSnapshot,
)
from app.estimating.reconcile import tracked

if TYPE_CHECKING:
    from app.estimating.models import Bid

MANAGER = award.MANAGER
SOURCE = "EST-16"
NO_APPROVALS = (
    "Never approve a difference, accept contract terms or accept the award setup: the Bid "
    "Manager, the Pricing Approver and the Contracts Lead do that (7.12)."
)
LINE_VALUES = ("owner_qty", "unit_price", "extended")

EST_16 = TaskTemplate(
    template_id="TPL-EST-16",
    version="1.0",
    role="Contracts analyst comparing a contract award with the bid that was submitted",
    task=(
        "Compare the award document with the submitted version of this bid and propose "
        "each difference in price, quantities by bid line, scope, options exercised, period "
        "of performance, key terms and changes made at award, with citations (7.12). The "
        "Bid Manager accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=AwardCompareOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, owner"),
        SlotSpec(
            "award",
            "Award setup",
            "award setup (7.12): award document T2 row, version the award names, contract "
            "number and type",
        ),
        SlotSpec("award_text", "Award document text", "the award document file: text by page"),
        SlotSpec(
            "submission",
            "Submission snapshot",
            "submission snapshot (7.4e) of the awarded version: submitted date and package",
        ),
        SlotSpec(
            "bid_lines",
            "Submitted bid lines",
            "T10 bid form lines of the awarded version: line, item, quantity, unit price",
        ),
        SlotSpec("differences", "Differences recorded", "award_difference rows already on the bid"),
    ),
    gate_slots=frozenset({"award_text"}),
    task_rules=(
        "Propose a row only where the award document states something different from the "
        "submitted bid; copy the submitted and the awarded text as the sources state them, "
        "citing the award document's Doc ID and page; never guess a value the award does not "
        "state.",
        "Area is one of: Price, Quantity by bid line, Scope, Options exercised, Period of "
        "performance, Key terms, Change made at award; set price_differs when the awarded "
        "price differs from the submitted price.",
        "Never repeat a difference already in the Differences recorded slot; leave owner "
        "blank: the Bid Manager names it.",
        NO_APPROVALS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"area": "Quantity by bid line", "bid_line": "0001", "submitted": "SAMPLE '
        '120 LF", "awarded": "SAMPLE 100 LF", "price_differs": true, "owner": "", '
        '"citations": [{"document_id": "D-900", "page": 2}]}',
    ),
)
TASK_16 = AiTask("EST-16", EST_16.template_id, ASSET, AwardCompareOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {EST_16.template_id: EST_16}

# The award file's text by page; None = not available (Unknown, the gate slot stops the call).
AWARD_TEXT: dict[str, Callable[[Bid, Document], object]] = {"award": lambda bid, doc: None}


def _value(row: object, name: str) -> dict[str, object]:
    value = tracked(row, name)
    return {
        "value": None if value.value is None else str(value.value),
        "marker": value.marker.value,
    }


def _award(setup: AwardSetup, doc: Document | None) -> dict[str, object]:
    return {
        "award_doc_id": setup.award_doc_id or None,  # "" = not linked (Unknown)
        "title": doc.title if doc else None,
        "revision": doc.revision if doc else None,
        "version_seq": setup.version.seq,
        "contract_number": setup.contract_number or None,
        "contract_type": setup.contract_type or None,
    }


def _submission(setup: AwardSetup) -> dict[str, object] | None:
    snap = SubmissionSnapshot.objects.filter(version=setup.version).first()
    if snap is None:
        return None  # Unknown: no snapshot of the awarded version
    return {
        "version_seq": setup.version.seq,
        "submitted_at": snap.submitted_at.isoformat() if snap.submitted_at else None,
        "package_attachment": snap.package_zip_attachment_id,
        "manifest_sha256": snap.manifest_sha256,
    }


def _bid_lines(setup: AwardSetup) -> list[dict[str, object]]:
    rows = BidformLine.objects.filter(bid_id=setup.bid_id, version=setup.version)
    out: list[dict[str, object]] = []
    for line in rows.order_by("bid_line"):
        entry: dict[str, object] = {
            "bid_line": line.bid_line,
            "bid_item": line.bid_item,
            "description": line.description,
            "unit": line.unit,
        }
        out.append(entry | {name: _value(line, name) for name in LINE_VALUES})
    return out


def input_16(bid: Bid) -> AiInput:
    setup = award.setup_of(bid)
    if setup is None:
        return AiInput(slots={"bid": esttasks._bid(bid)}, categories=esttasks._categories(bid, []))
    doc = Document.objects.filter(bid=bid, doc_id=setup.award_doc_id).first()
    files = [doc.attachment] if doc else []
    differences = AwardDifference.objects.filter(bid=bid).order_by("diff_no")
    slots = {
        "bid": esttasks._bid(bid),
        "award": _award(setup, doc),
        "award_text": AWARD_TEXT["award"](bid, doc) if doc else None,
        "submission": _submission(setup),
        "bid_lines": _bid_lines(setup),
        "differences": [
            {
                "diff_no": d.diff_no,
                "area": d.area,
                "bid_line": d.bid_line,
                "submitted": d.submitted,
                "awarded": d.awarded,
            }  # fmt: skip
            for d in differences
        ],
    }
    file_ids = tuple(str(f.pk) for f in files)
    return AiInput(slots=slots, categories=esttasks._categories(bid, files), file_ids=file_ids)


def _owner(user: User, person: str) -> User:
    if not person.strip():
        return user
    found = User.objects.filter(pk=person.strip()).first() if person.strip().isdigit() else None
    if found is None:
        raise tasks.DecisionRefused(f"No person {person} for the owner of this difference")
    return found


def write_16(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted (or edited) EST-16 row becomes one unapproved award_difference."""
    setup = award.setup_of(bid)
    if setup is None or not setup.award_doc_id:
        raise tasks.DecisionRefused("Link the award document to the award setup first")
    citations = [dict(c) for c in row.get("citations") or []]
    if not any(c.get("document_id") == setup.award_doc_id for c in citations):
        raise tasks.DecisionRefused(
            f"A difference must cite the award document {setup.award_doc_id}"
        )
    try:
        award.add_difference(
            bid,
            by=user,
            area=str(row["area"]),
            submitted=str(row.get("submitted") or ""),
            awarded=str(row.get("awarded") or ""),
            owner=_owner(user, str(row.get("owner") or "")),
            price_differs=bool(row.get("price_differs")),
            bid_line=str(row.get("bid_line") or ""),
            source=SOURCE,
            citations=citations,
        )
    except award.AwardRefused as error:
        raise tasks.DecisionRefused(str(error)) from None


def offer_on_award(sender: object, instance: AwardSetup, **_: object) -> None:
    """post_save on AwardSetup: a linked award document offers EST-16 (7.8). No AI call."""
    if instance.award_doc_id and instance.accepted_at is None:
        tasks.offer(
            instance.bid,
            TASK_16.task_id,
            f"Award document linked: {instance.award_doc_id}",
            f"award:{instance.bid_id}:{instance.award_doc_id}",
        )


SPEC = tasks.TaskSpec(
    TASK_16, "Compare the award with the submitted bid", (10,), (MANAGER,), "differences", input_16
)


def load() -> None:
    """Called from apps.py: registers EST-16 and its record writer."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_16.task_id] = write_16
