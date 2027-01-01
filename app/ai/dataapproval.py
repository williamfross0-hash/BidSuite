"""The bid's data-approval record and the production data gate (design 5.5, 10.0; block
B86, resolving B27a Q3 "where the data-approval record is stored").

- The bid's AI connector: BidAiChoice (newest row; none = the install's default connector).
- The ticks C1 to C7: BidDataTicks (newest row), ticked by a bid-team member.
- The data-approval record: BidDataApproval, approved by a person holding the Compliance
  Officer designation, tied to the fingerprint of categories, connector and ticks.
- DbDataGate satisfies app.ai.contracts.DataGateSource for the gateway; uploads read the
  same state through app.estimating.bidfiles.

TODO(design): 5.5 "install-time policy": derived from the security profile (1A): Enclave
allows AI for every category (CUI and export-controlled still need a marked connector);
Standard allows it for Proprietary quotes and FCI only.
TODO(design): 5.5 "the wording of C1 to C7 is the company's to set in company settings":
the default wording below is taken from 5.5 until a company setting holds it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from app.ai.models import AiConnector, BidAiChoice, BidDataApproval, BidDataTicks
from app.config.signin import SecurityProfile
from app.core.access import DbRoleTable, person_id
from app.core.audit import audit_context
from app.core.signin import policy as signin_policy
from app.rules.categories import (
    ComplianceStatement,
    InformationCategory,
    required_statements,
)
from app.rules.datagate import (
    COMPLIANCE_OFFICER,
    BidDataState,
    DataApprovalRecord,
    GateDecision,
    InstallAiPolicy,
    check_ai_call,
    check_upload,
)

if TYPE_CHECKING:
    from app.ai.contracts import Connector
    from app.core.models import User
    from app.estimating.models import Bid

DEFAULT_WORDING: dict[ComplianceStatement, str] = {
    ComplianceStatement.C1: "The information category was confirmed against the files' markings.",
    ComplianceStatement.C2: "Nothing in the files is classified.",
    ComplianceStatement.C3: "The distribution and NDA terms allow storage and processing here.",
    ComplianceStatement.C4: "Storage in BidSuite is allowed for this category.",
    ComplianceStatement.C5: "The bid's AI connector is approved for this category "
    "(or the bid uses no AI).",
    ComplianceStatement.C6: "CUI safeguards apply to this bid (CUI and export-controlled bids).",
    ComplianceStatement.C7: "Export-control access is limited to authorized U.S. persons "
    "(export-controlled bids).",
}


class DataApprovalRefused(Exception):
    """The choice, ticks or approval was refused; the message says why in plain words."""


def wording() -> dict[ComplianceStatement, str]:
    """C1 to C7 as the company words them, else the 5.5 wording."""
    return dict(DEFAULT_WORDING)


def install_policy() -> InstallAiPolicy:
    if signin_policy().profile is SecurityProfile.ENCLAVE:
        return InstallAiPolicy(ai_allowed=frozenset(InformationCategory))
    return InstallAiPolicy(
        ai_allowed=frozenset({InformationCategory.PROPRIETARY_QUOTES, InformationCategory.FCI})
    )


def chosen_row(bid: Bid) -> BidAiChoice | None:
    return BidAiChoice.objects.filter(bid=bid).first()


def connector_row(bid: Bid) -> AiConnector | None:
    """The bid's connector: the chosen one, else the install's enabled default."""
    choice = chosen_row(bid)
    if choice is not None and choice.connector is not None:
        return choice.connector
    return AiConnector.objects.filter(is_default=True, enabled=True).first()


def connector(bid: Bid) -> Connector | None:
    row = connector_row(bid)
    return None if row is None else row.as_connector()


def categories(bid: Bid) -> frozenset[InformationCategory]:
    values = bid.categories.values_list("category", flat=True)
    return frozenset(InformationCategory(v) for v in values)


def ticks(bid: Bid) -> frozenset[ComplianceStatement]:
    row = BidDataTicks.objects.filter(bid=bid).first()
    if row is None:
        return frozenset()
    return frozenset(ComplianceStatement(t) for t in row.ticks)


def state(bid: Bid) -> BidDataState:
    return BidDataState(categories=categories(bid), ticks=ticks(bid), connector=connector(bid))


def record(bid: Bid) -> DataApprovalRecord | None:
    row = BidDataApproval.objects.filter(bid=bid).first()
    if row is None:
        return None
    return DataApprovalRecord(
        categories=frozenset(InformationCategory(c) for c in row.categories),
        connector_id=row.connector_id or None,
        ticks=frozenset(ComplianceStatement(t) for t in row.ticks),
        ticked_by=str(row.ticked_by_id),
        approver=str(row.approver_id),
        designation=row.designation,
        on=row.on,
        fingerprint=row.fingerprint,
    )


def decision(bid: Bid) -> GateDecision:
    """Whether uploads (and, with the install policy, AI) may go ahead now (5.5)."""
    return check_upload(state(bid), record(bid), DbRoleTable())


class DbDataGate:
    """Satisfies app.ai.contracts.DataGateSource."""

    def policy(self) -> InstallAiPolicy:
        return install_policy()

    def state(self, bid: Bid) -> BidDataState | None:
        return state(bid)

    def record(self, bid: Bid) -> DataApprovalRecord | None:
        return record(bid)


def _team(by: User, bid: Bid) -> None:
    from app.estimating.bidfiles import EstimatingBidFiles

    if not EstimatingBidFiles().can_open(by, str(bid.bid_id)):
        raise DataApprovalRefused("Only the bid team can change this bid's data handling.")


def add_categories(by: User, bid: Bid, values: list[str]) -> list[str]:
    """BS-095: a file that arrives later can hold a kind of information the bid was not started
    with. A bid-team member adds it; the 5.5 fingerprint then makes the approval stale, so
    uploads and AI close until the Compliance Officer approves again. Returns those added.
    TODO(design): 5.5 says the category may change but names no page; nothing is taken off here."""
    from app.estimating.models import BidCategory

    _team(by, bid)
    try:
        wanted = {InformationCategory(v) for v in values}
    except ValueError:
        raise DataApprovalRefused("Unknown information category.") from None
    new = sorted(c.value for c in wanted - categories(bid))
    if not new:
        raise DataApprovalRefused("Tick a category this bid does not have yet.")
    with transaction.atomic(), audit_context(person=person_id(by), source="Data approval"):
        for value in new:
            BidCategory.objects.create(bid=bid, category=value, created_by=by)
    return new


def choose_connector(by: User, bid: Bid, row: AiConnector | None) -> BidAiChoice:
    """A bid-team member picks the bid's connector (None = the install default)."""
    _team(by, bid)
    if row is not None and (not row.enabled or row.removed_at is not None):
        raise DataApprovalRefused(f"The connector {row.name} is not enabled.")
    with audit_context(person=person_id(by), source="Data approval"):
        return BidAiChoice.objects.create(bid=bid, connector=row, chosen_by=by)


def save_ticks(by: User, bid: Bid, marks: set[str]) -> BidDataTicks:
    """A bid-team member ticks the compliance statements (5.5)."""
    _team(by, bid)
    try:
        chosen = sorted({ComplianceStatement(m) for m in marks})
    except ValueError:
        raise DataApprovalRefused("Unknown compliance statement.") from None
    with audit_context(person=person_id(by), source="Data approval"):
        return BidDataTicks.objects.create(bid=bid, ticks=[t.value for t in chosen], ticked_by=by)


def missing_statements(bid: Bid) -> tuple[ComplianceStatement, ...]:
    needed = required_statements(categories(bid))
    return tuple(sorted(needed - ticks(bid)))


def approve(by: User, bid: Bid) -> BidDataApproval:
    """The Compliance Officer approves the bid's categories, connector and ticks as they are."""
    if not DbRoleTable().holds(person_id(by), COMPLIANCE_OFFICER):
        raise DataApprovalRefused("Only a person with the Compliance Officer designation approves.")
    ticks_row = BidDataTicks.objects.filter(bid=bid).first()
    if ticks_row is None:
        raise DataApprovalRefused("A bid-team member ticks the compliance statements first.")
    missing = missing_statements(bid)
    if missing:
        names = ", ".join(m.value for m in missing)
        raise DataApprovalRefused(f"These statements are not ticked yet: {names}.")
    now = state(bid)
    built = DataApprovalRecord.approve(
        now,
        ticked_by=str(ticks_row.ticked_by_id),
        approver=person_id(by),
        on=timezone.localdate(),
    )
    with transaction.atomic(), audit_context(person=person_id(by), source="Data approval"):
        return BidDataApproval.objects.create(
            bid=bid,
            categories=sorted(c.value for c in built.categories),
            connector_id=built.connector_id or "",
            ticks=sorted(t.value for t in built.ticks),
            ticked_by=ticks_row.ticked_by,
            approver=by,
            designation=built.designation,
            on=built.on,
            fingerprint=built.fingerprint,
        )


def ai_closed(bid: Bid) -> list[str]:
    """Why no AI task runs on this bid now, in words; empty when AI is open (5.5, 10.0)."""
    answer = check_ai_call(
        policy=install_policy(),
        state=state(bid),
        record=record(bid),
        input_categories=categories(bid),
        authority=DbRoleTable(),
    )
    return [] if answer.allowed else [r.value for r in answer.reasons]
