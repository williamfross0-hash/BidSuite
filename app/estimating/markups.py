"""T6 indirects and markups and the 7.6 price checks (block B21a; design 7.4 markup,
7.4b T6, 7.6).

- amount(): Product 3 T6 Calculated Amount (column I): Fixed → E; % of Cost → E×F;
  Per Duration → E×G; any missing input → Unknown (5.1 Tracked arithmetic).
- price_summary(): 7.6 "Markup on cost vs margin on revenue are separate fields; the
  program shows both: selling price = cost × (1 + markup) and margin = (price − cost) ÷
  price." cost = T5 direct cost + T6 indirects; markup = T6 markups ÷ cost.
- double_recovery(): 7.6 "Double-recovery check flags any cost category priced in more
  than one of: quote, labor burden, indirect, markup."

TODO(design): 7.6 names "indirect" and "markup" as separate places but T6 holds both: the
categories Overhead and Fee are markup, the other nine are indirects (MARKUP_CATEGORIES).
TODO(design): a "Margin on Revenue" row is recorded; its amount still follows the T6
formula (a margin rate on price would make the price circular).
TODO(design): nothing records what labor burden % covers, so the burden place is Not
verified until a probe is registered; the quote place waits for T7 (B22), which calls
register_priced_in("Quote", probe). A category counts as priced in a place when a row's
amount is not Not applicable or Known zero (an Unknown amount still counts).
TODO(design): 7.6 names no gate for these checks: they are QA results that do not hold
the bid. OCIP/CCIP removal (7.6) is not built: "enrolled" is recorded only.
TODO(design): T6 rows are not prefilled from the bid's company markup-bases snapshot
(7.4, 7.4b and 7.6 do not say how).
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Exists, OuterRef

from app.estimating import estimate, evaluation
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, CostSummary, Markup
from app.rules.contracts import CENT, Marker, NotApplicableFactor
from app.rules.tracked import Total, Tracked, total

MARKUP_CATEGORIES = frozenset({"Overhead", "Fee"})  # TODO(design): see the module notes
PLACES = ("Quote", "Labor burden", "Indirect", "Markup")  # 7.6, in its order
ONE = Tracked(Decimal(1), Marker.NONE, source_ref="constant")
HUNDRED = Tracked(Decimal(100), Marker.NONE, source_ref="constant")
FORMULA = (
    'I = IF(A="","",IF(C="Fixed",IF(ISNUMBER(E),E,"Unknown"),IF(C="% of Cost",'
    'IF(COUNT(E,F)=2,E*F,"Unknown"),IF(C="Per Duration",IF(COUNT(E,G)=2,E*G,"Unknown"),'
    '"Unknown"))))'
)
SOURCE = "Calculated on T6 (7.4b I)"
INDIRECT_LABEL = "Indirects (T6)"
MARKUP_LABEL = "Markups (T6)"
PRICE_LABEL = "Selling price (T5 + T6, 7.6)"
CHECK_MARGIN = "7.6-MM"
CHECK_RECOVERY = "7.6-DR"

type PricedIn = Callable[[Bid], set[str]]  # the T6 categories a place prices, for a bid
_PRICED_IN: dict[str, PricedIn] = {}


def amount(basis: str, rate: Tracked, base: Tracked, duration: Tracked) -> Tracked:
    """T6 Calculated Amount. Not applicable as a factor is refused (5.1)."""
    try:
        if basis == "Fixed":
            result = rate
        elif basis == "% of Cost":
            result = rate * base
        elif basis == "Per Duration":
            result = rate * duration
        else:
            return Tracked.unknown(f"basis {basis!r} is not on the T6 Basis list")
    except NotApplicableFactor as exc:
        column = "base_amount" if basis == "% of Cost" else "duration"
        raise GridInputError({column: f"Not applicable cannot be a factor (5.1): {exc}"}) from exc
    if result.value is None:
        return (
            result
            if result.marker is not Marker.UNKNOWN
            else Tracked.unknown(f"an input of the {basis} formula is Unknown")
        )
    return Tracked(result.value, result.marker, SOURCE, reason=result.reason).rounded()


type BaseSource = Callable[[Markup], Tracked | None]
_base_sources: list[BaseSource] = []


def register_base_source(fn: BaseSource | None) -> None:
    """B136 (repricing): fn(row) → the base of a % of Cost row that names where it comes
    from (Markup.base_from), or None to keep the typed base."""
    _base_sources.clear()
    if fn is not None:
        _base_sources.append(fn)


type DurationSource = Callable[[Markup], Tracked | None]
_duration_sources: list[DurationSource] = []


def register_duration_source(fn: DurationSource | None) -> None:
    """B60b's activity schedule: fn(row) → the duration a Per Duration line references
    (7.4e activity_id or the schedule total), or None to keep the typed duration."""
    _duration_sources.clear()
    if fn is not None:
        _duration_sources.append(fn)


def prepare(row: Markup) -> None:
    """The T6 grid's prepare hook: Y/N to the boolean column, the referenced schedule
    duration (7.4e), then the formula column."""
    enrolled: object = row.ocip_enrolled
    if isinstance(enrolled, str):
        row.ocip_enrolled = {"Y": True, "N": False}.get(enrolled)
    for source in _duration_sources:
        found = source(row)
        if found is not None:
            setattr(row, "duration", found)  # noqa: B010 (TrackedField property)
    for base_source in _base_sources:
        base = base_source(row)
        if base is not None:
            setattr(row, "base_amount", base)  # noqa: B010 (TrackedField property)
    value = amount(
        row.basis,
        getattr(row, "rate"),  # noqa: B009
        getattr(row, "base_amount"),  # noqa: B009
        getattr(row, "duration"),  # noqa: B009
    )
    setattr(row, "amount", value)  # noqa: B010 (TrackedField property)


def rows(bid: Bid) -> list[Markup]:
    """Each row also says whether the bid is priced another way (by_summary, 7.15.3), so that
    asking needs no query of its own (11.6)."""
    used = CostSummary.objects.filter(bid=OuterRef("bid"), in_use=True)
    return list(
        Markup.objects.filter(bid=bid).annotate(by_summary=Exists(used)).order_by("markup_id")
    )


# CS2d (7.15.3): fn(bid) -> what takes the place of the T6 indirects and markups, or None.
type PriceParts = Callable[[Bid], tuple[list[Tracked], list[Tracked]] | None]
_price_parts: list[PriceParts] = []


def register_price_parts(fn: PriceParts | None) -> None:
    _price_parts.clear()
    if fn is not None:
        _price_parts.append(fn)


def _replaced(bid: Bid, found: list[Markup]) -> tuple[list[Tracked], list[Tracked]] | None:
    if found and not found[0].by_summary:  # type: ignore[attr-defined]  # from rows()
        return None
    return next((made for fn in _price_parts if (made := fn(bid)) is not None), None)


def _parts(bid: Bid) -> tuple[list[Tracked], list[Tracked]]:
    """The amounts of the indirects and of the markups in this bid's price."""
    found = rows(bid)
    replaced = _replaced(bid, found)
    if replaced is not None:
        return replaced
    out: tuple[list[Tracked], list[Tracked]] = ([], [])
    for r in found:
        out[r.category in MARKUP_CATEGORIES].append(getattr(r, "amount"))  # noqa: B009
    return out


@dataclass(frozen=True)
class PriceSummary:
    """7.6 markup on cost and margin on revenue, kept as separate fields (fractions)."""

    direct: Total  # T5 Total Direct Cost
    indirects: Total
    markups: Total
    cost: Tracked  # direct + indirects
    markup: Tracked  # markups ÷ cost
    price: Tracked  # cost × (1 + markup)
    margin: Tracked  # (price − cost) ÷ price


def price_summary(bid: Bid) -> PriceSummary:
    """Two queries (T5 lines, T6 rows); Unknown spreads, division by zero is Unknown."""
    direct = estimate.direct_cost_total(bid)
    indirects, marks = (total(amounts) for amounts in _parts(bid))
    cost = total([direct.as_tracked(), indirects.as_tracked()]).as_tracked()
    markup_amount = marks.as_tracked()
    if markup_amount.marker is Marker.NOT_APPLICABLE:
        markup_amount = Tracked.known_zero("every markup row is Not applicable")
    try:
        markup = markup_amount / cost
        price = cost * (ONE + markup)
        margin = (price - cost) / price
    except NotApplicableFactor:
        markup = price = margin = Tracked.unknown("cost is Not applicable (5.1 divisor)")
    return PriceSummary(direct, indirects, marks, cost, markup, price, margin)


def _percent(t: Tracked) -> str:
    if t.value is None:
        return str(t.marker.value)
    shown = (t * HUNDRED).rounded(CENT)
    note = " (Not verified)" if t.marker is Marker.NOT_VERIFIED else ""
    return f"{shown.value}%{note}"


def _money(t: Tracked) -> str:
    return str(t.marker.value) if t.value is None else f"{t.rounded(CENT).value}"


def markup_vs_margin(bid: Bid) -> TestResult:
    """QA 7.6-MM: shows markup on cost and margin on revenue side by side."""
    s = price_summary(bid)
    shown = (
        f"cost {_money(s.cost)}",
        f"markup on cost {_percent(s.markup)}",
        f"selling price {_money(s.price)}",
        f"margin on revenue {_percent(s.margin)}",
    )
    if s.markup.value is None or s.margin.value is None:
        why = s.cost.reason or s.markup.reason or s.margin.reason or "an input is Unknown"
        return TestResult(Outcome.NOT_VERIFIED, (*shown, why))
    return TestResult(Outcome.PASSED, shown)


def register_priced_in(place: str, probe: PricedIn | None) -> None:
    """For the blocks that own a 7.6 place: T7 (B22) registers "Quote"; whoever records what
    labor burden covers registers "Labor burden". None removes the probe (tests)."""
    if place not in PLACES[:2]:
        raise ValueError(f"{place!r}: T6 itself supplies Indirect and Markup")
    if probe is None:
        _PRICED_IN.pop(place, None)
    else:
        _PRICED_IN[place] = probe
    evaluation.unregister(None, "")  # removes no total; marks every cached result stale


def _priced(t: Tracked) -> bool:
    return t.marker not in (Marker.NOT_APPLICABLE, Marker.KNOWN_ZERO)


def double_recovery(bid: Bid) -> TestResult:
    """QA 7.6-DR: one query for T6 plus one per registered probe (never one per row)."""
    places: dict[str, set[str]] = {p: set() for p in PLACES}
    for r in rows(bid):
        if r.by_summary:  # type: ignore[attr-defined]  # 7.15.3: not in the price
            continue
        if _priced(getattr(r, "amount")):  # noqa: B009
            places["Markup" if r.category in MARKUP_CATEGORIES else "Indirect"].add(r.category)
    missing = []
    for place in PLACES[:2]:
        probe = _PRICED_IN.get(place)
        if probe is None:
            missing.append(f"{place}: Not verified (what it prices is not recorded yet)")
        else:
            places[place] = probe(bid)
    flagged = [
        f"{category}: priced in {', '.join(p for p in PLACES if category in places[p])}"
        for category in sorted({c for found in places.values() for c in found})
        if sum(category in found for found in places.values()) > 1
    ]
    if flagged:
        return TestResult.failed([*flagged, *missing])
    if missing:
        return TestResult.not_verified("; ".join(missing))
    return TestResult.passed()


def load() -> None:
    """Called by apps.py: the T6 totals and the two 7.6 QA checks (B18b service)."""
    evaluation.register_total(INDIRECT_LABEL, lambda bid: total(_parts(bid)[0]))
    evaluation.register_total(MARKUP_LABEL, lambda bid: total(_parts(bid)[1]))
    evaluation.register_total(
        PRICE_LABEL,
        lambda bid: total(
            [
                *(getattr(line, "direct_cost") for line in estimate.lines(bid)),  # noqa: B009
                *(amount for amounts in _parts(bid) for amount in amounts),
            ]
        ),
    )
    evaluation.register(
        evaluation.Kind.QA, CHECK_MARGIN, markup_vs_margin,
        name="Markup on cost vs margin on revenue (7.6)", holds=False,
    )  # fmt: skip
    evaluation.register(
        evaluation.Kind.QA, CHECK_RECOVERY, double_recovery,
        name="Double-recovery check (7.6)", holds=False,
    )  # fmt: skip
