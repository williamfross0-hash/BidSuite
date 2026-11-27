"""B09: the data-handling gate (design 5.5). Done when: AI call blocked without data approval.

All people, connectors and dates are SAMPLE values.
"""

from dataclasses import dataclass, replace
from datetime import date

import pytest

from app.rules.categories import ComplianceStatement as C
from app.rules.categories import InformationCategory as Cat
from app.rules.categories import required_statements
from app.rules.datagate import (
    COMPLIANCE_OFFICER,
    AiCallBlocked,
    BidDataState,
    BlockReason,
    DataApprovalRecord,
    InstallAiPolicy,
    check_ai_call,
    check_upload,
    require_ai_allowed,
    require_upload_allowed,
)

SAMPLE_DAY = date(2026, 1, 15)
ALL = frozenset(Cat)
OPEN_POLICY = InstallAiPolicy(ALL)


@dataclass(frozen=True)
class SampleConnector:
    connector_id: str
    cui_itar_mark: bool


class SampleRoles:
    """SAMPLE role table: only sample-co-1 is a Compliance Officer."""

    def holds(self, person: str, designation: str) -> bool:
        return person == "sample-co-1" and designation == COMPLIANCE_OFFICER


ROLES = SampleRoles()
MARKED = SampleConnector("sample-connector-marked", True)
UNMARKED = SampleConnector("sample-connector-plain", False)


def state(cats: set[Cat], connector: SampleConnector | None = MARKED) -> BidDataState:
    return BidDataState(frozenset(cats), required_statements(cats), connector)


def approve(s: BidDataState, approver: str = "sample-co-1") -> DataApprovalRecord:
    return DataApprovalRecord.approve(
        s, ticked_by="sample-estimator-1", approver=approver, on=SAMPLE_DAY
    )


def decide(
    s: BidDataState,
    record: DataApprovalRecord | None,
    inputs: set[Cat] | None = None,
    policy: InstallAiPolicy = OPEN_POLICY,
) -> tuple[BlockReason, ...]:
    return check_ai_call(
        policy=policy,
        state=s,
        record=record,
        input_categories=frozenset(inputs or set()),
        authority=ROLES,
    ).reasons


def test_b09_ai_call_blocked_without_data_approval() -> None:
    s = state({Cat.PROPRIETARY_QUOTES})
    assert decide(s, None) == (BlockReason.NO_DATA_APPROVAL,)
    # Blocked even when no input carries a category: no record blocks every AI call.
    with pytest.raises(AiCallBlocked) as caught:
        require_ai_allowed(
            policy=InstallAiPolicy(ALL),
            state=s,
            record=None,
            input_categories=(),
            authority=ROLES,
        )
    assert caught.value.decision.reasons == (BlockReason.NO_DATA_APPROVAL,)


def test_b09_ai_call_allowed_with_current_approval() -> None:
    s = state({Cat.PROPRIETARY_QUOTES, Cat.CUI})
    assert decide(s, approve(s), {Cat.CUI}) == ()
    require_ai_allowed(
        policy=InstallAiPolicy(ALL),
        state=s,
        record=approve(s),
        input_categories={Cat.CUI},
        authority=ROLES,
    )


def test_at_ai2_cui_mark_and_approval_staleness() -> None:
    # A CUI bid cannot use an unmarked connector.
    cui_unmarked = state({Cat.CUI}, UNMARKED)
    assert BlockReason.CONNECTOR_UNMARKED in decide(cui_unmarked, approve(cui_unmarked))
    # Removing a mark blocks AI on such bids (same connector, mark now off).
    marked = state({Cat.EXPORT_CONTROLLED}, SampleConnector("sample-connector-x", True))
    record = approve(marked)
    assert decide(marked, record) == ()
    mark_removed = replace(marked, connector=SampleConnector("sample-connector-x", False))
    assert decide(mark_removed, record) == (BlockReason.CONNECTOR_UNMARKED,)
    # Changing the bid's connector makes the data approval stale (AI and upload).
    switched = replace(marked, connector=SampleConnector("sample-connector-y", True))
    assert decide(switched, record) == (BlockReason.APPROVAL_STALE,)
    assert check_upload(switched, record, ROLES).reasons == (BlockReason.APPROVAL_STALE,)
    # TODO(design): AT-AI2 "the Standard profile shows no mark" is a 10.0 screen rule.


def test_b09_category_or_tick_change_makes_approval_stale() -> None:
    s = state({Cat.FCI})
    record = approve(s)
    more = state({Cat.FCI, Cat.PROPRIETARY_QUOTES})
    assert BlockReason.APPROVAL_STALE in decide(more, record)
    extra_tick = replace(s, ticks=s.ticks | {C.C6})
    assert decide(extra_tick, record) == (BlockReason.APPROVAL_STALE,)
    with pytest.raises(AiCallBlocked):
        require_upload_allowed(extra_tick, record, ROLES)
    require_upload_allowed(s, record, ROLES)


def test_b09_install_no_overrides_per_bid_approval() -> None:
    s = state({Cat.CUI})
    no_cui = InstallAiPolicy(ALL - {Cat.CUI})
    assert decide(s, approve(s), {Cat.CUI}, no_cui) == (BlockReason.INSTALL_POLICY,)


def test_b09_record_must_cover_input_categories() -> None:
    s = state({Cat.FCI})
    assert BlockReason.INPUT_NOT_COVERED in decide(s, approve(s), {Cat.PROPRIETARY_QUOTES})


def test_b09_restricted_input_on_unrestricted_bid_needs_mark() -> None:
    s = state({Cat.FCI}, UNMARKED)
    reasons = decide(s, approve(s), {Cat.CUI})
    assert BlockReason.CONNECTOR_UNMARKED in reasons
    assert BlockReason.INPUT_NOT_COVERED in reasons


def test_b09_approver_needs_compliance_officer_in_role_table() -> None:
    s = state({Cat.FCI})
    assert decide(s, approve(s, approver="sample-estimator-2")) == (
        BlockReason.APPROVER_NOT_AUTHORIZED,
    )
    typed = DataApprovalRecord.approve(
        s,
        ticked_by="sample-estimator-1",
        approver="sample-co-1",
        on=SAMPLE_DAY,
        designation="Typed text",
    )
    assert decide(s, typed) == (BlockReason.APPROVER_NOT_AUTHORIZED,)


def test_b09_missing_statements_block() -> None:
    cats = {Cat.EXPORT_CONTROLLED}
    s = BidDataState(frozenset(cats), required_statements(cats) - {C.C7}, MARKED)
    assert decide(s, approve(s)) == (BlockReason.STATEMENTS_MISSING,)


def test_b09_no_connector_blocks_ai_not_upload() -> None:
    s = state({Cat.FCI}, None)
    record = approve(s)
    assert decide(s, record) == (BlockReason.NO_CONNECTOR,)
    assert check_upload(s, record, ROLES).allowed


def test_b09_record_refuses_bad_fields() -> None:
    s = state({Cat.FCI})
    good = approve(s)
    with pytest.raises(ValueError):
        replace(good, fingerprint="0" * 64)
    with pytest.raises(ValueError):
        replace(good, approver=" ")
    with pytest.raises(TypeError):
        replace(good, on="2026-01-15")  # type: ignore[arg-type]
