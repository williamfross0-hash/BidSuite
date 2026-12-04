"""Pricing inputs by payment type and gate G-4 (block B59a; design 7.5a, 4D.4 B, 4D.5 G-4,
4D.6 pricing_terms).

7.5a: "Every strategy's required_inputs is a tuple of capture_field keys, so the Missing
Inputs panel and gate G-4 come from one definition." SPECS says where each key lives:
pricing_terms rows (recorded here), or the T10 bid-form lines (B24b) for Unit price.
4D.5 G-4 blocks step 6 acceptance and step 7 price approval while a required input is
Unknown or the strategy's validate() returns HOLD (a finding routed to a designation is a
HOLD too: 7.5a's column is "validate() → HOLD when", e.g. "flag to the Pricing Approver").

Build choices (B59a plan, standing approval 2026-12-03), each TODO(design):
- 4D.4 B per-entry inputs (rate schedule per classification, JOC coefficients,
  reimbursable categories) are rows "<key>|<entry>"; at least one row is needed.
- 7.5a T&M "Rate × estimated hours": hours are the T5 labor hours of each wage class;
  a T5 wage class with no rate row leaves tm.rate_schedule missing. Materials are the T5
  material costs.
- cpf.fee_basis holds the fee amount with its basis text (B23: "fee = amount with basis").
  Incentive feeds the target cost and target fee as the reimbursable estimate and fee.
- 7.5a Idiq "As for the order's payment type": no field names it; the 7.6 selling price is
  the order total, checked against idiq.ceiling. "Order quantity not supported" is not
  checkable (no order-quantity record). 4D.4 B "ordering period" is not a 7.5a key.
- JOC book edition "verified before use": joc.book_edition_check names a regulatory_check
  of the latest version that regulatory.state() calls verified and whose verified value is
  the edition. 7.5a "a line with no book item": no JOC line table yet.
- 7.5a LumpSum "an EPA clause exists but escalation is priced": nothing records either;
  not checked. 4D.4 B design-build inputs: nothing records that a bid is design-build.
- Cost proposal bids are G-16's (B50): G-4 does not report them twice.
- Who records pricing inputs is not stated: the bid team, on the latest version.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import acceptance, evaluation, missing, pricing, regulatory
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.capture import latest_version
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    Allowance,
    Bid,
    BidVersion,
    EstimateLine,
    PricingTerm,
    RegulatoryCheck,
    UnresolvedScope,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

GATE_ID = "G-4"
AMOUNT, TEXT, BOTH, T10 = "amount", "text", "both", "T10"
SEP = "|"
COST_PROPOSAL = "Cost proposal"
BEARERS = ("Company", "Owner", "Shared", "Unknown")  # 4D.4 B escalation.bearer enum
PAYMENT_UNKNOWN = "Payment type Unknown: Q4 names no pricing strategy (7.5, 4D.4 B)"
HOLDING = (pricing.FindingKind.HOLD, pricing.FindingKind.ROUTE)


@dataclass(frozen=True)
class Spec:
    label: str
    kind: str  # AMOUNT, TEXT, BOTH (an amount with its text) or T10 (bid-form lines)
    per_entry: bool = False


SPECS: dict[str, Spec] = {
    "escalation.bearer": Spec("Escalation bearer", TEXT),
    "escalation.basis": Spec("Escalation basis", TEXT),
    "bidform.owner_qty": Spec("Owner quantities per bid line", T10),
    "bidform.rounding_rule": Spec("Buyer rounding rule", T10),
    "gmp.cost_of_work": Spec("GMP cost of work", AMOUNT),
    "gmp.general_conditions": Spec("GMP general conditions", AMOUNT),
    "gmp.fee": Spec("GMP fee", AMOUNT),
    "gmp.allowances": Spec("GMP allowances", AMOUNT),
    "gmp.contingency": Spec("GMP contingency", AMOUNT),
    "gmp.contingency_owner": Spec("Contingency owner", TEXT),
    "design_basis.drawing_set": Spec("Design basis drawing set", TEXT),
    "design_basis.revision": Spec("Design basis revision", TEXT),
    "design_basis.maturity": Spec("Design basis maturity", TEXT),
    "tm.rate_schedule": Spec("Loaded rate schedule", AMOUNT, per_entry=True),
    "tm.material_handling_pct": Spec("Material handling %", AMOUNT),
    "tm.ceiling": Spec("T&M ceiling", AMOUNT),
    "epa.base_price": Spec("EPA base price", AMOUNT),
    "epa.index_ref": Spec("EPA index reference", TEXT),
    "epa.formula_text": Spec("EPA formula text", TEXT),
    "epa.formula_source": Spec("EPA formula source", TEXT),
    "joc.book_edition": Spec("JOC unit-price book edition", TEXT),
    "joc.book_edition_check": Spec("JOC book edition check", TEXT),
    "joc.coefficients": Spec("JOC coefficients", AMOUNT, per_entry=True),
    "joc.non_prepriced_rule": Spec("JOC non-prepriced rule", TEXT),
    "idiq.master_terms_ref": Spec("IDIQ master terms reference", TEXT),
    "idiq.order_terms_ref": Spec("Task order terms reference", TEXT),
    "idiq.ceiling": Spec("IDIQ ceiling", AMOUNT),
    "idiq.min": Spec("IDIQ minimum", AMOUNT),
    "idiq.max": Spec("IDIQ maximum", AMOUNT),
    "cpf.reimbursable_categories": Spec("Reimbursable categories", AMOUNT, per_entry=True),
    "cpf.fee_basis": Spec("Fee and fee basis", BOTH),
    "inc.target_cost": Spec("Target cost", AMOUNT),
    "inc.target_fee": Spec("Target fee", AMOUNT),
    "inc.share_ratio": Spec("Share ratio", TEXT),
    "inc.formula_text": Spec("Incentive formula text", TEXT),
}

GMP_KEYS = dict(
    zip(
        pricing.GMP_COMPONENTS,
        ("gmp.cost_of_work", "gmp.general_conditions", "gmp.fee", "gmp.allowances",
         "gmp.contingency"),
        strict=True,
    )
)  # fmt: skip


def required(payment_type: str) -> tuple[str, ...]:
    """The 7.5a capture_field keys the payment type's strategy requires (() if none)."""
    strategy = pricing.strategy_for(payment_type)
    return tuple(strategy.required_inputs) if strategy is not None else ()


def _unknown(text: str) -> bool:
    return not text.strip() or text.strip() == "Unknown"


def record_term(
    bid: Bid,
    payment_type: str,
    key: str,
    *,
    by: User,
    value: Tracked | None = None,
    text: str | None = None,
    entry: str = "",
    source_ref: str = "",
) -> PricingTerm:
    """Create or update one pricing input of the latest version (bid team only). An amount
    may be Unknown, Known zero or Not applicable with its reason (5.1). Refusals raise
    GridInputError keyed by field."""
    version = latest_version(bid)
    spec = SPECS.get(key)
    if by not in team_people(bid):
        raise GridInputError({"": "only the bid team records pricing inputs"})
    if version is None:
        raise GridInputError({"": "the bid has no version"})
    errors: dict[str, str] = {}
    if spec is None or spec.kind == T10 or key not in required(payment_type):
        errors["field_key"] = f"{key} is not a pricing input recorded for {payment_type!r}"
    else:
        if spec.per_entry != bool(entry.strip()) or SEP in entry:
            errors["entry"] = "one row per entry" if spec.per_entry else "no entry for this input"
        if spec.kind in (AMOUNT, BOTH) and value is None:
            errors["value"] = "an amount (or Unknown, Known zero, Not applicable with a reason)"
        if spec.kind in (TEXT, BOTH) and (text is None or not text.strip()):
            errors["text"] = "blank is Unknown: leave the input unrecorded"
        if key == "escalation.bearer" and text is not None and text.strip() not in BEARERS:
            errors["text"] = f"one of {', '.join(BEARERS)} (4D.4 B)"
    if errors:
        raise GridInputError(errors)
    field_key = f"{key}{SEP}{entry.strip()}" if entry.strip() else key
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = PricingTerm.objects.filter(
            bid=bid, version=version, payment_type=payment_type, field_key=field_key
        ).first() or PricingTerm(
            bid=bid, version=version, payment_type=payment_type, field_key=field_key,
            created_by=by,
        )  # fmt: skip
        amount = value if value is not None else Tracked.unknown("No amount for this input")
        setattr(row, "value", amount)  # noqa: B010 (TrackedField property)
        row.text_value = (text or "").strip()
        row.source_ref = source_ref.strip()
        row.updated_by = by
        row.save()
    return row


def terms(bid: Bid, payment_type: str, version: BidVersion | None = None) -> list[PricingTerm]:
    """The version's (default: the latest) inputs for one payment type, in one query."""
    version = version or latest_version(bid)
    return list(
        PricingTerm.objects.filter(bid=bid, version=version, payment_type=payment_type).order_by(
            "field_key"
        )
    )


def _rows(found: list[PricingTerm], key: str) -> list[PricingTerm]:
    return [r for r in found if r.field_key == key or r.field_key.startswith(key + SEP)]


def _amount(row: PricingTerm) -> Tracked:
    t: Tracked = getattr(row, "value")  # noqa: B009 (TrackedField property)
    return t


def _one(found: list[PricingTerm], key: str) -> PricingTerm | None:
    return next(iter(_rows(found, key)), None)


def _text(found: list[PricingTerm], key: str) -> str:
    row = _one(found, key)
    return row.text_value if row is not None else ""


def _value(found: list[PricingTerm], key: str) -> Tracked:
    row = _one(found, key)
    return _amount(row) if row is not None else pricing.unknown(SPECS[key].label)


def _entries(found: list[PricingTerm], key: str) -> dict[str, Tracked]:
    return {
        r.field_key.split(SEP, 1)[1]: _amount(r) for r in _rows(found, key) if SEP in r.field_key
    }


def _gap(found: list[PricingTerm], key: str) -> bool:
    rows, kind = _rows(found, key), SPECS[key].kind
    if not rows:
        return True
    if kind in (AMOUNT, BOTH) and any(_amount(r).marker is Marker.UNKNOWN for r in rows):
        return True
    return kind in (TEXT, BOTH) and any(_unknown(r.text_value) for r in rows)


def _t5_hours(bid: Bid) -> dict[str, list[Tracked]]:
    hours: dict[str, list[Tracked]] = defaultdict(list)
    for line in EstimateLine.objects.filter(bid=bid):
        if line.wage_class.strip():
            hours[line.wage_class.strip()].append(getattr(line, "labor_hours"))  # noqa: B009
    return hours


def missing_inputs(bid: Bid, c: pricing.PricingContext | None = None) -> list[tuple[str, str]]:
    """(key, why) for each required input of the bid's payment type that is missing."""
    c = c if c is not None else context(bid)
    keys = required(c.payment_type)
    found = terms(bid, c.payment_type)
    out = []
    for key in keys:
        spec = SPECS.get(key)
        if spec is None:
            continue  # not a 7.5a key (Cost proposal: G-16's elements)
        if key == "bidform.owner_qty":
            gap = not c.bidform_lines or any(ln.owner_qty.marker is Marker.UNKNOWN
                                              for ln in c.bidform_lines)  # fmt: skip
            if gap:
                out.append((key, "No T10 bid line, or an owner quantity is Unknown"))
        elif key == "bidform.rounding_rule":
            if c.rounding is None:
                out.append((key, "The T10 lines give no single valid rounding rule"))
        elif _gap(found, key):
            out.append((key, f"{spec.label}: Unknown"))
        elif key == "tm.rate_schedule":
            rated = set(_entries(found, key))
            out += [(key, f"No loaded rate for T5 wage class {w}")
                    for w in sorted(set(_t5_hours(bid)) - rated)]  # fmt: skip
    return out


def _joc_verified(bid: Bid, found: list[PricingTerm]) -> bool:
    check_id, edition = _text(found, "joc.book_edition_check"), _text(found, "joc.book_edition")
    check = RegulatoryCheck.objects.filter(
        bid=bid, version=latest_version(bid), check_id__in=[check_id] if _is_uuid(check_id) else []
    ).first()
    return (
        check is not None
        and regulatory.state(check) == regulatory.VERIFIED
        and check.verified_value.strip() == edition.strip()
        and not _unknown(edition)
    )


def _is_uuid(text: str) -> bool:
    try:
        uuid.UUID(text.strip())
    except ValueError:
        return False
    return True


def fill(bid: Bid, c: pricing.PricingContext) -> pricing.PricingContext:
    """Called by pricing.context_for: the recorded 4D.4 B inputs of the payment type."""
    pt = c.payment_type
    found = terms(bid, pt) if pt and pt != COST_PROPOSAL else []
    if not found:
        return c
    c = replace(c, escalation_bearer=_text(found, "escalation.bearer"))
    if pt == "GMP":
        basis = pricing.DesignBasis(
            drawing_set=_text(found, "design_basis.drawing_set"),
            revision=_text(found, "design_basis.revision"),
            maturity=_text(found, "design_basis.maturity"),
        )
        c = replace(
            c,
            gmp_components=tuple(
                pricing.GmpComponent(name, _value(found, key))
                for name, key in GMP_KEYS.items()
                if _one(found, key) is not None
            ),
            gmp_contingency_owner=_text(found, "gmp.contingency_owner"),
            design_basis=basis,
            allowances=tuple(
                pricing.Allowance(a.allowance_id, getattr(a, "amount"), bool(a.in_gmp))  # noqa: B009
                for a in Allowance.objects.filter(bid=bid)
            ),
            unresolved_scope=tuple(
                pricing.UnresolvedScope(s.scope_id, s.owner, s.treatment)
                for s in UnresolvedScope.objects.filter(bid=bid)
            ),
        )
    elif pt == "T&M / labor-hour":
        rates, hours = _entries(found, "tm.rate_schedule"), _t5_hours(bid)
        labor = tuple(
            pricing.TmLabor(
                w,
                rates.get(w, pricing.unknown(f"Loaded rate for {w}")),
                total(hours[w]).as_tracked() if hours.get(w)
                else Tracked.known_zero(f"No T5 labor hours for {w}"),
            )
            for w in sorted(set(rates) | set(hours))
        )  # fmt: skip
        materials = tuple(
            getattr(line, "mat_cost")  # noqa: B009
            for line in EstimateLine.objects.filter(bid=bid)
        )
        c = replace(
            c,
            tm_labor=labor,
            tm_materials=materials,
            material_handling=_value(found, "tm.material_handling_pct"),
            ceiling=_value(found, "tm.ceiling"),
        )
    elif pt == "FP with EPA" and _one(found, "epa.formula_text") is not None:
        c = replace(
            c,
            epa_formula=pricing.StoredFormula(
                _text(found, "epa.formula_text"), _text(found, "epa.formula_source")
            ),
        )
    elif pt == "JOC":
        c = replace(
            c,
            joc_book_edition=_text(found, "joc.book_edition"),
            joc_book_verified=_joc_verified(bid, found),
            joc_nonprepriced_rules=_text(found, "joc.non_prepriced_rule"),
        )
    elif pt == "IDIQ / task order":
        c = replace(c, ceiling=_value(found, "idiq.ceiling"))
    elif pt == "Cost-plus-fee":
        fee = _one(found, "cpf.fee_basis")
        c = replace(
            c,
            reimbursables=tuple(
                pricing.Reimbursable(name, amount)
                for name, amount in _entries(found, "cpf.reimbursable_categories").items()
            ),
            fee=_amount(fee) if fee is not None else c.fee,
            fee_basis=fee.text_value if fee is not None else "",
        )
    elif pt == "Incentive":
        formula = _one(found, "inc.formula_text")
        c = replace(
            c,
            reimbursables=(pricing.Reimbursable("Target cost", _value(found, "inc.target_cost")),),
            fee=_value(found, "inc.target_fee"),
            fee_basis="Target fee" if _one(found, "inc.target_fee") is not None else "",
            incentive_formula=(
                pricing.StoredFormula(formula.text_value, formula.source_ref)
                if formula is not None else None
            ),
        )  # fmt: skip
    return c


def context(bid: Bid) -> pricing.PricingContext:
    """The bid's pricing context from a fresh read (no cached routing; AT-X4)."""
    return pricing.context_for(Bid.objects.select_related("routing").get(pk=bid.pk))


def problems(bid: Bid) -> list[str]:
    """G-4 reasons: payment type Unknown, each missing required input, and each HOLD (or
    routed) finding of the strategy's validate()."""
    c = context(bid)
    if c.payment_type == COST_PROPOSAL:
        return []  # gate G-16 (B50)
    if pricing.strategy_for(c.payment_type) is None:
        return [PAYMENT_UNKNOWN]
    reasons = [f"{SPECS[key].label} ({key}): {why}" for key, why in missing_inputs(bid, c)]
    _result, findings = pricing.price_bid(c)
    reasons += [
        f.message + (f" (to the {f.route_to})" if f.route_to else "")
        for f in findings
        if f.kind in HOLDING
    ]
    return reasons


def gate(bid: Bid) -> TestResult:
    """4D.5 G-4: Failed while any reason stands. 7.3a.4 (B61a): on a qualifications-only
    version draft pricing does not block READY, so G-4 does not hold it."""
    if evaluation.qualifications_only(bid):
        return TestResult.passed()
    reasons = problems(bid)
    return TestResult(Outcome.FAILED, tuple(reasons)) if reasons else TestResult.passed()


def missing_entries(bid: Bid) -> Iterable[tuple[str, Marker, str]]:
    """The Missing Inputs panel's pricing entries (4D.2 5; 7.5a "one definition")."""
    return [(key, Marker.UNKNOWN, why) for key, why in missing_inputs(bid)]


def load() -> None:
    """Called by apps.py: gate G-4 (holds), its step 6 and step 7 guards and the panel."""
    evaluation.register(
        evaluation.Kind.GATE, GATE_ID, gate, name=dict(evaluation.GATES)[GATE_ID], holds=True
    )
    acceptance.register_guard(6, GATE_ID, problems)
    acceptance.register_guard(7, GATE_ID, problems)
    missing.register_source(GATE_ID, missing_entries)
