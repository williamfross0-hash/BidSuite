"""B08: status machines (design 5.3) and AT-X2 Status evidence. SAMPLE data only."""

from collections.abc import Callable
from dataclasses import replace
from datetime import date

import pytest

from app.rules.approvals import AUTHORIZED_OFFICIAL, ApprovalRecord
from app.rules.status import (
    BidStatus,
    EvidenceFile,
    EvidenceKind,
    Machine,
    PoStatus,
    SubmittalStatus,
    TakeoffStatus,
    TransitionEvidence,
    TransitionRefused,
    check_transition,
    require_transition,
)


class SampleRoleTable:
    """SAMPLE role table: person -> designations held."""

    def __init__(self, held: dict[str, set[str]]) -> None:
        self.held = held

    def holds(self, person: str, designation: str) -> bool:
        return designation in self.held.get(person, set())


ROLES = SampleRoleTable({"sample-ao": {AUTHORIZED_OFFICIAL}, "sample-est": {"SAMPLE Estimator"}})
D = date(2026, 1, 15)


def record(
    person: str = "sample-ao",
    designation: str = AUTHORIZED_OFFICIAL,
    action: str = "SAMPLE withdraw",
) -> ApprovalRecord:
    return ApprovalRecord(action, person, "SAMPLE Official", designation, D, "sample-file-1")


def file(kind: EvidenceKind) -> EvidenceFile:
    return EvidenceFile(kind, f"sample-{kind.name.lower()}.pdf")


NONE = TransitionEvidence()
ALL_FILES = TransitionEvidence(files=tuple(file(k) for k in EvidenceKind))


def ok(machine: Machine, cur: object, tgt: object, ev: TransitionEvidence) -> bool:
    return check_transition(machine, cur, tgt, ev, ROLES).allowed  # type: ignore[arg-type]


def test_at_x2_status_evidence() -> None:
    # SUBMITTED, RELEASED or AWARDED impossible without an uploaded evidence file.
    for machine, cur, tgt, kind in (
        (Machine.BID, BidStatus.READY, BidStatus.SUBMITTED, EvidenceKind.RECEIPT),
        (Machine.BID, BidStatus.SUBMITTED, BidStatus.AWARDED, EvidenceKind.NOTICE_OR_TABULATION),
        (
            Machine.BID,
            BidStatus.SUBMITTED,
            BidStatus.NOT_AWARDED,
            EvidenceKind.NOTICE_OR_TABULATION,
        ),
        (Machine.PO, PoStatus.READY, PoStatus.RELEASED, EvidenceKind.ISSUANCE),
        (Machine.SUBMITTAL, SubmittalStatus.READY, SubmittalStatus.SUBMITTED, EvidenceKind.RECEIPT),
    ):
        assert not ok(machine, cur, tgt, NONE)
        wrong = TransitionEvidence(files=tuple(file(k) for k in EvidenceKind if k is not kind))
        assert not ok(machine, cur, tgt, wrong)
        with pytest.raises(TransitionRefused):
            require_transition(machine, cur, tgt, NONE, ROLES)
        assert ok(machine, cur, tgt, TransitionEvidence(files=(file(kind),)))

    # WITHDRAWN impossible without an Authorized Official approval record.
    for machine, cur, tgt in (
        (Machine.BID, BidStatus.HOLD, BidStatus.WITHDRAWN),
        (Machine.PO, PoStatus.RELEASED, PoStatus.WITHDRAWN),
        (Machine.SUBMITTAL, SubmittalStatus.READY, SubmittalStatus.WITHDRAWN),
    ):
        assert not ok(machine, cur, tgt, ALL_FILES)
        # a record by someone the role table does not list as Authorized Official
        typed = replace(ALL_FILES, withdrawal_approval=record(person="sample-est"))
        assert not ok(machine, cur, tgt, typed)
        other = replace(
            ALL_FILES,
            withdrawal_approval=record(person="sample-est", designation="SAMPLE Estimator"),
        )
        assert not ok(machine, cur, tgt, other)
        assert ok(machine, cur, tgt, replace(ALL_FILES, withdrawal_approval=record()))


def test_bid_withdrawn_also_needs_withdrawal_file() -> None:
    ev = TransitionEvidence(withdrawal_approval=record())
    result = check_transition(Machine.BID, BidStatus.READY, BidStatus.WITHDRAWN, ev, ROLES)
    assert not result.allowed and "withdrawal evidence" in result.reasons[0]
    assert ok(Machine.PO, PoStatus.HOLD, PoStatus.WITHDRAWN, ev)


def test_bid_ready_needs_checklist_approvals_and_no_open_material_item() -> None:
    needed = frozenset({"SAMPLE price approval"})
    good = TransitionEvidence(
        release_checklist_passed=True,
        required_approval_actions=needed,
        approvals=(record("sample-est", "SAMPLE Estimator", "SAMPLE price approval"),),
    )
    assert ok(Machine.BID, BidStatus.HOLD, BidStatus.READY, good)
    assert not ok(
        Machine.BID, BidStatus.HOLD, BidStatus.READY, replace(good, release_checklist_passed=False)
    )
    assert not ok(Machine.BID, BidStatus.HOLD, BidStatus.READY, replace(good, approvals=()))
    # the designation on the record must be held per the role table
    bad = record("sample-ao", "SAMPLE Estimator", "SAMPLE price approval")
    assert not ok(Machine.BID, BidStatus.HOLD, BidStatus.READY, replace(good, approvals=(bad,)))
    assert not ok(
        Machine.BID, BidStatus.HOLD, BidStatus.READY, replace(good, open_material_items=1)
    )
    sub = TransitionEvidence(files=(file(EvidenceKind.RECEIPT),), open_material_items=2)
    assert not ok(Machine.BID, BidStatus.READY, BidStatus.SUBMITTED, sub)
    assert ok(Machine.BID, BidStatus.READY, BidStatus.HOLD, sub)


def test_po_ready_needs_release_checklist() -> None:
    assert not ok(Machine.PO, PoStatus.HOLD, PoStatus.READY, NONE)
    assert ok(
        Machine.PO, PoStatus.HOLD, PoStatus.READY, TransitionEvidence(release_checklist_passed=True)
    )


def test_takeoff_ready_conditions() -> None:
    full = TransitionEvidence(
        in_scope_items_have_quantity_or_rfi=True,
        qa_checks_pass_or_explained=True,
        assumptions_complete=True,
    )
    assert ok(Machine.TAKEOFF, TakeoffStatus.DRAFT, TakeoffStatus.READY, full)
    for missing in (
        replace(full, in_scope_items_have_quantity_or_rfi=False),
        replace(full, qa_checks_pass_or_explained=False),
        replace(full, assumptions_complete=False),
    ):
        assert not ok(Machine.TAKEOFF, TakeoffStatus.DRAFT, TakeoffStatus.READY, missing)
    assert not ok(Machine.TAKEOFF, TakeoffStatus.READY, TakeoffStatus.DRAFT, full)


EVERYTHING = TransitionEvidence(
    files=tuple(file(k) for k in EvidenceKind),
    withdrawal_approval=record(),
    release_checklist_passed=True,
    in_scope_items_have_quantity_or_rfi=True,
    qa_checks_pass_or_explained=True,
    assumptions_complete=True,
)

ALLOWED = {
    Machine.BID: {
        ("HOLD", "READY FOR AUTHORIZED SUBMISSION"),
        ("READY FOR AUTHORIZED SUBMISSION", "HOLD"),
        ("READY FOR AUTHORIZED SUBMISSION", "SUBMITTED"),
        ("SUBMITTED", "AWARDED"),
        ("SUBMITTED", "NOT AWARDED"),
        ("HOLD", "WITHDRAWN"),
        ("READY FOR AUTHORIZED SUBMISSION", "WITHDRAWN"),
        ("SUBMITTED", "WITHDRAWN"),
    },
    Machine.TAKEOFF: {("DRAFT, NOT READY FOR QUOTING", "READY FOR QUOTING")},
    Machine.PO: {
        ("HOLD", "READY FOR AUTHORIZED RELEASE"),
        ("READY FOR AUTHORIZED RELEASE", "HOLD"),
        ("READY FOR AUTHORIZED RELEASE", "RELEASED"),
        ("RELEASED", "CLOSED"),
        ("HOLD", "WITHDRAWN"),
        ("READY FOR AUTHORIZED RELEASE", "WITHDRAWN"),
        ("RELEASED", "WITHDRAWN"),
    },
    Machine.SUBMITTAL: {
        ("HOLD", "READY FOR AUTHORIZED RELEASE"),
        ("READY FOR AUTHORIZED RELEASE", "HOLD"),
        ("READY FOR AUTHORIZED RELEASE", "SUBMITTED"),
        ("SUBMITTED", "CLOSED"),
        ("HOLD", "WITHDRAWN"),
        ("READY FOR AUTHORIZED RELEASE", "WITHDRAWN"),
        ("SUBMITTED", "WITHDRAWN"),
    },
}
ENUMS = {
    Machine.BID: BidStatus,
    Machine.TAKEOFF: TakeoffStatus,
    Machine.PO: PoStatus,
    Machine.SUBMITTAL: SubmittalStatus,
}


@pytest.mark.parametrize("machine", list(Machine))
def test_only_listed_transitions(machine: Machine) -> None:
    states = list(ENUMS[machine])
    for cur in states:
        for tgt in states:
            expected = (cur.value, tgt.value) in ALLOWED[machine]
            assert ok(machine, cur, tgt, EVERYTHING) is expected, (cur, tgt)


def test_state_names_match_5_3() -> None:
    assert [s.value for s in BidStatus] == [
        "HOLD",
        "READY FOR AUTHORIZED SUBMISSION",
        "SUBMITTED",
        "AWARDED",
        "NOT AWARDED",
        "WITHDRAWN",
    ]
    assert [s.value for s in TakeoffStatus] == ["DRAFT, NOT READY FOR QUOTING", "READY FOR QUOTING"]
    assert [s.value for s in PoStatus] == [
        "HOLD",
        "READY FOR AUTHORIZED RELEASE",
        "RELEASED",
        "CLOSED",
        "WITHDRAWN",
    ]
    assert [s.value for s in SubmittalStatus] == [
        "HOLD",
        "READY FOR AUTHORIZED RELEASE",
        "SUBMITTED",
        "CLOSED",
        "WITHDRAWN",
    ]


def test_states_of_another_machine_are_refused() -> None:
    with pytest.raises(TypeError):
        check_transition(Machine.PO, BidStatus.HOLD, BidStatus.READY, NONE, ROLES)


def test_blank_evidence_and_records_are_refused() -> None:
    with pytest.raises(ValueError):
        EvidenceFile(EvidenceKind.RECEIPT, "  ")
    blanks: tuple[Callable[[], ApprovalRecord], ...] = (
        lambda: replace(record(), action=""),
        lambda: replace(record(), person=" "),
        lambda: replace(record(), official_name=""),
        lambda: replace(record(), designation=""),
        lambda: replace(record(), evidence_file=""),
    )
    for make in blanks:
        with pytest.raises(ValueError):
            make()
