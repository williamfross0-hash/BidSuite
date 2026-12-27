"""T10 bid-form reconciliation and AT-S6 (design 7.7, 7.4 bidform_line; block B24a).

7.7: roll up estimate_line.direct_cost by bid item (1); allocate indirects and markup to
bid lines (2); derive each unit rate as the allocated selling price ÷ owner quantity,
rounded by the buyer's rule, and extended = owner quantity × unit price; cost stays on the
internal quantity and the variance is recorded on the line and in the risk log (3); the
evaluated total (4); compare internal estimate total, approved selling price, sum of bid
lines and evaluated total (5). A zero difference passes; a non-zero one passes only in an
allowed category (Appendix B Q4) with a written explanation and a Pricing Approver
approval; any other difference, or an Unknown one, fails and keeps the bid on HOLD.

TODO(design): 7.7 step 2 "by the documented method (stored on the bid)": no method is named.
alloc_indirects and alloc_markup are typed per line until a person chooses the method of
app.estimating.repricing (B136); AT-S6 fails unless they (with the rollups) total the 7.6
cost and price.
TODO(design): 7.7 "approved selling price": price approval is step 7, after AT-S6 (step
6); the 7.6 selling price (markups.price_summary) is used. "internal estimate total" is
the 7.6 cost (T5 direct + T6 indirects).
TODO(design): 7.7 step 3 "the buyer's rounding rule": rounding_rule is a half-up step
written as a power of ten ("0.01", "1") or in the words of ROUNDING_WORDS (B136); blank
makes the unit price Unknown, and the grid refuses any other text.
LumpSumLine: unit price = extended = selling price.
TODO(design): 7.7 step 4 bid_routing.evaluated_price_rule is free text: the lines'
in_evaluated_total flags give the evaluated total; a line outside it is a difference
(one category per line, 7.4) that needs an explanation and approval.
TODO(design): Q4 is prose: a category is allowed when its Appendix B phrase is in the
bid's start snapshot of Q4 (4D.6); no snapshot = no category allowed.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation

from django.db import transaction

from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import acceptance, estimate, markups, steps
from app.estimating.acceptance import BidContext, TestResult
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    T10_CATEGORIES,
    T10_LINE_TYPES,
    T10_RATE_BASES,
    ApprovalAction,
    Bid,
    BidCaptureValue,
    BidformLine,
    BidVersion,
    Risk,
)
from app.estimating.pricing import safe
from app.rules.approvals import ApprovalRecord
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

TEST_ID = "AT-S6"
STEP = 6  # D3 step 6, bid-form reconciliation (7.3)
OWNER, INTERNAL, LUMP = T10_RATE_BASES
# Appendix B Q4 default phrases for the four 7.4 difference categories.
Q4_PHRASES = dict(
    zip(
        T10_CATEGORIES,
        (
            "base vs evaluated total",
            "evaluated total vs maximum value",
            "buyer rounding",
            "owner vs internal quantity",
        ),
        strict=True,
    )
)


@dataclass(frozen=True)
class LineInputs:
    """What a person types on a T10 line; every other column is worked out."""

    bid_item: str
    unit_rate_basis: str
    line_type: str
    in_evaluated_total: bool
    owner_qty: Tracked
    internal_qty: Tracked
    alloc_indirects: Tracked
    alloc_markup: Tracked
    rounding_rule: str = ""
    form: str = ""
    description: str = ""
    unit: str = ""
    qty_variance_risk_id: str | None = None


@dataclass(frozen=True)
class Reconciliation:
    """7.7 step 5: the four totals, the bid-level comparisons and the failure reasons."""

    internal_estimate: Tracked  # 7.6 cost (T5 direct + T6 indirects)
    approved_price: Tracked  # 7.6 selling price (TODO(design) above)
    bid_lines: Tracked  # total of extended
    evaluated: Tracked  # total of evaluated_amount
    failures: list[str] = field(default_factory=list)


def tracked(row: object, name: str) -> Tracked:
    """A TrackedField read (mypy sees the field class on plain attribute access)."""
    value: Tracked = getattr(row, name)
    return value


def latest_version(bid: Bid) -> BidVersion:
    version = bid.versions.order_by("-seq").first()
    if version is None:
        raise GridInputError({"": "the bid has no version"})
    return version


def lines(bid: Bid) -> list[BidformLine]:
    """The latest version's T10 lines, in bid_line order (one query)."""
    return list(
        BidformLine.objects.filter(bid=bid, version=latest_version(bid))
        .select_related("explanation_approval", "version")
        .order_by("bid_line")
    )


def _rollups(bid: Bid) -> dict[str, list[Tracked]]:
    out: dict[str, list[Tracked]] = defaultdict(list)
    for ln in estimate.lines(bid):
        out[ln.bid_item].append(tracked(ln, "direct_cost"))
    return out


# BS-009: the plain words for the two steps bid forms use
ROUNDING_WORDS = {
    "cent": Decimal("0.01"), "nearest cent": Decimal("0.01"), "whole cent": Decimal("0.01"),
    "dollar": Decimal(1), "nearest dollar": Decimal(1), "whole dollar": Decimal(1),
}  # fmt: skip


def _step(rule: str) -> Decimal | None:
    words = " ".join(rule.lower().strip(" .").split())
    for start in ("round each line to the ", "round to the ", "to the "):
        words = words.removeprefix(start)
    if words in ROUNDING_WORDS:
        return ROUNDING_WORDS[words]
    try:
        step = Decimal(rule.strip())
    except InvalidOperation:
        return None
    ok = step > 0 and step.is_finite() and step == Decimal(1).scaleb(step.adjusted())
    return step if ok else None


rounding_step = _step  # the buyer's rounding step of a rule ("0.01"); None = Unknown (B24b)


def rollup_cost(inputs: LineInputs, rollup: list[Tracked]) -> Tracked:
    """7.7 step 1 for one line."""
    if rollup:
        return total(rollup).as_tracked()
    return Tracked.unknown(f"no T5 line for bid item {inputs.bid_item or '(blank)'}")


def inputs_of(row: BidformLine) -> LineInputs:
    """A saved line's own inputs, to work it out again (B136)."""
    return LineInputs(
        bid_item=row.bid_item, unit_rate_basis=row.unit_rate_basis, line_type=row.line_type,
        in_evaluated_total=row.in_evaluated_total, owner_qty=tracked(row, "owner_qty"),
        internal_qty=tracked(row, "internal_qty"),
        alloc_indirects=tracked(row, "alloc_indirects"),
        alloc_markup=tracked(row, "alloc_markup"), rounding_rule=row.rounding_rule,
        form=row.form, description=row.description, unit=row.unit,
        qty_variance_risk_id=row.qty_variance_risk_id,
    )  # fmt: skip


def with_allocation(inputs: LineInputs, indirects: Tracked, markup: Tracked) -> LineInputs:
    return replace(inputs, alloc_indirects=indirects, alloc_markup=markup)


# B136: fn(bid, by) after a T10 line is saved (the bid's allocation method, repricing)
_after_save: list[Callable[[Bid, User], None]] = []


def register_after_save(fn: Callable[[Bid, User], None] | None) -> None:
    _after_save.clear()
    if fn is not None:
        _after_save.append(fn)


def compute(inputs: LineInputs, rollup: list[Tracked]) -> dict[str, Tracked]:
    """7.7 steps 1–4 for one line: every worked-out Tracked column."""
    cost = rollup_cost(inputs, rollup)
    selling = cost + inputs.alloc_indirects + inputs.alloc_markup
    step = _step(inputs.rounding_rule)
    na_variance = Tracked.not_applicable(
        "lump-sum line"
        if inputs.unit_rate_basis == LUMP
        else "no buyer quantity: the internal quantity is the basis (7.7)"
    )
    if inputs.unit_rate_basis == LUMP:
        rate, extended, variance = selling, selling, na_variance
    else:
        qty = inputs.owner_qty if inputs.unit_rate_basis == OWNER else inputs.internal_qty
        rate = safe(lambda: selling / qty, "unit rate")
        rate = rate.rounded(step) if step is not None else Tracked.unknown("rounding rule")
        extended = safe(lambda: qty * rate, "extended")
        variance = (
            safe(lambda: inputs.owner_qty - inputs.internal_qty, "quantity variance")
            if inputs.unit_rate_basis == OWNER
            else na_variance
        )
    evaluated = (
        extended
        if inputs.in_evaluated_total
        else Tracked.not_applicable("not in the evaluated total")
    )
    return {
        "cost_rollup": cost,
        "selling_price": selling,
        "unit_price": rate,
        "extended": extended,
        "qty_variance": variance,
        "evaluated_amount": evaluated,
        "difference": safe(lambda: extended - selling, "difference"),
    }


def _check(bid: Bid, inputs: LineInputs) -> None:
    errors: dict[str, str] = {}
    if inputs.unit_rate_basis not in T10_RATE_BASES:
        errors["unit_rate_basis"] = f"one of {', '.join(T10_RATE_BASES)}"
    if inputs.line_type not in T10_LINE_TYPES:
        errors["line_type"] = f"one of {', '.join(T10_LINE_TYPES)}"
    rid = inputs.qty_variance_risk_id
    if rid and not Risk.objects.filter(bid=bid, risk_id=rid).exists():
        errors["qty_variance_risk_id"] = "not a T9 risk of this bid"
    if errors:
        raise GridInputError(errors)


def save_line(bid: Bid, bid_line: str, inputs: LineInputs, *, by: User) -> BidformLine:
    """Create or change a T10 line on the bid's latest version, work out its columns and
    save it once; a save clears the line's difference category, explanation and approval."""
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team may edit bid-form lines"})
    if not bid_line.strip():
        raise GridInputError({"bid_line": "give the bid line"})
    _check(bid, inputs)
    version = latest_version(bid)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        line = BidformLine.objects.filter(bid=bid, version=version, bid_line=bid_line).first()
        if line is None:
            line = BidformLine(bid=bid, version=version, bid_line=bid_line, created_by=by)
        else:
            line.updated_by = by
        for name in ("bid_item", "form", "description", "unit", "rounding_rule", "line_type"):
            setattr(line, name, getattr(inputs, name))
        line.unit_rate_basis = inputs.unit_rate_basis
        line.in_evaluated_total = inputs.in_evaluated_total
        line.qty_variance_risk_id = inputs.qty_variance_risk_id or None
        given = {k: getattr(inputs, k) for k in ("owner_qty", "internal_qty")}
        given |= {k: getattr(inputs, k) for k in ("alloc_indirects", "alloc_markup")}
        worked = compute(inputs, _rollups(bid).get(inputs.bid_item, []))
        for name, value in (given | worked).items():
            setattr(line, name, value)
        line.difference_category, line.explanation, line.explanation_approval = None, "", None
        line.save()
        for after in _after_save:
            after(bid, by)
        line.refresh_from_db()
    return line


def allowed_categories(bid: Bid) -> frozenset[str]:
    """Q4 as snapshotted at bid start (4D.6); nothing allowed without a snapshot."""
    row = (
        BidCaptureValue.objects.filter(bid=bid, field_id="company_defaults")
        .order_by("-version__seq")
        .first()
    )
    text = str((row.value_json.get("values") or {}).get("Q4", "")) if row else ""
    return frozenset(c for c, phrase in Q4_PHRASES.items() if phrase in text.lower())


def approve_difference(
    bid_id: uuid.UUID, bid_line: str, category: str, explanation: str, approval: ApprovalRecord
) -> BidformLine:
    """7.7 step 5: the bid's Pricing Approver approves one line's difference in an allowed
    category with a written explanation (a step 6 step_approval row)."""
    with transaction.atomic(), audit_context(person=approval.person, source="user"):
        bid = Bid.objects.select_for_update().get(bid_id=bid_id)
        line = BidformLine.objects.filter(
            bid=bid, version=latest_version(bid), bid_line=bid_line
        ).first()
        if line is None:
            raise steps.StepRefused(f"there is no bid line {bid_line}")
        if category not in allowed_categories(bid):
            raise steps.StepRefused(f"{category} is not an allowed difference (Appendix B Q4)")
        if not explanation.strip():
            raise steps.StepRefused("write the explanation of the difference")
        if tracked(line, "difference").value is None:
            raise steps.StepRefused("an Unknown difference cannot be approved (7.7)")
        steps._check_approval(bid, approval, Designation.PRICING_APPROVER.value)
        record = steps._save_approval(
            bid, STEP, ApprovalAction.RECONCILIATION_DIFFERENCE, approval, None
        )
        line.difference_category, line.explanation = category, explanation.strip()
        line.explanation_approval, line.updated_by_id = record, int(approval.person)
        line.save()
    return line


def _line_failures(ln: BidformLine, allowed: frozenset[str]) -> list[str]:
    diff, variance = tracked(ln, "difference"), tracked(ln, "qty_variance")
    out: list[str] = []
    name = f"Line {ln.bid_line}"
    if variance.marker is not Marker.NOT_APPLICABLE and variance.value != 0:
        if not ln.qty_variance_risk_id:
            out.append(f"{name}: quantity variance not in the risk log (T9)")
    if diff.value is None:
        return [*out, f"{name}: difference Unknown ({diff.reason or diff.marker})"]
    if diff.value == 0 and ln.in_evaluated_total:
        return out
    approval = ln.explanation_approval
    if ln.difference_category not in allowed:
        out.append(f"{name}: difference {diff.value} has no allowed category")
    elif approval is None or approval.cleared_at is not None or not ln.explanation:
        out.append(f"{name}: difference {diff.value} not explained and approved")
    return out


def _compare(what: str, ours: Tracked, theirs: Tracked) -> list[str]:
    gap = safe(lambda: ours - theirs, what).rounded()
    if gap.value is None:
        return [f"{what}: difference Unknown"]
    return [] if gap.value == 0 else [f"{what}: difference {gap.value}"]


def reconcile(bid: Bid) -> Reconciliation:
    """7.7 step 5 for the bid's latest version (three queries)."""
    rows = lines(bid)
    summary = markups.price_summary(bid)
    allowed = allowed_categories(bid)
    found = Reconciliation(
        internal_estimate=summary.cost,
        approved_price=summary.price,
        bid_lines=total(tracked(r, "extended") for r in rows).as_tracked(),
        evaluated=total(tracked(r, "evaluated_amount") for r in rows).as_tracked(),
    )
    if not rows:
        found.failures.append("No bid-form lines (T10)")
        return found
    costed = total(
        [tracked(r, "cost_rollup") for r in rows] + [tracked(r, "alloc_indirects") for r in rows]
    ).as_tracked()
    selling = total(tracked(r, "selling_price") for r in rows).as_tracked()
    found.failures.extend(_compare("Internal estimate total vs bid lines", summary.cost, costed))
    found.failures.extend(_compare("Approved selling price vs bid lines", summary.price, selling))
    for r in rows:
        found.failures.extend(_line_failures(r, allowed))
    return found


class AtS6:
    """AT-S6 Bid-form reconciliation (11.3): zero difference passes; an allowed-category
    difference with explanation and Pricing Approver approval passes; an unexplained,
    unapproved or Unknown difference fails."""

    id = TEST_ID

    def evaluate(self, ctx: BidContext) -> TestResult:
        failures = reconcile(ctx.bid).failures
        return TestResult.failed(failures) if failures else TestResult.passed()


def load() -> None:
    """Called by apps.py: AT-S6 replaces step 6's Not built yet stand-in (B18a)."""
    acceptance.register(AtS6())
