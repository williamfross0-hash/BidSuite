"""The data-handling gate (design 5.5).

Pure rule logic: the AI gateway (design 10) calls require_ai_allowed() before every AI
call for a bid, and upload code calls require_upload_allowed(). The owning modules
supply the install policy, the bid's current data state, its connector and the stored
data-approval record; app.core supplies the role table (AuthorityLookup, B08).

Precedence (5.5): the most restrictive answer wins. An AI call runs only when
(1) the install-time policy allows AI for every category on the inputs,
(2) the bid has a current data-approval record covering those categories, and
(3) for CUI or export-controlled information, the bid's connector carries the
CUI/ITAR mark. A per-bid record never widens the install-time policy.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Protocol

from app.rules.approvals import AuthorityLookup
from app.rules.categories import (
    RESTRICTED,
    ComplianceStatement,
    InformationCategory,
    approval_fingerprint,
    required_statements,
    search_restricted,
)

# Designation that approves the data-approval record (5.5). Holding it is decided by the
# role table, never by typed text.
COMPLIANCE_OFFICER = "Compliance Officer"


class BlockReason(StrEnum):
    """Why the gate refused. A refusal lists every reason that applies."""

    NO_CONNECTOR = "The bid has no AI connector"
    NO_DATA_APPROVAL = "The bid has no data-approval record"
    APPROVER_NOT_AUTHORIZED = "The approver does not hold the Compliance Officer designation"
    APPROVAL_STALE = "The category, connector or ticks changed since the data approval"
    STATEMENTS_MISSING = "Required compliance statements are not ticked"
    INPUT_NOT_COVERED = "The data approval does not cover every category on the inputs"
    INSTALL_POLICY = "The install-time policy does not allow AI for a category on the inputs"
    CONNECTOR_UNMARKED = (
        "CUI or export-controlled information needs a connector with the CUI/ITAR mark"
    )


class ConnectorView(Protocol):
    """What the gate needs from the bid's AI connector (10.0; implemented by app.ai)."""

    @property
    def connector_id(self) -> str: ...
    @property
    def cui_itar_mark(self) -> bool: ...


@dataclass(frozen=True)
class InstallAiPolicy:
    """Install-time AI policy: the categories for which AI is allowed at all.

    TODO(design): 5.5 "the install-time policy allows AI for every information category";
    its shape in company settings (4D.3) was not in B09's reading list. This is a plain
    allow list supplied by the caller.
    """

    ai_allowed: frozenset[InformationCategory]


@dataclass(frozen=True)
class BidDataState:
    """The bid's current categories, ticked statements and AI connector."""

    categories: frozenset[InformationCategory]
    ticks: frozenset[ComplianceStatement]
    connector: ConnectorView | None

    @property
    def fingerprint(self) -> str:
        connector_id = None if self.connector is None else self.connector.connector_id
        return approval_fingerprint(self.categories, connector_id, self.ticks)


@dataclass(frozen=True)
class DataApprovalRecord:
    """The bid's data-approval record (5.5): approver, date, and what was approved.

    ticked_by is the bid-team member who ticked C1 to C7. fingerprint is taken over the
    categories, connector and ticks at approval; use approve() to build it.
    """

    categories: frozenset[InformationCategory]
    connector_id: str | None
    ticks: frozenset[ComplianceStatement]
    ticked_by: str
    approver: str
    designation: str
    on: date
    fingerprint: str

    def __post_init__(self) -> None:
        for name in ("ticked_by", "approver", "designation"):
            text = getattr(self, name)
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"a data-approval record needs {name}")
        if not isinstance(self.on, date):
            raise TypeError("on must be a date")
        expected = approval_fingerprint(self.categories, self.connector_id, self.ticks)
        if self.fingerprint != expected:
            raise ValueError(
                "fingerprint does not match the approved categories, connector and ticks"
            )

    @classmethod
    def approve(
        cls,
        state: BidDataState,
        *,
        ticked_by: str,
        approver: str,
        on: date,
        designation: str = COMPLIANCE_OFFICER,
    ) -> DataApprovalRecord:
        """Record an approval of the bid's state as it is now."""
        connector_id = None if state.connector is None else state.connector.connector_id
        return cls(
            categories=frozenset(state.categories),
            connector_id=connector_id,
            ticks=frozenset(state.ticks),
            ticked_by=ticked_by,
            approver=approver,
            designation=designation,
            on=on,
            fingerprint=state.fingerprint,
        )


@dataclass(frozen=True)
class GateDecision:
    reasons: tuple[BlockReason, ...]

    @property
    def allowed(self) -> bool:
        return not self.reasons


class AiCallBlocked(PermissionError):
    """The data-handling gate refused an AI call or an upload."""

    def __init__(self, decision: GateDecision) -> None:
        self.decision = decision
        super().__init__("; ".join(r.value for r in decision.reasons))


class SearchRestrictedError(PermissionError):
    """A web-search tool was requested for CUI or export-controlled information (5.5)."""


class ConfidentialQuoteError(PermissionError):
    """A supplier quote would go into an AI request about another supplier (5.5)."""


class ClassifiedImportRefused(PermissionError):
    """A document was not attested as unclassified at import (5.5)."""


def _approval_problems(
    state: BidDataState, record: DataApprovalRecord | None, authority: AuthorityLookup
) -> list[BlockReason]:
    if record is None:
        return [BlockReason.NO_DATA_APPROVAL]
    reasons: list[BlockReason] = []
    if record.designation != COMPLIANCE_OFFICER or not authority.holds(
        record.approver, COMPLIANCE_OFFICER
    ):
        reasons.append(BlockReason.APPROVER_NOT_AUTHORIZED)
    if record.fingerprint != state.fingerprint:
        reasons.append(BlockReason.APPROVAL_STALE)
    if not required_statements(state.categories) <= record.ticks:
        reasons.append(BlockReason.STATEMENTS_MISSING)
    return reasons


def check_ai_call(
    *,
    policy: InstallAiPolicy,
    state: BidDataState,
    record: DataApprovalRecord | None,
    input_categories: Iterable[InformationCategory],
    authority: AuthorityLookup,
) -> GateDecision:
    """Decide whether an AI call for this bid may run (5.5, AT-AI2)."""
    inputs = frozenset(input_categories)
    reasons: list[BlockReason] = []
    if state.connector is None:
        reasons.append(BlockReason.NO_CONNECTOR)
    reasons += _approval_problems(state, record, authority)
    if record is not None and not inputs <= record.categories:
        reasons.append(BlockReason.INPUT_NOT_COVERED)
    if not inputs <= policy.ai_allowed:
        reasons.append(BlockReason.INSTALL_POLICY)
    # AT-AI2 "a CUI bid cannot use an unmarked connector": checked on the bid's categories
    # and the inputs together, so the most restrictive answer wins.
    if (
        state.connector is not None
        and (state.categories | inputs) & RESTRICTED
        and not state.connector.cui_itar_mark
    ):
        reasons.append(BlockReason.CONNECTOR_UNMARKED)
    return GateDecision(tuple(reasons))


def require_ai_allowed(
    *,
    policy: InstallAiPolicy,
    state: BidDataState,
    record: DataApprovalRecord | None,
    input_categories: Iterable[InformationCategory],
    authority: AuthorityLookup,
) -> None:
    """Raise AiCallBlocked unless check_ai_call() allows the call."""
    decision = check_ai_call(
        policy=policy,
        state=state,
        record=record,
        input_categories=input_categories,
        authority=authority,
    )
    if not decision.allowed:
        raise AiCallBlocked(decision)


def check_upload(
    state: BidDataState, record: DataApprovalRecord | None, authority: AuthorityLookup
) -> GateDecision:
    """A stale or missing data approval blocks upload as well as AI (5.5)."""
    return GateDecision(tuple(_approval_problems(state, record, authority)))


def require_upload_allowed(
    state: BidDataState, record: DataApprovalRecord | None, authority: AuthorityLookup
) -> None:
    decision = check_upload(state, record, authority)
    if not decision.allowed:
        raise AiCallBlocked(decision)


def require_web_search_allowed(categories: Iterable[InformationCategory]) -> None:
    """The gateway refuses web-search tools for CUI or export-controlled information (5.5)."""
    if search_restricted(categories):
        raise SearchRestrictedError("web search refused: search restricted")


def require_supplier_scope(request_supplier: str | None, quote_suppliers: Iterable[str]) -> None:
    """A supplier quote is never included in an AI request about another supplier (5.5).

    TODO(design): 5.5 "never included in AI requests about another supplier": requests
    not about one supplier (request_supplier None) are refused any quote, the most
    restrictive reading.
    """
    for supplier in quote_suppliers:
        if request_supplier is None or supplier != request_supplier:
            raise ConfidentialQuoteError("a supplier quote cannot go into this request")


def require_not_classified(attested_unclassified: bool) -> None:
    """Documents marked classified cannot be imported; the user attests at import (5.5)."""
    if attested_unclassified is not True:
        raise ClassifiedImportRefused("import needs the attestation that nothing is classified")
