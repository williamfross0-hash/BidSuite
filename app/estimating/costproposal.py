"""7.5b cost proposals: cost elements, data certification and gate G-16 (block B50).

A bid is on the cost-proposal path when its Q4 payment type is "Cost proposal" (B23's
CostProposal strategy). Its inputs are kept per bid version (CostProposal, CostElement,
CostIndirectRate) and fill the B23 PricingContext (fill(), used by pricing.context_for).

Gate G-16 (4D.5): HOLD while a cost element, a rate or rate source, the data-requirement
decision or, when certified data is required, the data-currency date is missing; these
also hold step 6 acceptance and price approval (step 7). When certified data is required
the Authorized Official's certificate record is needed too (7.5b "after price agreement"),
so it holds release (READY) but not step 6.

TODO(design): 7.5b "When it applies: procurement_phase RFP or NegotiatedRevision, a
sole-source buy, or a prime's request for cost data": sole-source and a prime's request
are not recorded, so the path is selected by Q4 = "Cost proposal" only.
TODO(design): 7.5b "after price agreement": price agreement with the buyer is not
recorded; the certificate is accepted at any time once the date is recorded.
B72b (AT-CP3 first half): on cost-type work, CAS applicability and accounting-system
adequacy (costcompliance.py) are G-16 inputs: while either is Unknown they hold step 6 and
price approval like a missing element. B73a (AT-CP3 second half): the data decision
records the certified-data threshold row the bid picks (thresholds.pick: its
regulation_baseline and expected award date, 4D.4 D); G-16 stays Not verified while no row
was recorded, the row was not checked, or the bid would pick another row now (decide again).
TODO(design): 7.5b does not say whether the decision is refused when no row can be picked;
it is recorded with no row and G-16 stays Not verified.
TODO(design): 7.5b names no owner for entering elements and rates or for the data
decision; any caller may write them (pages come later); the certificate is the bid's
Authorized Official's (5.4).
"""

from __future__ import annotations

import dataclasses
import uuid
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import acceptance, costcompliance, evaluation, reconcile, thresholds
from app.estimating.acceptance import TestResult
from app.estimating.grids import GridInputError
from app.estimating.models import (
    ALLOWABILITY,
    COST_ELEMENT_NAMES,
    DATA_REQUIREMENTS,
    Bid,
    BidAction,
    BidApproval,
    BidRouting,
    CostElement,
    CostIndirectRate,
    CostProposal,
    RegulatoryCheck,
)
from app.estimating.pricing import (
    Allowability,
    CostLine,
    FindingKind,
    IndirectRate,
    PricingContext,
    PricingResult,
)
from app.estimating.release import latest_version
from app.estimating.strategies import CostProposalStrategy
from app.estimating.transitions import file_of, is_authorized_official
from app.rules.tracked import Tracked, total

PAYMENT_TYPE = CostProposalStrategy.payment_type
GATE_ID = "G-16"
THRESHOLD_LINE = (
    "Certified-data threshold row (AT-CP3) Not verified: the data decision records no"
    " threshold row for the bid's regulation baseline and expected award date (4D.4 D)"
)
THRESHOLD_MOVED = (
    "The bid now picks another certified-data threshold row (baseline or expected award"
    " date changed): record the data decision again (AT-CP3)"
)
HELD_STEPS = (6, 7)  # step 6 acceptance and price approval (4D.5 G-16)
CERTIFIED = "Certified"


def applies(bid: Bid) -> bool:
    """Q4 is "Cost proposal" (one query every time, so evaluation stays set-based)."""
    q4 = BidRouting.objects.filter(bid_id=bid.pk).values_list("q4_payment", flat=True).first()
    return (q4 or "").strip() == PAYMENT_TYPE


def proposal(bid: Bid) -> CostProposal | None:
    """The latest version's cost-proposal header, or None."""
    return CostProposal.objects.filter(bid=bid).order_by("-version__seq").first()


def _refuse(**errors: str) -> GridInputError:
    return GridInputError(errors)


def start(
    bid: Bid, *, by: User, fccm_claimed: bool = False, cost_type_work: bool = False
) -> CostProposal:
    """Create (or update the flags of) the latest version's cost-proposal header."""
    version = latest_version(bid)
    if version is None:
        raise _refuse(**{"": "the bid has no version"})
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = CostProposal.objects.filter(version=version).first()
        if row is None:
            row = CostProposal(version=version, bid=bid, created_by=by)
        else:
            row.updated_by = by
        row.fccm_claimed, row.cost_type_work = fccm_claimed, cost_type_work
        row.save()
    return row


def _header(bid: Bid) -> CostProposal:
    row = proposal(bid)
    version = latest_version(bid)
    if row is None or version is None or row.version_id != version.pk:
        raise _refuse(**{"": "start the cost proposal for the latest bid version first"})
    return row


def add_element(
    bid: Bid,
    *,
    element: str,
    description: str,
    amount: Tracked,
    by: User,
    allowability: str = Allowability.NOT_VERIFIED.value,
    basis: str = "",
    rate_source: str | None = None,
) -> CostElement:
    """One 7.5b cost element line. A labor line carries hours × rate already worked out
    and its rate source (rate_source "" = a rate with no source; None = no rate)."""
    header = _header(bid)
    errors = {}
    if element not in COST_ELEMENT_NAMES:
        errors["element"] = f"one of: {', '.join(COST_ELEMENT_NAMES)}"
    if allowability not in ALLOWABILITY:
        errors["allowability"] = f"one of: {', '.join(ALLOWABILITY)}"
    if not description.strip():
        errors["description"] = "required"
    if errors:
        raise GridInputError(errors)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = CostElement(
            proposal=header,
            bid=bid,
            element=element,
            description=description,
            allowability=allowability,
            basis=basis,
            rate_source=rate_source,
            created_by=by,
        )
        row.amount = amount  # type: ignore[assignment]
        row.save()
    return row


def add_indirect_rate(
    bid: Bid, *, name: str, rate: Tracked, base: Tracked, by: User
) -> CostIndirectRate:
    """An indirect cost: rate (a fraction, with its source in rate.source_ref) × base."""
    header = _header(bid)
    if not name.strip():
        raise _refuse(name="required")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = CostIndirectRate(proposal=header, bid=bid, name=name, created_by=by)
        row.rate = rate  # type: ignore[assignment]
        row.base = base  # type: ignore[assignment]
        row.save()
    return row


def decide_data_requirement(bid: Bid, decision: str, check_id: str, *, by: User) -> CostProposal:
    """7.5b: whether certified data, other data or no data is required, from a
    regulatory_check of this bid. Certified needs the check to say it applies (Yes). The
    decision records the certified-data threshold row the bid picks now (B73a, AT-CP3)."""
    header = _header(bid)
    try:
        check = RegulatoryCheck.objects.filter(bid=bid, check_id=uuid.UUID(check_id)).first()
    except ValueError:
        check = None
    if decision not in DATA_REQUIREMENTS:
        raise _refuse(data_requirement=f"one of: {', '.join(DATA_REQUIREMENTS)}")
    if check is None:
        raise _refuse(data_check="a regulatory_check of this bid is required (7.5b)")
    if decision == CERTIFIED and check.applies != "Yes":
        raise _refuse(data_check="the regulatory_check does not say certified data applies")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        header.data_requirement, header.data_check, header.updated_by = decision, check, by
        header.data_threshold = thresholds.pick(bid, thresholds.CERTIFIED_DATA).row
        header.save()
    return header


def record_data_currency_date(bid: Bid, day: date, *, by: User) -> CostProposal:
    """7.5b: the data-currency date of certified cost or pricing data."""
    header = _header(bid)
    if header.data_requirement != CERTIFIED:
        raise _refuse(data_currency_date="recorded only when certified data is required")
    if day > timezone.localdate():
        raise _refuse(data_currency_date="cannot be in the future")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        header.data_currency_date, header.updated_by = day, by
        header.save()
    return header


def record_certificate(bid: Bid, evidence_file_id: str, *, by: User) -> BidApproval:
    """7.5b: the Authorized Official records the certificate of current cost or pricing
    data as a human approval with evidence (5.4)."""
    header = _header(bid)
    evidence = file_of(bid, evidence_file_id)
    errors = {}
    if not is_authorized_official(bid, by):
        errors[""] = "only the bid's Authorized Official records the certificate (7.5b)"
    if header.data_requirement != CERTIFIED:
        errors["data_requirement"] = "certified data is not required on this bid"
    elif header.data_currency_date is None:
        errors["data_currency_date"] = "record the data-currency date first"
    if evidence is None:
        errors["evidence"] = "the record needs an evidence file of this bid (5.4)"
    if errors or evidence is None:
        raise GridInputError(errors)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return BidApproval.objects.create(
            bid=bid,
            version=header.version,
            action=BidAction.COST_DATA_CERTIFICATE,
            person=by,
            official_name=by.get_full_name() or by.username,
            designation=Designation.AUTHORIZED_OFFICIAL.value,
            on=timezone.localdate(),
            evidence=evidence,
            created_by=by,
        )


def fill(bid: Bid, c: PricingContext) -> PricingContext:
    """The PricingContext with the latest version's cost-proposal inputs (B23 fields)."""
    header = proposal(bid)
    if header is None:
        return c
    lines = tuple(
        CostLine(
            element=e.element,
            description=e.description,
            amount=e.amount,  # type: ignore[arg-type]
            allowability=Allowability(e.allowability),
            basis=e.basis,
            rate_source=e.rate_source,
        )
        for e in header.elements.order_by("created_at")
    )
    rates = tuple(
        IndirectRate(name=r.name, rate=r.rate, base=r.base)  # type: ignore[arg-type]
        for r in header.indirect_rates.order_by("created_at")
    )
    return dataclasses.replace(
        c,
        cost_type_work=header.cost_type_work,
        cost_lines=lines,
        indirect_rates=rates,
        fccm_claimed=header.fccm_claimed,
        data_requirement="" if header.data_requirement == "Unknown" else header.data_requirement,
        data_currency_date=header.data_currency_date,
    )


def _context(bid: Bid) -> PricingContext:
    return fill(bid, PricingContext(payment_type=PAYMENT_TYPE))


# TODO(design): 7.5b does not say how the cost volume ties to the price schedule. The T10
# lines must add up to the cost-proposal price within TIE (line rounding), BS-073.
TIE = Decimal("1.00")


def proposed_price(bid: Bid) -> PricingResult:
    """7.5b: the cost elements plus each indirect rate times its base, Unallowable out."""
    return CostProposalStrategy().price(_context(bid))


def tie_problems(bid: Bid) -> list[str]:
    rows = reconcile.lines(bid) if applies(bid) and proposal(bid) else []
    if not rows:
        return []
    price = proposed_price(bid).price.value
    lines = total(reconcile.tracked(r, "extended") for r in rows).as_tracked().value
    if price is None or lines is None:
        return ["Cost-proposal price or price-schedule total is Unknown"]
    if abs(price - lines) <= TIE:
        return []
    return [f"Price schedule total {lines:,.2f} differs from the cost-proposal price {price:,.2f}"]


def input_problems(bid: Bid) -> list[str]:
    """G-16's missing inputs (element, rate, rate source, data decision, data-currency
    date; on cost-type work also CAS applicability and accounting-system adequacy, B72b):
    they hold step 6 acceptance and price approval. Empty off the path."""
    if not applies(bid):
        return []
    header = proposal(bid)
    if header is None:
        return ["Cost proposal not started for this bid version"]
    found = CostProposalStrategy().validate(_context(bid))
    held = [f.message for f in found if f.kind is FindingKind.HOLD]
    held += costcompliance.problems(header) if header.cost_type_work else []
    return held + tie_problems(bid)


def certificate_problems(bid: Bid) -> list[str]:
    header = proposal(bid)
    if header is None or header.data_requirement != CERTIFIED:
        return []
    signed = BidApproval.objects.filter(
        bid=bid, version_id=header.version_id, action=BidAction.COST_DATA_CERTIFICATE
    ).exists()
    return [] if signed else ["Certificate of current cost or pricing data not recorded"]


def threshold_problems(bid: Bid) -> list[str]:
    """AT-CP3 second half: the threshold row the data decision recorded, still the one the
    bid picks and checked (thresholds.state)."""
    header = proposal(bid)
    if header is None or header.data_threshold is None:
        return [THRESHOLD_LINE]
    now = thresholds.pick(bid, thresholds.CERTIFIED_DATA)
    if now.row is None or now.row.pk != header.data_threshold_id:
        return [THRESHOLD_MOVED]
    return [f"Certified-data threshold row Not verified: {r}" for r in now.reasons]


def gate(bid: Bid) -> TestResult:
    """Gate G-16 (4D.5, 7.5b): Failed while an input or the certificate is missing;
    Not verified while the AT-CP3 threshold row is not settled; Passed off the path or
    once it is."""
    if not applies(bid):
        return TestResult.passed()
    reasons = input_problems(bid) + certificate_problems(bid)
    if reasons:
        return TestResult.failed(reasons)
    open_ = threshold_problems(bid)
    return TestResult.not_verified("; ".join(open_)) if open_ else TestResult.passed()


def load() -> None:
    evaluation.register(
        evaluation.Kind.GATE, GATE_ID, gate, name="Cost-proposal inputs", holds=True
    )
    for step in HELD_STEPS:
        acceptance.register_guard(step, GATE_ID, input_problems)
