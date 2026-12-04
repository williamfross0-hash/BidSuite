"""T7 quote leveling (block B22; design 7.4 quote_level and level_adjustment, 7.4b T7, 7.6).

- leveled(): Product 3 T7 Leveled Amount (column Y) = original + freight + tax + bond +
  adjustments, in 5.1 Tracked arithmetic (any Unknown input → Unknown, never 0).
- Original supplier quotes are never edited (CLAUDE.md 5; QuoteLevel.save refuses it):
  leveling is done only by separate level_adjustment rows, each with a basis.
- priced_in(): the 7.6 double-recovery "quote" place, registered with B21a's
  markups.register_priced_in("Quote", ...).

TODO(design): 7.4b T7 W "multiple adjustments are summed into W": with no adjustment rows,
W is Known zero ("no adjustments"), so a quote with none still levels (in the workbook a
blank W makes Y Unknown).
TODO(design): 7.6 names no T6 category for freight: a selected quote prices "Tax" and
"Bond" (T7 Tax, Bond) unless that amount is Not applicable or Known zero (an Unknown
amount still counts, as B21a counts T6 rows).
TODO(design): 7.4/7.4b give no rule on how many quotes may be selected per item or package.
"""

from collections.abc import Callable
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import QuerySet

from app.estimating import markups
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, LevelAdjustment, QuoteConflict, QuoteLevel
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

FORMULA = 'Y = IF(K="","",IF(COUNT(K,N,O,P,W)=5,K+N+O+P+W,"Unknown"))'
W_FORMULA = "W = the sum of this quote's level adjustments (7.4b), bases listed in X"
SOURCE = "Calculated on T7 (7.4b Y)"
NO_ADJUSTMENTS = "no adjustments on T7"
PRICED = {"tax": "Tax", "bond": "Bond"}  # T7 column → T6 category (7.6 double recovery)
YN = {"Y": True, "N": False}

type SelectionGuard = Callable[[QuoteLevel], str | None]
_guards: list[SelectionGuard] = []


def register_selection_guard(fn: SelectionGuard | None) -> None:
    """B55a's ROM check: fn(row) → a message when selecting the quote needs a selection
    reason (7.4g §5, AT-ROM4), or None. None clears."""
    _guards.clear()
    if fn is not None:
        _guards.append(fn)


def _t(row: Any, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def adjustments(row: QuoteLevel) -> list[LevelAdjustment]:
    """The quote's adjustment rows (prefetched on the grid, one query otherwise)."""
    if row._state.adding:
        return list(LevelAdjustment.objects.filter(bid_id=row.bid_id, level_id=row.level_id))
    return sorted(row.adjustments.all(), key=lambda a: a.adj_id)


def adjustment_total(found: list[LevelAdjustment]) -> Tracked:
    """T7 W: every adjustment summed with total() (5.1); none = Known zero."""
    if not found:
        return Tracked.known_zero(NO_ADJUSTMENTS)
    return total(_t(a, "amount") for a in found).as_tracked()


def leveled(row: QuoteLevel) -> Tracked:
    """T7 Y = K + N + O + P + W; Unknown when any of the five is Unknown (5.1)."""
    parts = [_t(row, n) for n in ("original_amount", "freight", "tax", "bond")]
    result = total([*parts, adjustment_total(adjustments(row))]).as_tracked()
    if result.value is None:
        return Tracked(None, result.marker, SOURCE, reason=result.reason)
    return Tracked(result.value, result.marker, SOURCE).rounded()


def _tagged(bid_id: Any) -> QuerySet[QuoteConflict]:
    """5.6 (B60b): the bid's quotes tagged possible conflict and not yet cleared."""
    return QuoteConflict.objects.filter(bid_id=bid_id, cleared_by__isnull=True)


def prepare(row: QuoteLevel) -> None:
    """The T7 grid's prepare hook: Y/N to the boolean columns, then T7 Y."""
    for name in ("internal_pfc_quote", "selected"):
        value: object = getattr(row, name)
        if isinstance(value, str):
            setattr(row, name, YN.get(value))
    setattr(row, "leveled_amount", leveled(row))  # noqa: B010 (TrackedField property)
    if row.selected is True and _tagged(row.bid_id).filter(level_id=row.level_id).exists():
        raise GridInputError(  # 5.6, B60b: app.estimating.ethics
            {"selected": "Tagged possible conflict / improperly received: the Ethics "
             "Reviewer must clear it before it is used in pricing (5.6)"}
        )  # fmt: skip
    if row.selected is True and not row.selection_reason.strip():
        for guard in _guards:
            message = guard(row)
            if message:
                raise GridInputError({"selection_reason": message})


def relevel(bid: Bid, level_id: str, by: Any) -> None:
    """Works T7 Y out again after an adjustment changed (one save, change-logged)."""
    row = QuoteLevel.objects.get(bid=bid, level_id=level_id)
    row.updated_by = by
    prepare(row)
    row.save()


def save_adjustment(
    bid: Bid, user: Any, adj_id: str, values: dict[str, Any], row: LevelAdjustment | None
) -> LevelAdjustment:
    """The adjustment grid's save hook: saves the row and re-levels its quote together.
    A saved adjustment keeps its Level ID (7.4 level_adjustment.level_id NOT NULL)."""
    if row is None:
        row = LevelAdjustment(bid=bid, adj_id=adj_id, created_by=user)
    elif values["level_id"] != row.level_id:
        raise GridInputError({"level_id": "an adjustment stays with its quote once saved"})
    else:
        row.updated_by = user
    for name, value in values.items():
        setattr(row, name, value)
    try:
        with transaction.atomic():
            row.save()
            relevel(bid, row.level_id, user)
    except (IntegrityError, ValueError) as exc:
        raise GridInputError({"": f"refused by the database: {exc}"}) from exc
    return row


def priced_in(bid: Bid) -> set[str]:
    """7.6 quote place: the T6 categories the bid's selected quotes price (one query)."""
    found: set[str] = set()
    selected = QuoteLevel.objects.filter(bid=bid, selected=True)
    tagged = _tagged(bid.bid_id).values("level_id")
    for row in selected.exclude(level_id__in=tagged):  # 5.6: a tagged quote is not in pricing
        for column, category in PRICED.items():
            if _t(row, column).marker not in (Marker.NOT_APPLICABLE, Marker.KNOWN_ZERO):
                found.add(category)
    return found


def load() -> None:
    """Called by apps.py: register the 7.6 double-recovery quote place."""
    markups.register_priced_in("Quote", priced_in)
