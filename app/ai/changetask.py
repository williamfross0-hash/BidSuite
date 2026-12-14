"""AI task EST-17 Change impact (design 7.8, 7.13, 10.2a, 10.4; block B74b).

7.8: "EST-17 Change impact proposes, for one contract change, the affected requirements,
Item IDs, packages and clauses with citations (7.13), accepted by the Contracts Lead." 7.13:
"Effects: affected T1 rows, Item IDs, packages and schedule, proposed by AI task EST-17 and
accepted by the Contracts Lead."

- Offer, never a call: recording a contract change (app.estimating.contractchange) offers
  EST-17 for it (offer_on_change, apps.py; source change:<bid>:<CC-no>:<n>); offer_impact()
  asks again. The Contracts Lead runs it from the offer. A button start names no change, so
  the gate slot "change" is Unknown and stops the call (as PUR-06).
- Input (10.2a slots): the bid, the change (number, source, description, status, clause T1
  row, notice deadline), the T1 rows, the Item IDs and the packages of this bid. The change
  document itself is not sent: no file is attached to a change record yet.
- Accepting a row (Contracts Lead only, row by row in the Review panel) adds one
  contract_change_effect through changeeffects.add_effect with source "EST-17" and the row's
  citations. A rejected row adds nothing. Nothing here sets a status, an approval or a price.

TODO(design): 7.13 / 7.8 name no source document for EST-17: a contract_change has no
attached file or text, so its description and the T1 rows are all the model reads; a citation
names a T1 row ID or a document the bid holds.
TODO(design): 7.8 gives no offer trigger for EST-17: one offer when a change is recorded.
TODO(design): 7.8 puts EST-17 on no bid step: step 10 (as EST-16) with the Contracts Lead.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.apps import apps

from app.ai import esttasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask, SlotSpec
from app.ai.esttemplates import ASSET, NO_TOTALS
from app.ai.models import CURRENT_START, AiOffer, AiTaskStart
from app.ai.prompting import TaskTemplate
from app.ai.schemas.estimating import ChangeImpactOut
from app.core.models import Item, User
from app.estimating import changeeffects
from app.estimating.models import Bid, ComplianceReq, ContractChange

CONTRACTS_LEAD = "Contracts Lead"
SOURCE = "EST-17"
TASK_ID = "EST-17"
NO_APPROVALS = (
    "Never change a status, approve anything or set a price: the Contracts Lead accepts the "
    "effects, and pricing is a new bid version of kind Change (7.13)."
)

EST_17 = TaskTemplate(
    template_id="TPL-EST-17",
    version="1.0",
    role="Contracts analyst working out what one change to an awarded contract affects",
    task=(
        "For the one contract change in the Change slot, propose the effects: the T1 "
        "requirement rows, Item IDs and packages it affects, the clause it alters, and any "
        "schedule effect, each with citations (7.13). The Contracts Lead accepts each."
    ),
    system_prompt_id=ASSET,
    schema=ChangeImpactOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, owner"),
        SlotSpec(
            "change",
            "Change",
            "contract_change (7.13): number, source, description, status, clause T1 row, "
            "notice deadline",
        ),
        SlotSpec("requirements", "T1 rows", "T1 compliance rows of this bid: ID, obligation"),
        SlotSpec("items", "Item IDs", "Item IDs of this bid with descriptions"),
        SlotSpec("packages", "Packages", "PO and subcontract packages of this bid"),
    ),
    gate_slots=frozenset({"change"}),
    task_rules=(
        "Propose an effect only where the change description or a cited T1 row supports it; "
        "kind is one of: T1 row, Item ID, Package, Clause, Schedule; ref is the T1 row ID, "
        "Item ID or package ID exactly as listed, or the schedule effect in words.",
        "Use kind Clause only for the T1 row of a clause the change alters, never for a "
        "clause it merely falls under; set change_no to the number in the Change slot.",
        "Never invent an ID: when nothing listed matches, say so in missing_inputs.",
        NO_APPROVALS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"change_no": "CC-0001", "kind": "Package", "ref": "PKG-001", '
        '"description": "SAMPLE added valves", "citations": [{"document_id": "D-900", '
        '"page": 3}]}',
    ),
)
TASK_17 = AiTask(TASK_ID, EST_17.template_id, ASSET, ChangeImpactOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {EST_17.template_id: EST_17}


def offer_impact(change: ContractChange) -> AiOffer:
    """Offer EST-17 for one change (no AI call, 7.8); one waiting offer at a time."""
    prefix = f"change:{change.bid_id}:{change.change_no}:"
    done = AiOffer.objects.filter(task_id=TASK_ID, source__startswith=prefix)
    waiting = done.filter(accepted_by=None).first()
    if waiting is not None:
        return waiting
    return tasks.offer(
        change.bid, TASK_ID, f"Contract change {change.change_no}", f"{prefix}{done.count() + 1}"
    )


def offer_on_change(sender: object, instance: ContractChange, created: bool, **_: object) -> None:
    """post_save on ContractChange: a recorded change offers EST-17 (7.8)."""
    if created:
        offer_impact(instance)


def _offered_change(bid: Bid) -> ContractChange | None:
    """The change of the offer this start accepted (None for a button start)."""
    start_pk = CURRENT_START.get()
    if start_pk is None:
        return None
    start = AiTaskStart.objects.filter(pk=start_pk).select_related("offer").first()
    source = start.offer.source if start and start.offer else ""
    prefix = f"change:{bid.bid_id}:"
    if not source.startswith(prefix):
        return None
    number = source[len(prefix) :].rsplit(":", 1)[0]
    return ContractChange.objects.filter(bid=bid, change_no=number).first()


def input_17(bid: Bid) -> AiInput:
    slots: dict[str, object] = {"bid": esttasks._bid(bid), "change": None}
    categories = esttasks._categories(bid, [])
    change = _offered_change(bid)
    if change is None:
        return AiInput(slots=slots, categories=categories)  # Unknown change: gate stops it
    package = apps.get_model("purchasing", "PoPackage")
    slots |= {
        "change": {
            "change_no": change.change_no,
            "source": change.source,
            "description": change.description,
            "status": change.status,
            "clause_req_id": change.clause_req_id or None,
            "notice_due": change.notice_due.isoformat() if change.notice_due else None,
        },
        "requirements": [
            {"req_id": r.req_id, "obligation": r.obligation}
            for r in ComplianceReq.objects.filter(bid=bid).order_by("req_id")
        ],
        "items": [
            {"item_id": i.item_id, "description": i.description}
            for i in Item.objects.filter(bid_id=bid.bid_id).order_by("item_id")
        ],
        "packages": [
            {"package_id": p.package_id, "kind": p.kind, "title": p.title or None}
            for p in package.objects.filter(bid=bid).order_by("package_id")
        ],
    }
    return AiInput(slots=slots, categories=categories)


def write_17(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted (or edited) EST-17 row becomes one contract_change_effect."""
    number = str(row.get("change_no") or "")
    change = ContractChange.objects.filter(bid=bid, change_no=number).first()
    if change is None:
        raise tasks.DecisionRefused(f"{number or '(blank)'} is not a contract change of this bid")
    citations = [dict(c) for c in row.get("citations") or []]
    try:
        changeeffects.add_effect(
            change,
            str(row["kind"]),
            str(row["ref"]),
            by=user,
            description=str(row.get("description") or ""),
            source=SOURCE,
            citations=citations,
        )
    except changeeffects.EffectRefused as error:
        raise tasks.DecisionRefused(str(error)) from None


SPEC = tasks.TaskSpec(
    TASK_17,
    "Work out what a contract change affects",
    (10,),
    (CONTRACTS_LEAD,),
    "effects",
    input_17,
)


def load() -> None:
    """Called from apps.py: registers EST-17 and its record writer."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_17.task_id] = write_17
