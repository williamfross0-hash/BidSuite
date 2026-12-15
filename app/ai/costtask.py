"""AI task EST-21 Cost codes (design 7.8, 7.4b T5, 4B, 4D.3, 6.2, 10.2a, 10.4; block B78b).

7.8: "EST-21 Cost codes | 4-6 | Takeoff and estimate lines with no cost code; the bid's
cost-code list (4B) | Proposed cost code per line, chosen only from the list; a line it cannot
match stays Unknown | Estimator" and "lines without a cost code offer EST-21 ... EST-21 may
choose only a code from the bid's cost-code list". AT-E34.

- The bid's list: the company cost-code list of the version chosen at takeoff intake (8.1,
  6.2 takeoff_intake.cost_code_version) once the intake is complete, else the company list in
  effect (4D.3). No list loaded (CSI divisions assumed, MasterFormat with no list) = Unknown:
  the gate slot "codes" stops the call.
- The schema check (CostCodeRow) refuses a code outside that list inside the gateway: the
  validator reads the list of the bid whose start is running (CURRENT_START); one schema retry
  (10.4), then the task fails. The writer checks again for a person's edit.
- Offer, never a call: saving a T5 line with no cost code offers EST-21 while no EST-21 offer
  of the bid is open (source cost-codes:<bid>:<n>).
- Accepting a row (Estimator) writes the code on the T5 line through estimate.save_line (every
  formula worked out again, change-logged). A row with no code changes nothing: the line stays
  Unknown. A line that already holds a code is never changed here.

TODO(design): 7.8 names "takeoff and estimate lines": only T5 estimate lines are read and
written. Takeoff detail lines (8.2) have no service that sets a cost code alone, and app/takeoff
is outside this block.
TODO(design): "the bid's cost-code list" where the takeoff intake is not complete: the company
list in effect now.
TODO(design): 7.8 gives no record for an accepted code other than the line: the T5 cost_code
column (7.4b "Cost code from the company system").
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.ai import esttasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask, SlotSpec
from app.ai.esttemplates import ASSET, NO_STATUS, NO_TOTALS
from app.ai.models import CURRENT_START, AiOffer, AiTaskStart
from app.ai.prompting import TaskTemplate
from app.ai.schemas import estimating as schemas
from app.ai.schemas.estimating import CostCodesOut
from app.core import costcodes
from app.core.models import CostCode, User
from app.estimating import estimate
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, EstimateLine
from app.takeoff.models import TakeoffIntake

ESTIMATOR = "Estimator"
TASK_ID = "EST-21"

EST_21 = TaskTemplate(
    template_id="TPL-EST-21",
    version="1.0",
    role="Estimator assigning cost codes to estimate lines",
    task=(
        "For each line in the Lines slot, propose one cost code from the Cost codes slot "
        "that fits its description, or leave cost_code empty when none fits. The Estimator "
        "accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=CostCodesOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, owner"),
        SlotSpec("codes", "Cost codes", "the bid's cost-code list (4B): code and title"),
        SlotSpec("lines", "Lines", "T5 lines with no cost code: Item ID, description, package"),
    ),
    gate_slots=frozenset({"codes", "lines"}),
    task_rules=(
        "Choose a cost code only from the Cost codes slot, copied exactly; a code not in the "
        "list fails the response.",
        "When no code fits a line, leave cost_code empty: the line stays Unknown.",
        "Set item_id to an Item ID in the Lines slot; one row per line, never a new line.",
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=('SAMPLE: {"item_id": "MP-EST-0001", "cost_code": "SAMPLE-22", "citations": []}',),
)
TASK_21 = AiTask(TASK_ID, EST_21.template_id, ASSET, CostCodesOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {EST_21.template_id: EST_21}


def code_list(bid: Bid) -> list[CostCode] | None:
    """The bid's cost-code list, or None (Unknown) when no list is loaded."""
    intake = TakeoffIntake.objects.filter(bid=bid, completed_at__isnull=False).first()
    version = intake.cost_code_version if intake is not None else None
    found = version.code_list if version is not None else costcodes.cost_code_system().code_list
    return None if found is None else list(found.codes.order_by("line"))


def _codes(bid: Bid) -> frozenset[str] | None:
    found = code_list(bid)
    return None if found is None else frozenset(c.code for c in found)


def _running_codes() -> frozenset[str] | None:
    """The schema check's list: that of the bid whose EST-21 start is running."""
    start_id = CURRENT_START.get()
    start = AiTaskStart.objects.filter(pk=start_id, task_id=TASK_ID).first() if start_id else None
    if start is None or start.bid is None:
        return None
    return _codes(start.bid) or frozenset()


def _uncoded(bid: Bid) -> list[EstimateLine]:
    return list(EstimateLine.objects.filter(bid=bid, cost_code="").order_by("item_id"))


def offer_on_line(sender: object, instance: EstimateLine, **_: object) -> None:
    """post_save on EstimateLine: a line with no cost code offers EST-21 (7.8) unless an
    EST-21 offer of the bid is still open. No AI call."""
    if instance.cost_code:
        return
    offers = AiOffer.objects.filter(task_id=TASK_ID, bid_id=instance.bid_id)
    if offers.filter(accepted_by__isnull=True).exists():
        return
    tasks.offer(
        instance.bid,
        TASK_ID,
        "Estimate lines without a cost code",
        f"cost-codes:{instance.bid_id}:{offers.count() + 1}",
    )


def input_21(bid: Bid) -> AiInput:
    codes = code_list(bid)
    lines = _uncoded(bid)
    slots: dict[str, object] = {
        "bid": esttasks._bid(bid),
        "codes": None if codes is None else [{"code": c.code, "title": c.title} for c in codes],
        "lines": [
            {
                "item_id": ln.item_id,
                "description": ln.description,
                "work_package": ln.work_package,
                "bid_item": ln.bid_item,
                "unit": ln.unit,
            }
            for ln in lines
        ]
        or None,  # no line without a code: nothing to propose (the gate stops the call)
    }
    return AiInput(slots=slots, categories=esttasks._categories(bid, []))


def _t(line: EstimateLine, name: str) -> Any:
    return getattr(line, name)


def write_21(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted row writes its code on the T5 line; no code = the line stays Unknown."""
    item_id = str(row.get("item_id") or "")
    line = EstimateLine.objects.filter(bid=bid, item_id=item_id).first()
    if line is None:
        raise tasks.DecisionRefused(f"{item_id or '(blank)'} has no T5 estimate line")
    code = costcodes.normalise(str(row.get("cost_code") or ""))
    if not code:
        return  # 7.8 "a line it cannot match stays Unknown"
    if line.cost_code:
        raise tasks.DecisionRefused(
            f"{item_id} already has cost code {line.cost_code}; change it in the T5 grid"
        )
    if code not in (_codes(bid) or frozenset()):
        raise tasks.DecisionRefused(f"cost code {code} is not in the bid's cost-code list")
    inputs = estimate.LineInputs(
        quantity_source=line.quantity_source,
        prod_rate=_t(line, "prod_rate"),
        mat_unit_cost=_t(line, "mat_unit_cost"),
        equip_hours=_t(line, "equip_hours"),
        equip_rate=_t(line, "equip_rate"),
        sub_cost=_t(line, "sub_cost"),
        odc=_t(line, "odc"),
        qty=_t(line, "qty") if line.quantity_source == "Calculated" else None,
        unit=line.unit,
        texts={**{k: getattr(line, k) for k in estimate.TEXT_COLUMNS}, "cost_code": code},
        business_unit=line.business_unit_id,
        estimator=line.estimator,
        mat_asof=line.mat_asof,
        equip_owned=line.equip_owned,
    )
    try:
        estimate.save_line(bid, item_id, inputs, by=user)
    except GridInputError as error:
        raise tasks.DecisionRefused(f"The T5 estimate refused it: {error}") from None


SPEC = tasks.TaskSpec(TASK_21, "Propose cost codes", (4, 5, 6), (ESTIMATOR,), "lines", input_21)


def load() -> None:
    """Called from apps.py: registers EST-21, its writer and the schema's list lookup."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_ID] = write_21
    schemas.COST_CODE_LIST[:] = [_running_codes]
