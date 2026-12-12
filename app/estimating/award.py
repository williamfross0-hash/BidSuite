"""Award and contract setup (block B49a; design 7.12, 5.3, 4D.5 G-14).

7.12: "When a bid version moves to AWARDED, the bid gets an award-setup record.
Purchasing's Initial Build (9.1) cannot start until it is accepted (gate G-14). The Bid
Manager accepts it, with the Contracts Lead for contract terms."

open_setup() runs inside transitions.record_outcome when a version is AWARDED. The bid team
links the award document (a T2 row) and records the contract record, key dates, differences
from the submitted version and the post-award bonds and insurance. Each difference has an
owner and needs Bid Manager approval, and Pricing Approver approval when the price differs.
The Contracts Lead accepts the contract terms; the Bid Manager then accepts the setup, which
is refused while any difference is unapproved (AT-A1). An accepted setup is not changed.

Build choices (B49a plan, standing approval 2026-12-12), each TODO(design):
- 7.12 does not say whether bonds and insurance must be complete before acceptance: they
  are recorded and listed, not a condition of acceptance.
- 7.12 "compared with the submission snapshot (7.4e)": the snapshot is not required; the
  differences are what the bid team records. B49b: EST-16 (app.ai.awardtask) proposes them
  and an accepted row is added here with source "EST-16" and its citations.
- 7.12 names no designation for recording: any bid-team member records; a difference's
  owner must be on the team. Changes after acceptance belong to 7.13 contract changes.
- 4D.5 G-14 "except an approved at-risk package (9.1)": no at-risk package record exists.
- 7.12 "An SF 30 issued at award is imported as a modification": the modification record
  is 7.13's (not built); the SF 30 can be linked as the award document.
- 7.12 gives no unit for the liquidated-damages rate: ld_rate_basis holds the words.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating.models import (
    AwardArea,
    AwardDifference,
    AwardObligation,
    AwardObligationKind,
    AwardSetup,
    Bid,
    BidVersion,
    Document,
)
from app.estimating.reports import on_team
from app.estimating.steps import _may_act
from app.estimating.transitions import file_of
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked, TrackedDate

SOURCE = "Award setup (7.12)"
MANAGER = Designation.BID_MANAGER.value
PRICING = Designation.PRICING_APPROVER.value
CONTRACTS = Designation.CONTRACTS_LEAD.value


class AwardRefused(Exception):
    """An award-setup action the 7.12 rules do not allow."""


@dataclass(frozen=True)
class SetupState:
    """What keeps the setup open (4D.5 G-14 "Award setup open, differences listed")."""

    accepted: bool
    reasons: tuple[str, ...]
    open_differences: tuple[int, ...]


def setup_of(bid: Bid) -> AwardSetup | None:
    return AwardSetup.objects.filter(bid=bid).first()


def open_setup(bid: Bid, version: BidVersion, *, by: User) -> AwardSetup:
    """Create the bid's award-setup record for the AWARDED version (once per bid)."""
    found = setup_of(bid)
    if found is not None:
        return found
    if version.status != BidStatus.AWARDED.value:
        raise AwardRefused("an award setup opens only when a version moves to AWARDED")
    unknown = TrackedDate.unknown("Not entered")
    row = AwardSetup(bid=bid, version=version, created_by=by)
    for name in ("notice_to_proceed", "contract_start", "contract_completion"):
        setattr(row, name, unknown)
    setattr(row, "ld_rate", Tracked.unknown("Not entered"))  # noqa: B010
    with audit_context(person=str(by.pk), source=SOURCE):
        row.save()
    return row


def _open(bid: Bid, by: User) -> AwardSetup:
    if not on_team(by, bid):
        raise AwardRefused("only the bid team works on the award setup")
    setup = setup_of(bid)
    if setup is None:
        raise AwardRefused("the bid has no award setup: record the award first (5.3)")
    if setup.accepted_at is not None:
        raise AwardRefused("the award setup is accepted; later changes are contract changes")
    return setup


def _save(row: AwardSetup | AwardDifference | AwardObligation, by: User) -> None:
    row.updated_by = by
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        row.save()


def link_award_document(
    bid: Bid, doc_id: str, *, by: User, version_seq: int | None = None
) -> AwardSetup:
    """Link the award, contract, order or notice (a T2 row of the bid). version_seq names
    the version the award names; by default the AWARDED version."""
    setup = _open(bid, by)
    if not Document.objects.filter(bid=bid, doc_id=doc_id).exists():
        raise AwardRefused(f"{doc_id} is not in this bid's document register (T2)")
    if version_seq is not None:
        version = BidVersion.objects.filter(bid=bid, seq=version_seq).first()
        if version is None:
            raise AwardRefused(f"the bid has no version {version_seq}")
        setup.version = version
    setup.award_doc_id = doc_id
    setup.terms_accepted_by = setup.terms_accepted_at = None  # a new document: terms again
    _save(setup, by)
    return setup


def set_contract(
    bid: Bid,
    *,
    by: User,
    contract_number: str | None = None,
    contract_type: str | None = None,
    dates: dict[str, TrackedDate] | None = None,
    ld_rate: Tracked | None = None,
    ld_rate_basis: str | None = None,
) -> AwardSetup:
    """Contract record and key dates. dates keys: notice_to_proceed, contract_start,
    contract_completion. A date or rate without a citation is stored Not verified."""
    setup = _open(bid, by)
    if contract_number is not None:
        setup.contract_number = contract_number.strip()
    if contract_type is not None:
        setup.contract_type = contract_type.strip()
    for name, value in (dates or {}).items():
        if name not in ("notice_to_proceed", "contract_start", "contract_completion"):
            raise AwardRefused(f"unknown key date {name}")
        setattr(setup, name, _cited_date(value))
    if ld_rate is not None:
        setattr(setup, "ld_rate", _cited(ld_rate))  # noqa: B010
    if ld_rate_basis is not None:
        setup.ld_rate_basis = ld_rate_basis.strip()
    setup.terms_accepted_by = setup.terms_accepted_at = None  # changed terms: accept again
    _save(setup, by)
    return setup


def _cited(value: Tracked) -> Tracked:
    if value.marker is Marker.NONE and not value.source_ref:
        return Tracked(value.value, Marker.NOT_VERIFIED, None, value.as_of, "no citation")
    return value


def _cited_date(value: TrackedDate) -> TrackedDate:
    if value.marker is Marker.NONE and not value.source_ref:
        return TrackedDate(value.value, Marker.NOT_VERIFIED, None, value.as_of, "no citation")
    return value


def add_difference(
    bid: Bid,
    *,
    by: User,
    area: str,
    submitted: str,
    awarded: str,
    owner: User,
    price_differs: bool,
    bid_line: str = "",
    source: str = "Manual",
    citations: list[dict[str, object]] | None = None,
) -> AwardDifference:
    """Record one bid-to-award difference with its owner (unapproved). citations: where
    an EST-16 row found it (B49b); approvals are still needed as for any difference."""
    _open(bid, by)
    if area not in AwardArea.values:
        raise AwardRefused(f"area must be one of: {', '.join(AwardArea.values)}")
    if not submitted.strip() or not awarded.strip():
        raise AwardRefused("a difference needs the submitted and the awarded text")
    if not on_team(owner, bid):
        raise AwardRefused("the owner of a difference must be on the bid team")
    last = AwardDifference.objects.filter(bid=bid).aggregate(n=Max("diff_no"))["n"] or 0
    row = AwardDifference(
        bid=bid,
        diff_no=last + 1,
        area=area,
        bid_line=bid_line.strip(),
        submitted=submitted.strip(),
        awarded=awarded.strip(),
        price_differs=price_differs or area == AwardArea.PRICE,
        owner=owner,
        source=source,
        citations=list(citations or []),
        created_by=by,
    )
    _save(row, by)
    return row


def approve_difference(bid: Bid, diff_no: int, *, by: User, designation: str) -> AwardDifference:
    """Bid Manager approval, or Pricing Approver approval when the price differs."""
    _open(bid, by)
    row = AwardDifference.objects.filter(bid=bid, diff_no=diff_no).first()
    if row is None:
        raise AwardRefused(f"no difference {diff_no} on this bid")
    if designation not in (MANAGER, PRICING):
        raise AwardRefused("a difference is approved by the Bid Manager or Pricing Approver")
    if not _may_act(bid, str(by.pk), designation):
        raise AwardRefused(f"this approval needs the {designation} designation on this bid")
    now = timezone.now()
    if designation == PRICING:
        if not row.price_differs:
            raise AwardRefused("Pricing Approver approval is needed only when the price differs")
        row.pricing_approved_by, row.pricing_approved_at = by, now
    else:
        row.manager_approved_by, row.manager_approved_at = by, now
    _save(row, by)
    return row


def add_obligation(
    bid: Bid,
    *,
    by: User,
    kind: str,
    due: TrackedDate,
    form: str = "",
    evidence_file_id: str | None = None,
) -> AwardObligation:
    """A post-award bond or insurance item; the due date is Not verified until cited."""
    _open(bid, by)
    if kind not in AwardObligationKind.values:
        raise AwardRefused(f"kind must be one of: {', '.join(AwardObligationKind.values)}")
    evidence = None
    if evidence_file_id:
        evidence = file_of(bid, evidence_file_id)
        if evidence is None:
            raise AwardRefused("the evidence must be a current file of this bid")
    row = AwardObligation(bid=bid, kind=kind, form=form.strip(), evidence=evidence, created_by=by)
    setattr(row, "due", _cited_date(due))  # noqa: B010
    _save(row, by)
    return row


def _unapproved(bid: Bid) -> tuple[int, ...]:
    rows = AwardDifference.objects.filter(bid=bid).order_by("diff_no")
    return tuple(
        r.diff_no
        for r in rows
        if r.manager_approved_at is None or (r.price_differs and r.pricing_approved_at is None)
    )


def state(bid: Bid) -> SetupState:
    """G-14: accepted, or the reasons the setup is open and the unapproved differences."""
    setup = setup_of(bid)
    if setup is None:
        return SetupState(False, ("No award setup: the bid has not been awarded",), ())
    if setup.accepted_at is not None:
        return SetupState(True, (), ())
    reasons = []
    if not setup.award_doc_id:
        reasons.append("Award document not linked (T2)")
    open_diffs = _unapproved(bid)
    if open_diffs:
        listed = ", ".join(str(n) for n in open_diffs)
        reasons.append(f"Differences not approved: {listed}")
    if setup.terms_accepted_at is None:
        reasons.append("Contract terms not accepted by the Contracts Lead")
    reasons.append("Award setup not accepted by the Bid Manager")
    return SetupState(False, tuple(reasons), open_diffs)


def accept_terms(bid: Bid, *, by: User) -> AwardSetup:
    """The Contracts Lead accepts the contract terms of the setup."""
    setup = _open(bid, by)
    if not _may_act(bid, str(by.pk), CONTRACTS):
        raise AwardRefused("contract terms are accepted by the Contracts Lead")
    if not setup.award_doc_id:
        raise AwardRefused("link the award document (T2) before accepting its terms")
    setup.terms_accepted_by, setup.terms_accepted_at = by, timezone.now()
    _save(setup, by)
    return setup


def accept(bid: Bid, *, by: User) -> AwardSetup:
    """The Bid Manager accepts the setup (opens G-14). Refused while anything is open."""
    setup = _open(bid, by)
    if not _may_act(bid, str(by.pk), MANAGER):
        raise AwardRefused("the award setup is accepted by the Bid Manager")
    blocking = [r for r in state(bid).reasons if "by the Bid Manager" not in r]
    if blocking:
        raise AwardRefused("; ".join(blocking))
    setup.accepted_by, setup.accepted_at = by, timezone.now()
    _save(setup, by)
    return setup
