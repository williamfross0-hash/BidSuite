"""AI tasks EST-09 Leveling compare, EST-10 Basis draft and EST-11 Challenge (design 7.8 rows
EST-09 to EST-11, 10.2a; block B30b).

Each task registers its TaskSpec (B28b) and runs only through tasks.start_task (or an
accepted offer). When a person accepts a row:

- EST-09 (Estimator, step 5): an Adjustment becomes a 7.4 level_adjustment row through the
  T7 adjustments grid (its basis required; B22 re-levels the quote); a Gap or Overlap is
  added to the quote's T7 Gap/Overlap Note. Never Selected, Selection Reason, Gap Owner or
  the original quote: the Estimator alone selects (7.8).
- EST-10 (Estimator, step 6): the narrative becomes the T5 line's Basis Notes.
- EST-11 (Second Reviewer, step 7): rows stay accepted Review rows (no record named);
  effect() works out each row's variance or sensitivity effect in code (10.4 3).

No task sets an approval, a status, a selection or a price; the model totals nothing.

TODO(design): 7.8 EST-09 "Extracted quotes for one package" vs 5.5 "never included in AI
requests about another supplier" (B09 require_supplier_scope refuses any request carrying a
quote of a supplier other than the one it is about): EST-09 levels one quote at a time
against its package's T5 scope; no other supplier's quote, price or name is sent (5.6).
Comparing the quotes side by side and selecting stay with the Estimator.
TODO(design): 7.8 lists no offer for EST-09; its "an event makes a task useful" rule is
used: a new T7 quote row offers EST-09 for that quote (source level:<bid>:<level_id>).
TODO(design): 7.8 EST-09 "Gaps, overlaps": T7 Gap/Overlap Note is the record; an accepted
note is appended to any note already there, never replacing it.
TODO(design): 7.8 EST-10 "Basis-of-estimate narrative" names no record: T5 Basis Notes (the
7.9 basis-of-estimate sheet), replaced by the accepted (or edited) text. T5 values carried
from a selected quote are sent as the estimate's own values, not as quotes.
TODO(design): 7.8 EST-11 "Estimate, history": 7.4e historical_cost is not built, so the
history slot is Unknown and variances come in as missing inputs. "Variance list,
sensitivity cases" have no record (step 7 "sensitivity results"): Review rows only.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.ai import esttasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask
from app.ai.esttemplates import ASSET, EST_09, EST_10, EST_11
from app.ai.midtasks import ESTIMATOR, _amount
from app.ai.models import CURRENT_START, AiTaskStart
from app.ai.schemas.estimating import BasisOut, ChallengeOut, LevelOut
from app.ai.steponetasks import _plain
from app.core.contracts import Designation
from app.estimating.grids import GRIDS, GridInputError, raw, save_row
from app.estimating.models import EstimateLine, LevelAdjustment, QuoteLevel
from app.estimating.reconcile import tracked
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

SECOND_REVIEWER = Designation.SECOND_REVIEWER.value
TASK_09 = AiTask("EST-09", EST_09.template_id, ASSET, LevelOut, False, CATEGORY_ORDER[-1])
TASK_10 = AiTask("EST-10", EST_10.template_id, ASSET, BasisOut, False, CATEGORY_ORDER[-1])
TASK_11 = AiTask("EST-11", EST_11.template_id, ASSET, ChallengeOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {t.template_id: t for t in (EST_09, EST_10, EST_11)}
QUOTE_FIELDS = (
    "level_id", "item_id", "work_package", "bidder", "quote_ref", "quote_date", "as_of",
    "expires", "addenda_ack", "original_amount", "scope_in", "scope_out", "freight", "tax",
    "bond", "alternates", "lead_time", "flowdown_exceptions",
)  # fmt: skip
LINE_FIELDS = (
    "item_id", "bid_item", "work_package", "cost_code", "description", "qty", "unit",
    "quantity_source", "prod_rate", "prod_basis", "labor_hours", "wage_class",
    "wage_decision", "base_rate", "fringe", "burden_pct", "labor_cost", "mat_unit_cost",
    "mat_quote_id", "mat_asof", "mat_cost", "equip_id", "equip_hours", "equip_rate",
    "equip_cost", "sub_level_id", "sub_cost", "odc", "direct_cost", "basis_notes",
    "confidence", "marker",
)  # fmt: skip


def _record(row: object, names: tuple[str, ...]) -> dict[str, object]:
    """A record as JSON: Tracked stays {"value", "marker"}; a blank text is Unknown (None)."""
    out: dict[str, object] = {}
    for name in names:
        value = _plain(getattr(row, name))
        out[name] = None if value == "" else value
    return out


def _lines(bid: Bid, **where: object) -> list[dict[str, object]]:
    rows = EstimateLine.objects.filter(bid=bid, **where).order_by("item_id")
    return [_record(e, LINE_FIELDS) for e in rows]


def _offered_level(bid: Bid) -> QuoteLevel | None:
    """The T7 quote of the offer this start accepted (None for a button start)."""
    start_pk = CURRENT_START.get()
    if start_pk is None:
        return None
    start = AiTaskStart.objects.filter(pk=start_pk).select_related("offer").first()
    source = start.offer.source if start and start.offer else ""
    prefix = f"level:{bid.bid_id}:"
    if not source.startswith(prefix):
        return None
    return QuoteLevel.objects.filter(bid=bid, level_id=source[len(prefix) :]).first()


def input_09(bid: Bid) -> AiInput:
    """One quote, its package's T5 lines and its own adjustments; never another quote."""
    level = _offered_level(bid)
    slots: dict[str, object] = {
        "bid": esttasks._bid(bid),
        "quote": None,
        "package": None,
        "adjustments": [],
    }  # Unknown quote: the gate slot stops the call
    categories = esttasks._categories(bid, [])
    if level is None:
        return AiInput(slots=slots, categories=categories)
    supplier = level.bidder or f"bidder of {level.level_id} (Unknown)"
    slots["quote"] = _record(level, QUOTE_FIELDS)
    if level.work_package:
        slots["package"] = _lines(bid, work_package=level.work_package)
    slots["adjustments"] = [
        _record(a, ("adj_id", "description", "amount", "basis"))
        for a in LevelAdjustment.objects.filter(bid=bid, level_id=level.level_id).order_by("adj_id")
    ]
    return AiInput(
        slots=slots,
        categories=categories | {InformationCategory.PROPRIETARY_QUOTES},
        supplier=supplier,
        quote_suppliers=(supplier,),
    )


def input_10(bid: Bid) -> AiInput:
    slots = {"bid": esttasks._bid(bid), "lines": _lines(bid)}
    return AiInput(slots=slots, categories=esttasks._categories(bid, []))


def input_11(bid: Bid) -> AiInput:
    # history: 7.4e historical_cost is not built (Unknown, not a gate slot).
    slots = {"bid": esttasks._bid(bid), "lines": _lines(bid), "history": None}
    return AiInput(slots=slots, categories=esttasks._categories(bid, []))


def _edit(key: str, bid: Bid, user: User, row: Any, changes: Mapping[str, str]) -> None:
    """Saves an existing grid row with only `changes` changed (every register rule kept)."""
    grid = GRIDS[key]
    data = {c.name: raw(row, c) for c in grid.columns if c.kind != "formula"} | dict(changes)
    try:
        save_row(grid, bid, user, data, row=row)
    except GridInputError as error:
        raise tasks.DecisionRefused(
            f"The {grid.title} ({grid.template}) refused it: {error}"
        ) from None


def write_09(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An Adjustment becomes a level_adjustment row; a Gap or Overlap is added to the T7
    Gap/Overlap Note. The selection and the original quote are never touched."""
    level = QuoteLevel.objects.filter(bid=bid, level_id=row["level_id"]).first()
    if level is None:
        raise tasks.DecisionRefused(f"No quote (T7) row {row['level_id']}")
    description = (row.get("description") or "").strip()
    if row["kind"] != "Adjustment":
        note = f"{row['kind']}: {description}"
        old = level.gap_note.strip()
        _edit("quotes", bid, user, level, {"gap_note": f"{old}; {note}" if old else note})
        return
    if not (row.get("basis") or "").strip():
        raise tasks.DecisionRefused("An adjustment needs its basis")
    data = {
        "adj_id": row.get("adj_id") or "",
        "level_id": level.level_id,
        "description": description,
        "amount": _amount("amount", row.get("amount") or {}),
        "basis": row["basis"],
    }
    esttasks._save("level-adjustments", bid, user, data)


def write_10(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted narrative becomes the T5 line's Basis Notes."""
    line = EstimateLine.objects.filter(bid=bid, item_id=row["item_id"]).first()
    if line is None:
        raise tasks.DecisionRefused(f"No estimate (T5) line for item {row['item_id']}")
    _edit("estimate", bid, user, line, {"basis_notes": row["basis_notes"].strip()})


def _tracked(value: Mapping[str, Any] | None) -> Tracked:
    """A proposed TrackedOut as a Tracked; no value = Unknown."""
    if not value or value.get("value") is None:
        return Tracked.unknown("not given")
    return Tracked(Decimal(value["value"]), Marker(value.get("marker") or Marker.NONE.value))


def effect(bid: Bid, row: Mapping[str, Any]) -> Tracked:
    """The program's effect of one EST-11 row (10.4 3; Unknown spreads, never 0):
    Variance = the T5 column value - the benchmark; Sensitivity = change × Σ direct cost of
    the listed lines (total()). A missing line or column gives Unknown."""
    ids = list(row.get("item_ids") or [])
    lines = {e.item_id: e for e in EstimateLine.objects.filter(bid=bid, item_id__in=ids)}
    if not ids or len(lines) != len(set(ids)):
        return Tracked.unknown("an Item ID is not on the estimate")
    if row["kind"] == "Variance":
        column = row.get("column") or ""
        names = {f.name for f in EstimateLine._meta.get_fields()}
        if len(ids) != 1 or f"{column}_m" not in names:
            return Tracked.unknown("Variance needs one Item ID and a T5 Tracked column")
        return tracked(lines[ids[0]], column) - _tracked(row.get("benchmark"))
    cost = total(tracked(lines[i], "direct_cost") for i in sorted(set(ids))).as_tracked()
    return cost * _tracked(row.get("change"))


def offer_on_level(sender: object, instance: QuoteLevel, created: bool, **_: object) -> None:
    """post_save on QuoteLevel: a new T7 quote offers EST-09 for it (7.8). No AI call."""
    if created:
        tasks.offer(
            instance.bid,
            TASK_09.task_id,
            f"New quote to level: {instance.level_id} {instance.work_package}".strip(),
            f"level:{instance.bid_id}:{instance.level_id}",
        )


SPECS = (
    tasks.TaskSpec(TASK_09, "Level the quote", (5,), (ESTIMATOR,), "findings", input_09),
    tasks.TaskSpec(TASK_10, "Draft the basis of estimate", (6,), (ESTIMATOR,), "notes", input_10),
    tasks.TaskSpec(
        TASK_11, "Challenge the estimate", (7,), (SECOND_REVIEWER,), "findings", input_11
    ),
)


def load() -> None:
    """Called from apps.py: registers the three tasks and the EST-09/EST-10 writers."""
    for spec in SPECS:
        tasks.register(spec)
    tasks.WRITERS[TASK_09.task_id] = write_09
    tasks.WRITERS[TASK_10.task_id] = write_10
