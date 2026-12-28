"""Letters made for one record of a bid (block B157; bsbugs BS-087; design 7.10 LT02 and LT13,
7.13, 5.6).

- rfi_html(): the request for information of one T8 RFI: its question, where it is in the
  documents and the suggested answer, with room for the reply. The price impact, the owner and
  the source are internal and never shown.
- change_html(): the change order request of one contract change: what changed, the requested
  cost by part, the days and the basis. The signature is left blank.
- request_amounts() / approve_amount(): the figures of a change (ChangeAmount).

A letter that names another supplier, its quote number or its price is refused (5.6).

TODO(design): 7.10 offers LT02 and LT13 as blank Word files only (owner request 2026-12-28).
Built from their blanks. Any bid-team member makes a letter; the Contracts Lead records an
approved amount. Response-due dates are not held on an RFI, so that blank is left to write in.
"""

from collections.abc import Mapping
from typing import Any

from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import BidFile, User
from app.core.pdflock import html_to_pdf
from app.estimating import ethics, outputs, priceschedule, wagedecisions
from app.estimating.models import (
    CHANGE_COSTS,
    AwardSetup,
    Bid,
    BidOutput,
    BidPrime,
    BidTeamMember,
    ChangeAmount,
    ContractChange,
    Rfi,
)
from app.estimating.rawdata import banner
from app.estimating.reconcile import tracked
from app.estimating.typed import EntryRefused, amount, put
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

SOURCE = "Contract change"


def _addressee(bid: Bid) -> str:
    """The owner; on a subcontract bid with one prime, that prime; with several, blank."""
    primes = list(BidPrime.objects.filter(bid=bid).order_by("prime_name"))
    if not primes:
        return bid.owner_agency
    return primes[0].prime_name if len(primes) == 1 else ""


def _context(bid: Bid, **more: Any) -> dict[str, Any]:
    return {
        "bid": bid,
        "to": _addressee(bid),
        "offeror": priceschedule.offeror(bid),
        "letterhead": priceschedule.letterhead(bid),
        "marking": banner(bid),
        "today": timezone.localdate(),
        **more,
    }


def money(value: Tracked) -> str:
    if value.marker is Marker.NOT_APPLICABLE:
        return "Not applicable"
    text = priceschedule._money(value.to_cents())
    return f"{text} (Not verified)" if value.marker is Marker.NOT_VERIFIED else text


def rfi_html(rfi: Rfi) -> str:
    return render_to_string("estimating/rfi_letter_pdf.html", _context(rfi.bid, rfi=rfi))


def latest(change: ContractChange, stage: ChangeAmount.Stage) -> ChangeAmount | None:
    rows = ChangeAmount.objects.filter(change=change, stage=stage.value)
    return rows.order_by("-created_at").first()


def change_html(change: ContractChange) -> str:
    asked = latest(change, ChangeAmount.Stage.REQUESTED)
    if asked is None:
        raise outputs.OutputRefused("Enter what the change costs first.")
    unsure = [n for n in (*CHANGE_COSTS, "amount") if tracked(asked, n).value is None
              and tracked(asked, n).marker is not Marker.NOT_APPLICABLE]  # fmt: skip
    setup = AwardSetup.objects.filter(bid=change.bid).first()
    days = tracked(asked, "days")
    return render_to_string("estimating/change_request_pdf.html", _context(
        change.bid, change=change, asked=asked, unsure=unsure,
        contract=setup.contract_number if setup else "",
        costs=[(n.title(), money(tracked(asked, n))) for n in CHANGE_COSTS],
        amount=money(tracked(asked, "amount")),
        days="Unknown" if days.value is None else f"{days.value.normalize():f}",
    ))  # fmt: skip


def _make(bid: Bid, kind: str, stem: str, html: str, by: User) -> BidOutput:
    found = ethics.foreign_supplier_content(html, bid, _addressee(bid))
    if found:  # 5.6, 7.9c
        raise outputs.OutputRefused("The letter would carry " + "; ".join(found) + ".")
    return outputs.keep(bid, kind, stem, "pdf", html_to_pdf(html), by=by)


def make_rfi(bid: Bid, rfi_id: str, *, by: User) -> BidOutput:
    rfi = Rfi.objects.filter(bid=bid, rfi_id=rfi_id).select_related("bid").first()
    if rfi is None:
        raise outputs.OutputRefused("Choose an RFI of this bid.")
    return _make(bid, "rfi-letter", f"RFI_{rfi.rfi_id}", rfi_html(rfi), by)


def make_change(change: ContractChange, *, by: User) -> BidOutput:
    stem = f"Change_Request_{change.change_no}"
    return _make(change.bid, "change-request", stem, change_html(change), by)


def _team(bid: Bid, by: User) -> None:
    if not BidTeamMember.objects.filter(bid=bid, user=by).exists():
        raise EntryRefused("only the bid team records contract changes")


def request_amounts(change: ContractChange, data: Mapping[str, str], *, by: User) -> ChangeAmount:
    """What the company asks for: each cost part, the days and the basis. Totals it."""
    _team(change.bid, by)
    basis = data.get("basis", "").strip()
    if not basis:
        raise EntryRefused("say what the costs are based on")
    source = f"Entered on {change.change_no}"
    none = "none on this change"
    parts = {n: amount(data.get(n, ""), n.title(), source, zero=none, negative=True).to_cents()
             for n in CHANGE_COSTS}  # fmt: skip
    row = ChangeAmount(change=change, stage=ChangeAmount.Stage.REQUESTED.value, basis=basis,
                       created_by=by)  # fmt: skip
    put(row, parts)
    put(row, {
        "amount": total(parts.values()).as_tracked(),
        "days": amount(data.get("days", ""), "Days", source, zero="no time asked for",
                       negative=True),
    })  # fmt: skip
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        row.save()
    return row


def approve_amount(
    change: ContractChange, data: Mapping[str, str], evidence: BidFile | None, *, by: User
) -> ChangeAmount:
    """The amount the owner or prime agreed to, with the signed change as evidence. Only the
    Contracts Lead records it; pay applications then bill it."""
    _team(change.bid, by)
    if not wagedecisions.is_contracts_lead(change.bid, by):
        raise EntryRefused("only the bid's Contracts Lead records an approved amount")
    if change.status in ("Withdrawn", "Disputed or claim"):
        raise EntryRefused(f"the change is {change.status}: no amount is approved")
    if evidence is None or evidence.bid_ref != str(change.bid_id):
        raise EntryRefused("choose the signed change order from the bid's files")
    source = f"Signed change {change.change_no}: {evidence.name}"
    value = amount(data.get("amount", ""), "Approved amount", source,
                   zero="a change with no change in price", negative=True, na=False)  # fmt: skip
    if value.value is None:
        raise EntryRefused("give the approved amount")
    row = ChangeAmount(change=change, stage=ChangeAmount.Stage.APPROVED.value, evidence=evidence,
                       basis=data.get("basis", "").strip(), created_by=by)  # fmt: skip
    blank = Tracked.not_applicable("only the total is agreed")
    put(row, dict.fromkeys(CHANGE_COSTS, blank))
    days = amount(data.get("days", ""), "Days", source, zero="no change in time", negative=True)
    put(row, {"amount": value.to_cents(), "days": days})
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        row.save()
    return row
