"""The eight 7.5 pricing strategies and the 7.5b CostProposal strategy (block B23).

Each follows its Appendix D2 row ("Required inputs", "Calculation", "Risk and disclosure")
and the 7.5 code. All arithmetic is 5.1 Tracked arithmetic with total(); a missing input is
Unknown and the price is then Unknown. load() registers them (apps.py).

TODO(design): D2 has one row "Cost-plus-fee / incentive"; 7.5 names two implementations
(CostPlusFee, Incentive). Their payment types are "Cost-plus-fee" and "Incentive".
TODO(design): D2 T&M "materials at cost + handling": handling is taken as a fraction of
material cost. "Ceilings enforced": a price above the ceiling is held, not capped; a Not
applicable ceiling means none applies.
TODO(design): 7.5 "rounded by the buyer's rule": the rule is a rounding step (half-up).
TODO(design): 7.5 Unit price "the owner-vs-internal variance goes to the risk log": a Risk
finding per line; the T9 row (bidform_line.qty_variance_risk_id) is B24's.
TODO(design): D2 JOC "Book edition verified before use": an unverified edition makes the
price Unknown. D2 cost-plus "fee basis": the fee is entered as an amount with its basis text.
B59a (7.5a): required_inputs are the 4D.4 B capture_field keys (pricingterms.SPECS); a T&M
price above its ceiling is routed to the Pricing Approver; an EPA formula with no source
holds; IdiqStrategy added.
TODO(design): 7.5b names no payment-type label for CostProposal: "Cost proposal". G-16's
certified-data threshold row (AT-CP3, B73) is not built: a Not verified finding; CAS and
accounting-system checks are G-16 inputs read from the database (costcompliance, B72b).
An Unknown indirect rate is a HOLD (7.5b "A missing rate is Unknown", B50).
"""

from __future__ import annotations

from decimal import Decimal

from app.core.contracts import Designation
from app.estimating.pricing import (
    COST_ELEMENTS,
    GMP_COMPONENTS,
    Allowability,
    BidformLine,
    Finding,
    PricedLine,
    PricingContext,
    PricingResult,
    PricingStrategy,
    product,
    register,
    safe,
    unknown,
)
from app.rules.contracts import Marker, NotApplicableFactor
from app.rules.tracked import Tracked, total

ONE = Tracked(Decimal(1), Marker.NONE, source_ref="constant")


def _missing(value: str) -> bool:
    return not value.strip() or value.strip() == "Unknown"


class LumpSumStrategy:
    payment_type: str = "Lump sum / FFP"
    required_inputs: tuple[str, ...] = ("escalation.bearer", "escalation.basis")

    def price(self, c: PricingContext) -> PricingResult:
        # D2: sum of costs + indirects + markups on documented bases = the 7.6 selling price
        return PricingResult(self.payment_type, c.price)

    def validate(self, c: PricingContext) -> list[Finding]:
        if _missing(c.escalation_bearer):
            return [Finding.hold("Escalation bearer not identified")]
        return []


class FixedPriceEpaStrategy:
    payment_type: str = "FP with EPA"
    required_inputs: tuple[str, ...] = (
        "epa.base_price",
        "epa.index_ref",
        "epa.formula_text",
        "epa.formula_source",
    )

    def price(self, c: PricingContext) -> PricingResult:
        # D2: base price; the formula is stored, not applied at bid
        return PricingResult(self.payment_type, c.price, stored_formula=c.epa_formula)

    def validate(self, c: PricingContext) -> list[Finding]:
        if c.epa_formula is None or not c.epa_formula.text.strip():
            return [Finding.hold("EPA index and formula not stated")]
        if not c.epa_formula.verified:  # 7.5a: "formula_source missing" holds
            return [Finding.hold("EPA formula source missing (7.5a)")]
        return []


class UnitPriceStrategy:
    payment_type: str = "Unit price"
    required_inputs: tuple[str, ...] = ("bidform.owner_qty", "bidform.rounding_rule")

    def _line(self, c: PricingContext, ln: BidformLine) -> PricedLine:
        step = c.rounding
        rate = safe(lambda: ln.selling_price / ln.owner_qty, "unit rate")
        rate = rate.rounded(step) if step is not None else unknown("Buyer rounding rule")
        extended = safe(lambda: ln.owner_qty * rate, "extended price")  # owner qty, never internal
        variance = safe(lambda: ln.owner_qty - ln.internal_qty, "quantity variance")
        return PricedLine(ln.line_id, rate, extended, variance)

    def price(self, c: PricingContext) -> PricingResult:
        return PricingResult.from_lines(
            self.payment_type, [self._line(c, ln) for ln in c.bidform_lines]
        )

    def validate(self, c: PricingContext) -> list[Finding]:
        f = [] if c.bidform_lines else [Finding.hold("No bid lines with owner quantities")]
        if c.rounding is None:
            f.append(Finding.hold("Buyer rounding rule not stated"))
        for ln in self.price(c).lines:
            if ln.qty_variance.value is None:
                f.append(Finding.risk(f"Line {ln.line_id}: quantity variance Unknown"))
            elif ln.qty_variance.value != 0:
                f.append(
                    Finding.risk(
                        f"Line {ln.line_id}: owner vs internal quantity variance "
                        f"{ln.qty_variance.value}"
                    )
                )
        return f


class GmpStrategy:
    payment_type: str = "GMP"
    required_inputs: tuple[str, ...] = (
        "gmp.cost_of_work",
        "gmp.general_conditions",
        "gmp.fee",
        "gmp.allowances",
        "gmp.contingency",
        "gmp.contingency_owner",
        "design_basis.drawing_set",
        "design_basis.revision",
        "design_basis.maturity",
    )

    def price(self, c: PricingContext) -> PricingResult:
        # D2: cost of work + GC + fee + allowances + contingency; Unknown propagates
        amounts = [c.gmp(name) for name in GMP_COMPONENTS]
        return PricingResult(self.payment_type, total(amounts).as_tracked())

    def validate(self, c: PricingContext) -> list[Finding]:
        f = [
            Finding.hold(f"GMP component {n} Unknown")
            for n in GMP_COMPONENTS
            if c.gmp(n).value is None and c.gmp(n).marker is not Marker.NOT_APPLICABLE
        ]
        f += [
            Finding.hold(f"Unresolved scope {s.scope_id}: no owner or treatment")
            for s in c.unresolved_scope
            if not s.owner.strip() or _missing(s.treatment)
        ]
        in_gmp = total(a.amount for a in c.allowances if a.in_gmp).as_tracked()
        listed = c.gmp("Allowances")
        if in_gmp.value is None or listed.value is None or in_gmp.value != listed.value:
            f.append(Finding.hold("Allowance total not reconciled to GMP breakdown"))
        if _missing(c.gmp_contingency_owner):
            f.append(Finding.hold("Contingency ownership not stated"))
        b = c.design_basis
        if b is None or not b.drawing_set.strip() or not b.revision.strip():
            f.append(Finding.hold("Design basis (drawing set and revision) not stated"))
        return f


class TimeAndMaterialsStrategy:
    payment_type: str = "T&M / labor-hour"
    required_inputs: tuple[str, ...] = (
        "tm.rate_schedule",
        "tm.material_handling_pct",
        "tm.ceiling",
    )

    def price(self, c: PricingContext) -> PricingResult:
        if not c.tm_labor:
            return PricingResult(self.payment_type, unknown("Labor rates and hours"))
        labor = total(product(ln.loaded_rate, ln.hours, what="labor") for ln in c.tm_labor)
        material = total(c.tm_materials).as_tracked() if c.tm_materials else unknown("Materials")
        handled = safe(lambda: material * (ONE + c.material_handling), "materials with handling")
        return PricingResult(self.payment_type, total([labor.as_tracked(), handled]).as_tracked())

    def validate(self, c: PricingContext) -> list[Finding]:
        try:
            within = c.ceiling.ge(self.price(c).price)
        except NotApplicableFactor:
            return []  # no ceiling applies (Not applicable, with its reason)
        if within is None:
            return [Finding.hold("Ceiling check Unknown: price or ceiling Unknown")]
        if within:
            return []
        # 7.5a: "estimate above the ceiling (flag to the Pricing Approver)" (AT-E9)
        return [Finding.route("Price exceeds the ceiling", Designation.PRICING_APPROVER)]


class JocStrategy:
    payment_type: str = "JOC"
    required_inputs: tuple[str, ...] = (
        "joc.book_edition",
        "joc.book_edition_check",
        "joc.coefficients",
        "joc.non_prepriced_rule",
    )

    def price(self, c: PricingContext) -> PricingResult:
        if not c.joc_book_verified or not c.joc_book_edition.strip():
            return PricingResult(self.payment_type, unknown("Verified unit-price book edition"))
        if not c.joc_tasks:
            return PricingResult(self.payment_type, unknown("Task proposals"))
        lines = [
            PricedLine(
                t.task_id,
                t.book_price,
                product(t.book_price, t.quantity, t.coefficient, what="task price"),
                Tracked.not_applicable("JOC has no owner quantity variance"),
            )
            for t in c.joc_tasks
        ]
        return PricingResult.from_lines(self.payment_type, lines)

    def validate(self, c: PricingContext) -> list[Finding]:
        f = []
        if not c.joc_book_edition.strip() or not c.joc_book_verified:
            f.append(Finding.hold("Unit-price book edition not verified before use"))
        if not c.joc_nonprepriced_rules.strip():
            f.append(Finding.hold("Non-prepriced rules not stated"))
        return f


class CostPlusFeeStrategy:
    payment_type: str = "Cost-plus-fee"
    required_inputs: tuple[str, ...] = ("cpf.reimbursable_categories", "cpf.fee_basis")

    def price(self, c: PricingContext) -> PricingResult:
        # D2: reimbursable estimate + fee (Unallowable costs left out, 7.5b)
        if not c.reimbursables:
            return PricingResult(self.payment_type, unknown("Reimbursable estimate"))
        kept = [r.amount for r in c.reimbursables if r.allowability is not Allowability.UNALLOWABLE]
        out = [r.amount for r in c.reimbursables if r.allowability is Allowability.UNALLOWABLE]
        price = total([total(kept).as_tracked(), c.fee]).as_tracked()
        excluded = total(out).as_tracked() if out else None
        return PricingResult(self.payment_type, price, excluded=excluded)

    def validate(self, c: PricingContext) -> list[Finding]:
        f = []
        if c.cpppc_flag:
            f.append(
                Finding.route("Cost-plus-percentage-of-cost flagged", Designation.CONTRACTS_LEAD)
            )
        if not c.fee_basis.strip():
            f.append(Finding.hold("Fee basis not stated"))
        f += [
            Finding.not_verified(f"Allowability of {r.category} Not verified")
            for r in c.reimbursables
            if r.allowability is Allowability.NOT_VERIFIED
        ]
        f.append(
            Finding.not_verified(
                "Gate G-16 cost-proposal checks (CAS, accounting system, certified cost or "
                "pricing data) Not verified"
            )
        )
        return f


class IncentiveStrategy(CostPlusFeeStrategy):
    payment_type: str = "Incentive"
    required_inputs: tuple[str, ...] = (
        "inc.target_cost",
        "inc.target_fee",
        "inc.share_ratio",
        "inc.formula_text",
    )

    def price(self, c: PricingContext) -> PricingResult:
        base = super().price(c)  # the incentive formula is stored, never applied (7.5)
        return PricingResult(
            self.payment_type,
            base.price,
            stored_formula=c.incentive_formula,
            excluded=base.excluded,
        )

    def validate(self, c: PricingContext) -> list[Finding]:
        f = super().validate(c)
        if c.incentive_formula is None or not c.incentive_formula.text.strip():
            f.append(Finding.hold("Target and share ratio not stated"))
        elif not c.incentive_formula.verified:
            f.append(
                Finding.not_verified("Incentive formula Not verified until read from the contract")
            )
        return f


class IdiqStrategy:
    """7.5a Idiq (order) (B59a). TODO(design): "As for the order's payment type": no
    field names the order's payment type, so the order total is the 7.6 selling price;
    "order quantity not supported by the order" has no order-quantity record."""

    payment_type: str = "IDIQ / task order"
    required_inputs: tuple[str, ...] = (
        "idiq.master_terms_ref",
        "idiq.order_terms_ref",
        "idiq.ceiling",
        "idiq.min",
        "idiq.max",
    )

    def price(self, c: PricingContext) -> PricingResult:
        return PricingResult(self.payment_type, c.price)

    def validate(self, c: PricingContext) -> list[Finding]:
        try:
            within = c.ceiling.ge(c.price)
        except NotApplicableFactor:
            return []  # no ceiling applies (Not applicable, with its reason)
        if within is None:
            return [Finding.hold("Order ceiling check Unknown: order total or ceiling Unknown")]
        return [] if within else [Finding.hold("Order total above the IDIQ ceiling (7.5a)")]


class CostProposalStrategy:
    payment_type: str = "Cost proposal"
    required_inputs: tuple[str, ...] = COST_ELEMENTS + (
        "rate sources",
        "data requirement",
        "data-currency date",
    )

    def price(self, c: PricingContext) -> PricingResult:
        if not c.cost_lines and not c.indirect_rates:
            return PricingResult(self.payment_type, unknown("Cost elements"))
        kept = [ln.amount for ln in c.cost_lines if ln.allowability is not Allowability.UNALLOWABLE]
        kept += [product(r.rate, r.base, what=f"indirect {r.name}") for r in c.indirect_rates]
        out = [ln.amount for ln in c.cost_lines if ln.allowability is Allowability.UNALLOWABLE]
        excluded = total(out).as_tracked() if out else None
        return PricingResult(self.payment_type, total(kept).as_tracked(), excluded=excluded)

    def validate(self, c: PricingContext) -> list[Finding]:
        present = {ln.element for ln in c.cost_lines}
        if c.indirect_rates:
            present.add("Indirect costs")
        needed = [
            e for e in COST_ELEMENTS if e != "Facilities capital cost of money" or c.fccm_claimed
        ]
        f = [Finding.hold(f"Cost element missing: {e}") for e in needed if e not in present]
        f += [
            Finding.hold(f"Rate source missing: {ln.description}")
            for ln in c.cost_lines
            if ln.rate_source is not None and not ln.rate_source.strip()
        ]
        f += [
            Finding.hold(f"Rate source missing: indirect {r.name}")
            for r in c.indirect_rates
            if not (r.rate.source_ref or "").strip()
        ]
        f += [
            Finding.hold(f"Rate Unknown: indirect {r.name}")
            for r in c.indirect_rates
            if r.rate.marker is Marker.UNKNOWN
        ]
        if _missing(c.data_requirement):
            f.append(Finding.hold("Data requirement (certified, other or none) not decided"))
        elif c.data_requirement == "Certified" and c.data_currency_date is None:
            f.append(Finding.hold("Data-currency date not recorded"))
        if c.cost_type_work:
            f += [
                Finding.not_verified(f"Allowability of {ln.description} Not verified")
                for ln in c.cost_lines
                if ln.allowability is Allowability.NOT_VERIFIED
            ]
        f.append(
            Finding.not_verified(
                "Certified-data threshold row (AT-CP3) Not verified: the threshold table"
                " is built in B73"
            )
        )
        return f


STRATEGIES: tuple[PricingStrategy, ...] = (
    LumpSumStrategy(),
    FixedPriceEpaStrategy(),
    UnitPriceStrategy(),
    GmpStrategy(),
    CostPlusFeeStrategy(),
    TimeAndMaterialsStrategy(),
    JocStrategy(),
    IncentiveStrategy(),
    IdiqStrategy(),
    CostProposalStrategy(),
)


def load() -> None:
    for strategy in STRATEGIES:
        register(strategy)
