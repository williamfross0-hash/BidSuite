"""Status machines with the evidence each transition requires (design 5.3; block B08).

Pure rules: the module that owns a record (estimating, takeoff, purchasing) gathers the
record's evidence into TransitionEvidence and calls require_transition() before it
changes the status. AT-X2: SUBMITTED, RELEASED or AWARDED is impossible without an
uploaded evidence file; WITHDRAWN is impossible without an Authorized Official approval
record.

Decided at the B08 plan (2026-11-27), where 5.3 shows no arrow:
- WITHDRAWN can be reached from every state that is not final.
- READY goes back to HOLD (bid, PO, submittal); SUBMITTED never goes back.
- A takeoff workbook does not go back from READY FOR QUOTING.
- WITHDRAWN needs an Authorized Official approval record on all three machines that
  have it (AT-X2); the withdrawal evidence file is required for bids only (5.3).
TODO(design): 5.3 states no condition for PO/subcontract CLOSED, submittal CLOSED or
submittal READY FOR AUTHORIZED RELEASE; none is enforced.
TODO(design): 5.3 submittal "(+ normalized filter status)" and "approval only from a
reviewer action record" are not states in the list; not built.
TODO(design): 5.3 "Any open material item forces HOLD" is stated for the bid only; it
is not applied to the other machines.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from app.rules.approvals import AUTHORIZED_OFFICIAL, ApprovalRecord, AuthorityLookup, has_authority

__all__ = [
    "BidStatus",
    "EvidenceFile",
    "EvidenceKind",
    "Machine",
    "PoStatus",
    "SubmittalStatus",
    "TakeoffStatus",
    "TransitionEvidence",
    "TransitionRefused",
    "TransitionResult",
    "check_transition",
    "require_transition",
]


class BidStatus(StrEnum):
    HOLD = "HOLD"
    READY = "READY FOR AUTHORIZED SUBMISSION"
    SUBMITTED = "SUBMITTED"
    AWARDED = "AWARDED"
    NOT_AWARDED = "NOT AWARDED"
    WITHDRAWN = "WITHDRAWN"


class TakeoffStatus(StrEnum):
    DRAFT = "DRAFT, NOT READY FOR QUOTING"
    READY = "READY FOR QUOTING"


class PoStatus(StrEnum):
    HOLD = "HOLD"
    READY = "READY FOR AUTHORIZED RELEASE"
    RELEASED = "RELEASED"
    CLOSED = "CLOSED"
    WITHDRAWN = "WITHDRAWN"


class SubmittalStatus(StrEnum):
    HOLD = "HOLD"
    READY = "READY FOR AUTHORIZED RELEASE"
    SUBMITTED = "SUBMITTED"
    CLOSED = "CLOSED"
    WITHDRAWN = "WITHDRAWN"


type Status = BidStatus | TakeoffStatus | PoStatus | SubmittalStatus


class Machine(StrEnum):
    BID = "Bid"
    TAKEOFF = "Takeoff workbook"
    PO = "PO / subcontract"
    SUBMITTAL = "Submittal"


class EvidenceKind(StrEnum):
    RECEIPT = "receipt evidence"  # bid and submittal SUBMITTED
    NOTICE_OR_TABULATION = "notice or tabulation"  # bid AWARDED / NOT AWARDED
    WITHDRAWAL = "withdrawal evidence"  # bid WITHDRAWN
    ISSUANCE = "issuance evidence"  # PO / subcontract RELEASED


@dataclass(frozen=True)
class EvidenceFile:
    kind: EvidenceKind
    file_ref: str  # reference to the uploaded file (app.core checks the upload)

    def __post_init__(self) -> None:
        if not self.file_ref.strip():
            raise ValueError("an evidence file needs its file reference")


@dataclass(frozen=True)
class TransitionEvidence:
    """What the owning module knows about the record when it asks for a transition."""

    files: tuple[EvidenceFile, ...] = ()
    approvals: tuple[ApprovalRecord, ...] = ()
    required_approval_actions: frozenset[str] = field(default_factory=frozenset)
    withdrawal_approval: ApprovalRecord | None = None
    release_checklist_passed: bool = False  # bid release checklist; PO 9.8 checklist (G-15)
    open_material_items: int = 0
    in_scope_items_have_quantity_or_rfi: bool = False  # takeoff
    qa_checks_pass_or_explained: bool = False  # takeoff
    assumptions_complete: bool = False  # takeoff

    def has_file(self, kind: EvidenceKind) -> bool:
        return any(f.kind is kind for f in self.files)


@dataclass(frozen=True)
class TransitionResult:
    allowed: bool
    reasons: tuple[str, ...]  # why it was refused; empty when allowed


class TransitionRefused(Exception):
    def __init__(self, result: TransitionResult) -> None:
        super().__init__("; ".join(result.reasons))
        self.result = result


_STATES: dict[Machine, type[StrEnum]] = {
    Machine.BID: BidStatus,
    Machine.TAKEOFF: TakeoffStatus,
    Machine.PO: PoStatus,
    Machine.SUBMITTAL: SubmittalStatus,
}

_B, _T, _P, _S = BidStatus, TakeoffStatus, PoStatus, SubmittalStatus
_ALLOWED: dict[Machine, frozenset[tuple[StrEnum, StrEnum]]] = {
    Machine.BID: frozenset(
        {
            (_B.HOLD, _B.READY),
            (_B.READY, _B.HOLD),
            (_B.READY, _B.SUBMITTED),
            (_B.SUBMITTED, _B.AWARDED),
            (_B.SUBMITTED, _B.NOT_AWARDED),
            (_B.HOLD, _B.WITHDRAWN),
            (_B.READY, _B.WITHDRAWN),
            (_B.SUBMITTED, _B.WITHDRAWN),
        }
    ),
    Machine.TAKEOFF: frozenset({(_T.DRAFT, _T.READY)}),
    Machine.PO: frozenset(
        {
            (_P.HOLD, _P.READY),
            (_P.READY, _P.HOLD),
            (_P.READY, _P.RELEASED),
            (_P.RELEASED, _P.CLOSED),
            (_P.HOLD, _P.WITHDRAWN),
            (_P.READY, _P.WITHDRAWN),
            (_P.RELEASED, _P.WITHDRAWN),
        }
    ),
    Machine.SUBMITTAL: frozenset(
        {
            (_S.HOLD, _S.READY),
            (_S.READY, _S.HOLD),
            (_S.READY, _S.SUBMITTED),
            (_S.SUBMITTED, _S.CLOSED),
            (_S.HOLD, _S.WITHDRAWN),
            (_S.READY, _S.WITHDRAWN),
            (_S.SUBMITTED, _S.WITHDRAWN),
        }
    ),
}

# target state -> evidence file it needs (5.3), per machine
_FILE_NEEDED: dict[Machine, dict[StrEnum, EvidenceKind]] = {
    Machine.BID: {
        _B.SUBMITTED: EvidenceKind.RECEIPT,
        _B.AWARDED: EvidenceKind.NOTICE_OR_TABULATION,
        _B.NOT_AWARDED: EvidenceKind.NOTICE_OR_TABULATION,
        _B.WITHDRAWN: EvidenceKind.WITHDRAWAL,
    },
    Machine.TAKEOFF: {},
    Machine.PO: {_P.RELEASED: EvidenceKind.ISSUANCE},
    Machine.SUBMITTAL: {_S.SUBMITTED: EvidenceKind.RECEIPT},
}


def _approved(evidence: TransitionEvidence, authority: AuthorityLookup) -> list[str]:
    """Reasons for each required approval action with no valid record."""
    missing = []
    for action in sorted(evidence.required_approval_actions):
        if not any(r.action == action and has_authority(r, authority) for r in evidence.approvals):
            missing.append(f"required approval record missing: {action}")
    return missing


def check_transition(
    machine: Machine,
    current: Status,
    target: Status,
    evidence: TransitionEvidence,
    authority: AuthorityLookup,
) -> TransitionResult:
    """Say whether a record of this machine may move from current to target, and why not."""
    states = _STATES[machine]
    if not isinstance(current, states) or not isinstance(target, states):
        raise TypeError(f"{machine} uses {states.__name__} states")
    if (current, target) not in _ALLOWED[machine]:
        return TransitionResult(False, (f"{current} → {target} is not a {machine} transition",))

    reasons: list[str] = []
    kind = _FILE_NEEDED[machine].get(target)
    if kind is not None and not evidence.has_file(kind):
        reasons.append(f"{target} needs an uploaded {kind} file")

    if target.name == "WITHDRAWN":
        record = evidence.withdrawal_approval
        if record is None or not has_authority(record, authority, AUTHORIZED_OFFICIAL):
            reasons.append(f"WITHDRAWN needs an approval record by the {AUTHORIZED_OFFICIAL}")

    if machine is Machine.BID:
        if target in (_B.READY, _B.SUBMITTED) and evidence.open_material_items:
            reasons.append("an open material item forces HOLD")
        if target is _B.READY:
            if not evidence.release_checklist_passed:
                reasons.append("the release checklist has not passed")
            reasons.extend(_approved(evidence, authority))
    elif machine is Machine.PO and target is _P.READY:
        if not evidence.release_checklist_passed:
            reasons.append("the release checklist (9.8) has not passed (gate G-15)")
    elif machine is Machine.TAKEOFF:
        if not evidence.in_scope_items_have_quantity_or_rfi:
            reasons.append("an in-scope item has neither a quantity nor an open RFI")
        if not evidence.qa_checks_pass_or_explained:
            reasons.append("a QA check neither passes nor is explained")
        if not evidence.assumptions_complete:
            reasons.append("Assumptions are not complete")

    return TransitionResult(not reasons, tuple(reasons))


def require_transition(
    machine: Machine,
    current: Status,
    target: Status,
    evidence: TransitionEvidence,
    authority: AuthorityLookup,
) -> None:
    """Raise TransitionRefused unless check_transition() allows the move."""
    result = check_transition(machine, current, target, evidence, authority)
    if not result.allowed:
        raise TransitionRefused(result)
