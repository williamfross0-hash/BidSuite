"""9.9 certified payroll review (B76c; AT-E27).

9.9: "Certified payrolls are reviewed, not just received. Each weekly payroll gets a review
record: every worker's classification mapped to the governing wage decision (7.4d); the
rate and fringe at or above the decision; apprentice or trainee entries only with the
program evidence the contract requires (a regulatory_check); and the payroll signed. A
failed line raises an Exception to the subcontractor with a due date, and the Contracts
Lead records whether payment is withheld. A package on prevailing-wage work closes only
when the final payroll is received and reviewed."

- review_payroll(): a review (PRV-<NNNN>) of a Received payroll of a RELEASED package, one
  line per worker. Each line maps its classification to a Governing wage decision of the
  bid (B59b) and compares the rate and fringe paid with that decision's wage_rate row:
  an Unknown paid rate or fringe is never "at or above" (Failed); a decision rate that is
  not usable leaves the line Not verified. An apprentice or trainee line needs its program
  evidence, a regulatory_check (regulatory.add_check, Not verified until a person verifies
  it): verified with applies Yes passes, applies No fails, otherwise Not verified. Each
  failed line, and an unsigned payroll, raises a purchasing Exception (source New) to the
  package's subcontractor with the due date. Never edited: a new review is a new row.
- record_withholding(): the Contracts Lead records whether payment is withheld for a failed
  review, with a reason (PayrollWithholding, WHP-<NNNN>).
- reviewed(): the newest review of a payroll is signed Yes and has no Not verified line;
  closeout.problems() needs it for the final payroll where a final payroll is required.

TODO(design): 9.9 gives no result list, ID forms or reviewer: Passed / Failed / Not verified;
PRV-, WHP-<NNNN>; any bid-team member reviews. A review with no worker lines (no covered
work that week) is accepted. A failed line still counts as reviewed for closeout (9.9 asks
"received and reviewed"); whether an open payroll Exception or a withholding blocks closing
is not stated (not wired).
TODO(design): 9.2a has no due-date column on purchasing_exception (adding one rebuilds the
table): the due date is kept on the review (due) and written into the Exception's action.
The Exception's owner is the payroll's owner (a bid-team person); the subcontractor is the
vendor of the package's Selected quotes, linked as a Vendor record (owner is a user ID).
TODO(design): the apprentice or trainee wage (the program's percentage of the journeyman
rate) is not a BidSuite field: an apprentice line is judged on its program evidence only,
and its rate and fringe are recorded, not compared with the journeyman rate.
TODO(design): no Governing decision on the bid, or several with none named, leaves a line
Not verified (the bid's data, not the subcontractor's); a classification not in the decision
fails (AT-E10 reads it as Unknown labour cost at bid time).
"""

import uuid
from dataclasses import dataclass
from datetime import date

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import regulatory
from app.estimating import wagedecisions as wd
from app.estimating.models import Bid, RegulatoryCheck, WageDecision
from app.purchasing.closeout import _file, _next_id, _package
from app.purchasing.contracts import LinkedRecord
from app.purchasing.exceptions import link
from app.purchasing.flowdowns import _open
from app.purchasing.models import (
    CertifiedPayroll,
    LineResult,
    PayrollReview,
    PayrollReviewLine,
    PayrollStatus,
    PayrollWithholding,
    PurchasingException,
    PurchasingItem,
    Quote,
    Signed,
    Vendor,
)
from app.purchasing.vendors import log_exception
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

SOURCE = "Certified payroll review"  # change_log source (6.1)
GOVERNING = "Governing"


class PayrollReviewRefused(ValueError):
    """A review or a withholding record was refused; the message says why."""


@dataclass(frozen=True)
class WorkerLine:
    """One worker line as read from the payroll. decision: the wage decision label
    ("<identifier> / Mod <n>", 7.4d rule 4), blank = the bid's one Governing decision.
    An apprentice or trainee line names its program-evidence check (program_check_id) or
    gives the citation of a new one (program)."""

    worker: str
    classification: str
    rate: Tracked
    fringe: Tracked
    decision: str = ""
    apprentice: bool = False
    program_check_id: uuid.UUID | None = None
    program: str = ""


@dataclass(frozen=True)
class Judged:
    decision: WageDecision | None
    check: RegulatoryCheck | None
    result: LineResult
    reasons: str


def _governing(bid: Bid, label: str) -> tuple[WageDecision | None, str]:
    found = [d for d in wd.decisions(bid) if d.status == GOVERNING]
    if label.strip():
        named = wd.resolve(found, label)
        return named, "" if named else f"{label.strip()} is not a Governing wage decision"
    if len(found) == 1:
        return found[0], ""
    if not found:
        return None, "no Governing wage decision on the bid (7.4d rule 2)"
    return None, "several wage decisions govern; name the one this line falls under"


def _compare(what: str, paid: Tracked, owed: Tracked) -> tuple[str, str]:
    """(failed reason, not verified reason) for one paid value against the decision."""
    if paid.value is None:  # 9.9: Unknown is never "at or above"
        return f"{what} paid is Unknown", ""
    if not owed.usable or owed.value is None:
        return "", f"{what} of the decision is {owed.marker or 'Unknown'}"
    if not paid.ge(owed):
        cents = paid.to_cents().value, owed.to_cents().value  # 5.1: money shown to the cent
        return f"{what} paid {cents[0]} is below the decision's {cents[1]}", ""
    return "", ""


def _program(bid: Bid, user: User, line: WorkerLine, package_id: str) -> RegulatoryCheck:
    if line.program_check_id:
        check = RegulatoryCheck.objects.filter(bid=bid, check_id=line.program_check_id).first()
        if check is None:
            raise PayrollReviewRefused("the program evidence check is not of this bid")
        return check
    if not line.program.strip():
        raise PayrollReviewRefused(
            f"{line.worker}: an apprentice or trainee entry needs its program evidence (9.9)"
        )
    return regulatory.add_check(
        bid, "Clause", line.program, by=user, package_item_id=package_id, material="Y"
    )


def _judge(bid: Bid, user: User, line: WorkerLine, package_id: str) -> Judged:
    failed: list[str] = []
    unsure: list[str] = []
    decision, why = _governing(bid, line.decision)
    if why:
        (failed if line.decision.strip() else unsure).append(why)
    check = _program(bid, user, line, package_id) if line.apprentice else None
    if check is not None:
        marker, reason = regulatory.state(check)
        if marker is not Marker.NONE:
            unsure.append(f"program evidence Not verified: {reason}")
        elif check.applies != "Yes":
            failed.append("program evidence does not support the apprentice or trainee entry")
    if decision is not None:
        rate = next((r for r in decision.rates.all() if r.classification == line.classification),
                    None)  # fmt: skip
        if rate is None:
            failed.append(f"classification {line.classification} not in {wd.label(decision)}")
        elif not line.apprentice:  # apprentice wage: see TODO(design) above
            for what, paid, owed in (
                ("rate", line.rate, getattr(rate, "base_rate")),  # noqa: B009 (TrackedField)
                ("fringe", line.fringe, getattr(rate, "fringe")),  # noqa: B009
            ):
                bad, maybe = _compare(what, paid, owed)
                failed += [bad] if bad else []
                unsure += [maybe] if maybe else []
    result = (
        LineResult.FAILED if failed else LineResult.NOT_VERIFIED if unsure else LineResult.PASSED
    )
    return Judged(decision, check, result, "; ".join(failed + unsure))


def _subcontractors(bid: Bid, package_id: str) -> list[Vendor]:
    chosen = PurchasingItem.objects.filter(
        bid=bid, package_id=package_id, selected_quote_id__isnull=False
    ).values_list("selected_quote_id", flat=True)
    ids = Quote.objects.filter(bid=bid, quote_id__in=list(chosen)).values_list(
        "vendor_id", flat=True
    )
    return list(Vendor.objects.filter(bid=bid, vendor_id__in=[i for i in ids if i]))


def _raise(
    bid: Bid, user: User, payroll: CertifiedPayroll, what: str, due: date
) -> PurchasingException:
    subs = _subcontractors(bid, payroll.package_id)
    names = ", ".join(f"{v.legal_name} ({v.vendor_id})" for v in subs)
    names = names or "the subcontractor (Unknown)"
    exc = log_exception(
        bid,
        user,
        f"Certified payroll {payroll.payroll_id}, week ending {payroll.week_ending}: {what}",
        evidence=f"Certified payroll {payroll.payroll_id} ({payroll.package_id})",
        consequence="The payroll does not meet the governing wage decision (9.9)",
        action_needed=f"{names}: correct the payroll and resubmit; due {due.isoformat()}",
        owner=str(payroll.owner_id),
    )
    link(exc, LinkedRecord.PACKAGE, payroll.package_id, user)
    for vendor in subs:
        link(exc, LinkedRecord.VENDOR, vendor.vendor_id, user)
    return exc


def review_payroll(
    bid_id: uuid.UUID,
    payroll_id: str,
    *,
    by: str,
    lines: list[WorkerLine],
    signed: Signed,
    signed_evidence_file_id: str | None = None,
    due: date | None = None,
    today: date | None = None,
) -> PayrollReview:
    """The review record of one Received payroll; failed lines raise Exceptions."""
    bid, user = _open(bid_id, by)
    payroll = CertifiedPayroll.objects.filter(bid=bid, payroll_id=payroll_id).first()
    if payroll is None:
        raise PayrollReviewRefused(f"{payroll_id} is not a payroll of this bid")
    _package(bid, payroll.package_id)
    if payroll.status != PayrollStatus.RECEIVED.value:
        raise PayrollReviewRefused(f"{payroll_id} is {payroll.status}; only a Received one")
    signed = Signed(signed)
    evidence = _file(bid, signed_evidence_file_id) if signed is Signed.YES else None
    for line in lines:
        if not line.worker.strip() or not line.classification.strip():
            raise PayrollReviewRefused("each line names its worker and classification")
        if Marker.NOT_APPLICABLE in (line.rate.marker, line.fringe.marker):
            raise PayrollReviewRefused(f"{line.worker}: a rate or fringe is never Not applicable")
    day = today or timezone.localdate()
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        judged = [(line, _judge(bid, user, line, payroll.package_id)) for line in lines]
        failing = signed is Signed.NO or any(j.result is LineResult.FAILED for _, j in judged)
        if failing and (due is None or due < day):
            raise PayrollReviewRefused("a failed review needs a due date, today or later (9.9)")
        when = due or day
        review = PayrollReview(
            bid=bid, review_id=_next_id(PayrollReview, "review_id", bid, "PRV-"),
            payroll_id=payroll_id, signed=signed.value, signed_evidence=evidence,
            due=due if failing else None, created_by=user,
        )  # fmt: skip
        if signed is Signed.NO:
            review.issue_id = _raise(bid, user, payroll, "the payroll is not signed", when).issue_id
        review.save(force_insert=True)
        for no, (line, j) in enumerate(judged, start=1):
            row = PayrollReviewLine(
                bid=bid, review_id=review.review_id, line_no=no, worker=line.worker.strip(),
                classification=line.classification.strip(), decision=j.decision,
                apprentice=line.apprentice, program_check=j.check, result=j.result.value,
                reasons=j.reasons, created_by=user,
            )  # fmt: skip
            setattr(row, "rate", line.rate)  # noqa: B010 (TrackedField)
            setattr(row, "fringe", line.fringe)  # noqa: B010
            if j.result is LineResult.FAILED:
                what = f"{row.worker} ({row.classification}): {j.reasons}"
                row.issue_id = _raise(bid, user, payroll, what, when).issue_id
            row.save(force_insert=True)
        return review


def review_lines(bid_id: uuid.UUID, review_id: str) -> list[PayrollReviewLine]:
    return list(
        PayrollReviewLine.objects.filter(bid_id=bid_id, review_id=review_id).order_by("line_no")
    )


def failed(bid_id: uuid.UUID, review_id: str) -> bool:
    """True when the review raised an Exception (a failed line or an unsigned payroll)."""
    review = PayrollReview.objects.get(bid_id=bid_id, review_id=review_id)
    lines = review_lines(bid_id, review_id)
    return review.signed == Signed.NO.value or any(
        r.result == LineResult.FAILED.value for r in lines
    )


def newest_review(bid_id: uuid.UUID, payroll_id: str) -> PayrollReview | None:
    rows = PayrollReview.objects.filter(bid_id=bid_id, payroll_id=payroll_id)
    return max(rows, key=lambda r: int(r.review_id.removeprefix("PRV-")), default=None)


def reviewed(bid_id: uuid.UUID, payroll_id: str) -> bool:
    """The newest review is signed Yes and none of its lines is Not verified."""
    review = newest_review(bid_id, payroll_id)
    if review is None or review.signed != Signed.YES.value:
        return False
    return all(r.result != LineResult.NOT_VERIFIED.value
               for r in review_lines(bid_id, review.review_id))  # fmt: skip


def record_withholding(
    bid_id: uuid.UUID, review_id: str, *, by: str, withheld: bool, reason: str
) -> PayrollWithholding:
    """The Contracts Lead records whether payment is withheld for a failed review (9.9)."""
    bid, user = _open(bid_id, by)
    if not wd.is_contracts_lead(bid, user):
        raise PayrollReviewRefused("only the bid's Contracts Lead records a withholding (9.9)")
    if not PayrollReview.objects.filter(bid=bid, review_id=review_id).exists():
        raise PayrollReviewRefused(f"{review_id} is not a payroll review of this bid")
    if not failed(bid.bid_id, review_id):
        raise PayrollReviewRefused(f"{review_id} raised no Exception; nothing to withhold for")
    if not reason.strip():
        raise PayrollReviewRefused("give the reason for the withholding decision")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason.strip()):
        return PayrollWithholding.objects.create(
            bid=bid,
            withholding_id=_next_id(PayrollWithholding, "withholding_id", bid, "WHP-"),
            review_id=review_id,
            withheld=withheld,
            reason=reason.strip(),
            created_by=user,
        )


def withholding(bid_id: uuid.UUID, review_id: str) -> PayrollWithholding | None:
    """The newest withholding decision of the review, or None (not recorded)."""
    rows = PayrollWithholding.objects.filter(bid_id=bid_id, review_id=review_id)
    return max(rows, key=lambda r: int(r.withholding_id.removeprefix("WHP-")), default=None)
