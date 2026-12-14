"""Prime contract closeout (block B74a; design 7.12a, 11.6, AT-A3).

open_closeout() starts the checklist on an AWARDED bid, one row per T1 row the Contracts Lead
names as concerning completion. Each row passes or is Not applicable with a reason
(mark_row). record_final_payment() records the final payment date with its evidence file and
starts the retention clock (core.retention). approve() is refused while a row is open, a PO
or subcontract package is not CLOSED (or WITHDRAWN, 9.9) or no final payment is recorded.

TODO(design): 7.12a "seeded from the contract's T1 rows that concern completion": no T1 column
marks completion, so the Contracts Lead names the rows; the typical rows are not invented.
TODO(design): 7.12a "When the last deliverable is accepted" is not checked (no acceptance
record for the prime); a WITHDRAWN package is read as closed for this purpose.
TODO(design): 11.6 regulatory period: the period (years) comes with a verified regulatory_check
of the bid (FAR 4.703 and 4.705 are the starting point there, Not verified here); without
one it stays Unknown and the clock end date stays Unknown (core.retention).
TODO(design): 5.4 approval_record is not built: the approval is kept on prime_closeout.
"""

from datetime import date

from django.apps import apps
from django.db import transaction
from django.utils import timezone

from app.core import retention
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import BidFile, User
from app.estimating import regulatory, steps
from app.estimating.models import (
    CLOSEOUT_RESULTS,
    Bid,
    ComplianceReq,
    PrimeCloseout,
    PrimeCloseoutRow,
    RegulatoryCheck,
)
from app.rules.contracts import Marker
from app.rules.status import BidStatus, PoStatus

SOURCE = "Prime closeout"  # change_log source (6.1)
LEAD = Designation.CONTRACTS_LEAD.value


class CloseoutRefused(ValueError):
    """A closeout action was refused; the message says why."""


def _lead(bid: Bid, by: User) -> None:
    if not steps._may_act(bid, str(by.pk), LEAD):
        raise CloseoutRefused("only the bid's Contracts Lead may do this (7.12a)")


def _closeout(bid: Bid) -> PrimeCloseout:
    found = PrimeCloseout.objects.filter(bid=bid).first()
    if found is None:
        raise CloseoutRefused("the closeout checklist is not opened")
    return found


def open_closeout(bid: Bid, *, by: User, req_ids: tuple[str, ...] = ()) -> PrimeCloseout:
    _lead(bid, by)
    if bid.status != BidStatus.AWARDED.value:
        raise CloseoutRefused(f"only an awarded contract is closed out; the bid is {bid.status}")
    if PrimeCloseout.objects.filter(bid=bid).exists():
        raise CloseoutRefused("the closeout checklist is already open")
    reqs = list(ComplianceReq.objects.filter(bid=bid, req_id__in=req_ids))
    if len(reqs) != len(set(req_ids)):
        raise CloseoutRefused("every named row must be a T1 row of this bid")
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        closeout = PrimeCloseout.objects.create(bid=bid, created_by=by)
        for n, req in enumerate(sorted(reqs, key=lambda r: r.req_id), start=1):
            PrimeCloseoutRow.objects.create(
                closeout=closeout,
                row_no=n,
                label=req.obligation,
                source_req_id=req.req_id,
                created_by=by,
            )
    return closeout


def add_row(bid: Bid, label: str, *, by: User) -> PrimeCloseoutRow:
    _lead(bid, by)
    closeout = _closeout(bid)
    if closeout.approved_at is not None:
        raise CloseoutRefused("the closeout is approved")
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        return PrimeCloseoutRow.objects.create(
            closeout=closeout,
            row_no=closeout.rows.count() + 1,
            label=label.strip(),
            created_by=by,
        )


def mark_row(bid: Bid, row_no: int, result: str, *, by: User, reason: str = "") -> PrimeCloseoutRow:
    """A row passes, or is Not applicable with a reason (7.12a)."""
    _lead(bid, by)
    closeout = _closeout(bid)
    if closeout.approved_at is not None:
        raise CloseoutRefused("the closeout is approved")
    if result not in CLOSEOUT_RESULTS:
        raise CloseoutRefused(f"result must be one of: {', '.join(CLOSEOUT_RESULTS)}")
    if result == "Not applicable" and not reason.strip():
        raise CloseoutRefused("Not applicable needs a reason")
    row = closeout.rows.get(row_no=row_no)
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE, reason=reason):
        row.result, row.reason, row.updated_by = result, reason.strip(), by
        row.save()
    return row


def record_final_payment(
    bid: Bid,
    on: date,
    evidence_file_id: str,
    *,
    by: User,
    regulatory_check: RegulatoryCheck | None = None,
    regulatory_years: int | None = None,
) -> PrimeCloseout:
    """Record the final payment date with its evidence; this starts the retention clock."""
    _lead(bid, by)
    closeout = _closeout(bid)
    if closeout.final_payment_date is not None:
        raise CloseoutRefused("the final payment date is already recorded")
    evidence = BidFile.objects.filter(bid_ref=str(bid.bid_id), file_id=evidence_file_id).first()
    if evidence is None:
        raise CloseoutRefused("the final payment needs an evidence file of this bid")
    if regulatory_years is not None and (
        regulatory_check is None
        or regulatory_check.bid_id != bid.bid_id
        or regulatory.state(regulatory_check)[0] is not Marker.NONE
    ):
        raise CloseoutRefused("the regulatory period needs a verified regulatory_check (4D.4 D)")
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        closeout.final_payment_date, closeout.final_payment_evidence = on, evidence
        closeout.updated_by = by
        closeout.save()
        try:
            retention.start_clock(
                str(bid.bid_id),
                "FinalPayment",
                on,
                by=str(by.pk),
                regulatory_years=regulatory_years,
                regulatory_check=str(regulatory_check.pk) if regulatory_check else "",
            )
        except retention.RetentionRefused as refused:
            raise CloseoutRefused(str(refused)) from refused
    return closeout


def problems(bid: Bid) -> list[str]:
    """What stops the approval: open rows, packages not closed, no final payment."""
    closeout = _closeout(bid)
    found = [f"row {r.row_no} is open: {r.label}" for r in closeout.rows.filter(result="Open")]
    package = apps.get_model("purchasing", "PoPackage")
    done = (PoStatus.CLOSED.value, PoStatus.WITHDRAWN.value)
    found += [
        f"package {p.package_id} is {p.status} (9.9)"
        for p in package.objects.filter(bid=bid).exclude(status__in=done).order_by("package_id")
    ]
    if closeout.final_payment_date is None:
        found.append("the final payment date is not recorded")
    return found


def approve(bid: Bid, *, by: User) -> PrimeCloseout:
    """The Contracts Lead approves the closeout; refused while problems() lists anything."""
    _lead(bid, by)
    closeout = _closeout(bid)
    if closeout.approved_at is not None:
        raise CloseoutRefused("the closeout is already approved")
    found = problems(bid)
    if found:
        raise CloseoutRefused("closeout cannot be approved: " + "; ".join(found))
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        closeout.approved_by, closeout.approved_designation = by, LEAD
        closeout.approved_at, closeout.updated_by = timezone.now(), by
        closeout.save()
    return closeout
