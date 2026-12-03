"""Pricing strategies: the 7.5 Protocol, its inputs, findings and registry (block B23).

Design 7.5 ("The bid's Q4 answer selects one strategy"), Appendix D2 (the pricing branches)
and 7.5b (the CostProposal strategy is registered with the 7.5 strategies). The strategies
themselves are in app.estimating.strategies. No model: the inputs come from tables later
blocks build (T10 bid-form lines, GMP breakdown, unresolved scope, cost proposal), so a
missing input stays Unknown here (5.1), never zero.

TODO(design): 7.5 names the strategy argument "BidContext"; app.estimating.acceptance
already has a BidContext (7.3), so this one is PricingContext.
TODO(design): 7.5 "The bid's Q4 answer selects one strategy": Q4 (bid_routing.q4_payment,
D1) is free text. context_for() selects a strategy only when the answer is exactly a
registered payment type; otherwise the payment type is Unknown.
TODO(design): 7.5 "hybrids compose several, one per bid line": needs a payment type per
bid-form line (T10, B24); not built.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from app.core.contracts import Designation
from app.estimating import markups
from app.estimating.models import Bid
from app.rules.contracts import Marker, NotApplicableFactor
from app.rules.tracked import Tracked, total


def unknown(what: str) -> Tracked:
    """A required input that has not been captured."""
    return Tracked.unknown(f"{what} Unknown")


def safe(calc: Callable[[], Tracked], what: str) -> Tracked:
    """5.1: a Not applicable factor is an error; the result is Unknown with the reason."""
    try:
        return calc()
    except NotApplicableFactor:
        return Tracked.unknown(f"{what}: a Not applicable value cannot be a factor (5.1)")


def product(*factors: Tracked, what: str) -> Tracked:
    """factors multiplied in 5.1 arithmetic; a Not applicable factor gives Unknown."""

    def calc() -> Tracked:
        out = factors[0]
        for f in factors[1:]:
            out = out * f
        return out

    return safe(calc, what)


class FindingKind(StrEnum):
    HOLD = "HOLD"
    ROUTE = "Route"  # to a designation (7.5 "CPPC flag -> Contracts Lead")
    NOT_VERIFIED = "Not verified"
    RISK = "Risk"  # to the T9 risk log (7.5 Unit price quantity variance)


@dataclass(frozen=True)
class Finding:
    kind: FindingKind
    message: str
    route_to: Designation | None = None

    @classmethod
    def hold(cls, message: str) -> Finding:
        return cls(FindingKind.HOLD, message)

    @classmethod
    def route(cls, message: str, to: Designation) -> Finding:
        return cls(FindingKind.ROUTE, message, to)

    @classmethod
    def not_verified(cls, message: str) -> Finding:
        return cls(FindingKind.NOT_VERIFIED, message)

    @classmethod
    def risk(cls, message: str) -> Finding:
        return cls(FindingKind.RISK, message)


# ---- inputs (each a 4D capture field, 7.5; names from the 7.5 code and D2) ----
@dataclass(frozen=True)
class BidformLine:
    line_id: str
    selling_price: Tracked  # allocated selling price for this bid line
    owner_qty: Tracked
    internal_qty: Tracked  # takeoff Quantity with Waste


@dataclass(frozen=True)
class GmpComponent:
    component: str  # one of GMP_COMPONENTS
    amount: Tracked


@dataclass(frozen=True)
class Allowance:
    name: str
    amount: Tracked
    in_gmp: bool


@dataclass(frozen=True)
class UnresolvedScope:
    scope_id: str
    owner: str
    treatment: str  # "Unknown" until decided


@dataclass(frozen=True)
class DesignBasis:
    """Drawing set and revision (7.5 GMP); maturity, delegated design, fee and contingency
    (7.5 design-build note, Est. 3.4)."""

    drawing_set: str = ""
    revision: str = ""
    maturity: str = ""
    delegated_design: str = ""
    design_fee: Tracked = field(default_factory=lambda: unknown("Design fee"))
    design_contingency: Tracked = field(default_factory=lambda: unknown("Design contingency"))


@dataclass(frozen=True)
class StoredFormula:
    """A contract formula kept as text with its source; never applied to the price (7.5)."""

    text: str
    source_ref: str = ""  # contract page or clause; blank = Not verified

    @property
    def verified(self) -> bool:
        return bool(self.text.strip() and self.source_ref.strip())


@dataclass(frozen=True)
class TmLabor:
    category: str
    loaded_rate: Tracked
    hours: Tracked


@dataclass(frozen=True)
class JocTask:
    task_id: str
    book_price: Tracked
    quantity: Tracked
    coefficient: Tracked


class Allowability(StrEnum):  # 7.5b
    ALLOWABLE = "Allowable"
    UNALLOWABLE = "Unallowable"
    NOT_VERIFIED = "Not verified"


@dataclass(frozen=True)
class Reimbursable:
    category: str
    amount: Tracked
    allowability: Allowability = Allowability.NOT_VERIFIED


@dataclass(frozen=True)
class CostLine:
    """One 7.5b cost element line; labor lines carry hours × rate already worked out."""

    element: str  # one of COST_ELEMENTS
    description: str
    amount: Tracked
    allowability: Allowability = Allowability.NOT_VERIFIED
    basis: str = ""
    rate_source: str | None = None  # None: no rate on this line; "" = a rate with no source


@dataclass(frozen=True)
class IndirectRate:
    name: str  # overhead, G&A …
    rate: Tracked  # fraction
    base: Tracked  # the stated base it applies to


GMP_COMPONENTS = ("Cost of work", "General conditions", "Fee", "Allowances", "Contingency")
COST_ELEMENTS = (
    "Direct labor",
    "Direct material",
    "Subcontracts",
    "Other direct costs",
    "Indirect costs",
    "Facilities capital cost of money",
    "Profit or fee",
)


@dataclass(frozen=True)
class PricingContext:
    """What a strategy reads. Every input defaults to Unknown or empty (not captured)."""

    payment_type: str = ""
    price: Tracked = field(default_factory=lambda: unknown("Selling price"))  # T5 + T6, 7.6
    cpppc_flag: bool = False
    design_build: bool = False
    design_basis: DesignBasis | None = None
    escalation_bearer: str = ""
    bidform_lines: tuple[BidformLine, ...] = ()
    rounding: Decimal | None = None  # the buyer's rounding step, e.g. Decimal("0.01")
    gmp_components: tuple[GmpComponent, ...] = ()
    allowances: tuple[Allowance, ...] = ()
    unresolved_scope: tuple[UnresolvedScope, ...] = ()
    gmp_contingency_owner: str = ""
    epa_formula: StoredFormula | None = None
    tm_labor: tuple[TmLabor, ...] = ()
    tm_materials: tuple[Tracked, ...] = ()
    material_handling: Tracked = field(default_factory=lambda: unknown("Material handling"))
    ceiling: Tracked = field(default_factory=lambda: unknown("Ceiling"))
    joc_book_edition: str = ""
    joc_book_verified: bool = False
    joc_nonprepriced_rules: str = ""
    joc_tasks: tuple[JocTask, ...] = ()
    reimbursables: tuple[Reimbursable, ...] = ()
    fee_basis: str = ""
    fee: Tracked = field(default_factory=lambda: unknown("Fee"))
    incentive_formula: StoredFormula | None = None  # target and share ratio
    cost_type_work: bool = False
    cost_lines: tuple[CostLine, ...] = ()
    indirect_rates: tuple[IndirectRate, ...] = ()
    fccm_claimed: bool = False
    data_requirement: str = ""  # "Certified", "Other data", "No data"; "" = Unknown
    data_currency_date: date | None = None

    def gmp(self, component: str) -> Tracked:
        """One GMP component's amount; several rows are totalled, none is Unknown."""
        found = [g.amount for g in self.gmp_components if g.component == component]
        return total(found).as_tracked() if found else unknown(f"GMP component {component}")


@dataclass(frozen=True)
class PricedLine:
    line_id: str
    unit_rate: Tracked
    extended: Tracked
    qty_variance: Tracked  # owner − internal


@dataclass(frozen=True)
class PricingResult:
    payment_type: str
    price: Tracked
    lines: tuple[PricedLine, ...] = ()
    stored_formula: StoredFormula | None = None  # kept, never applied (7.5)
    excluded: Tracked | None = None  # 7.5b unallowable costs, kept separately

    @classmethod
    def from_lines(cls, payment_type: str, lines: list[PricedLine]) -> PricingResult:
        if not lines:
            return cls(payment_type, unknown("Bid lines"))
        return cls(payment_type, total(ln.extended for ln in lines).as_tracked(), tuple(lines))


class PricingStrategy(Protocol):
    payment_type: str
    required_inputs: tuple[str, ...]  # A2 / D2 "Required inputs" column

    def price(self, c: PricingContext) -> PricingResult: ...  # Unknown propagates

    def validate(self, c: PricingContext) -> list[Finding]: ...


_STRATEGIES: dict[str, PricingStrategy] = {}


def register(strategy: PricingStrategy) -> PricingStrategy:
    _STRATEGIES[strategy.payment_type] = strategy
    return strategy


def strategy_for(payment_type: str) -> PricingStrategy | None:
    return _STRATEGIES.get(payment_type)


def payment_types() -> tuple[str, ...]:
    return tuple(_STRATEGIES)


def design_build_findings(c: PricingContext) -> list[Finding]:
    """7.5: design-build bids (any payment type) also require the design basis, else HOLD."""
    if not c.design_build:
        return []
    b = c.design_basis
    if b is None:
        return [Finding.hold("Design-build: design basis not stated")]
    missing = [
        n
        for n, v in (("design maturity", b.maturity), ("delegated design", b.delegated_design))
        if not v.strip()
    ]
    missing += [
        n
        for n, v in (("design fee", b.design_fee), ("design contingency", b.design_contingency))
        if v.marker is Marker.UNKNOWN
    ]
    return [Finding.hold(f"Design-build: {n} not stated") for n in missing]


def price_bid(c: PricingContext) -> tuple[PricingResult, list[Finding]]:
    """The selected strategy's price and findings, plus the design-build checks."""
    strategy = strategy_for(c.payment_type)
    if strategy is None:
        return (
            PricingResult(c.payment_type, unknown("Payment type")),
            [Finding.hold("Payment type Unknown: no pricing strategy selected (7.5, Q4)")],
        )
    return strategy.price(c), strategy.validate(c) + design_build_findings(c)


def _bidform(bid: Bid) -> tuple[tuple[BidformLine, ...], Decimal | None]:
    """The latest version's T10 lines (B24b) and the bid's one rounding step.

    TODO(design): 7.7 "where the buyer gives no quantity, the internal quantity is used and
    recorded as the basis": a SellingPriceOverInternalQty line feeds its internal quantity as
    the owner quantity. 7.5 gives the Unit price strategy no lump-sum rule: a LumpSumLine is
    fed as stored (a blank owner quantity prices as Unknown, never guessed).
    TODO(design): 7.5 "rounded by the buyer's rule" is one rule for the bid, 7.4 one per line:
    the step is used only when every line has the same valid rule; otherwise Unknown.
    """
    from app.estimating import reconcile  # reconcile imports this module

    if not bid.versions.exists():
        return (), None
    rows = reconcile.lines(bid)
    out = []
    for ln in rows:
        internal = reconcile.tracked(ln, "internal_qty")
        owner = (
            internal
            if ln.unit_rate_basis == reconcile.INTERNAL
            else (reconcile.tracked(ln, "owner_qty"))
        )
        out.append(
            BidformLine(ln.bid_line, reconcile.tracked(ln, "selling_price"), owner, internal)
        )
    rules = {ln.rounding_rule.strip() for ln in rows}
    step = reconcile.rounding_step(rules.pop()) if len(rules) == 1 else None
    return tuple(out), step


def context_for(bid: Bid) -> PricingContext:
    """The bid's own inputs that exist so far: Q4 (exact payment type only), the CPPC flag,
    the 7.6 selling price (markups.price_summary) and the T10 bid lines with the buyer's
    rounding step (B24b), the 7.5b cost-proposal inputs (B50) and the 4D.4 B pricing
    inputs of the payment type (B59a, pricing_terms). Every other input is Unknown."""
    routing = getattr(bid, "routing", None)
    q4 = routing.q4_payment.strip() if routing is not None else ""
    from app.estimating import costproposal, pricingterms  # both import this module

    lines, rounding = _bidform(bid)
    context = costproposal.fill(
        bid,
        PricingContext(
            payment_type=q4 if q4 in _STRATEGIES else "",
            price=markups.price_summary(bid).price,
            cpppc_flag=bool(routing.cpppc_flag) if routing is not None else False,
            bidform_lines=lines,
            rounding=rounding,
        ),
    )
    return pricingterms.fill(bid, context)  # the 4D.4 B inputs by payment type (B59a)
