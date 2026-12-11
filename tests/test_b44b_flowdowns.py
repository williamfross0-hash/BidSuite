"""B44b: Flowdowns, the 9.2b per-record_type reference check and change rules, the Changes
sheet (9.2, 9.2a §12, 9.2b, 9.6).

Done when: Flowdowns hold one row per clause per package with Applies Yes/No/Not verified,
rationale and reviewer, customer quality flowdowns included
(test_b44b_flowdowns_one_row_per_clause_per_package); every exception_link reference is
checked per record_type against a record of the same bid
(test_b44b_exception_link_checked_per_record_type); a new submittal revision and a WITHDRAWN
package flag the referring records without deleting or changing them
(test_b44b_new_submittal_revision_keeps_history, test_b44b_withdrawn_package_flags_items);
the Changes sheet lists the bid's Purchasing change_log rows
(test_b44b_changes_sheet_lists_purchasing_change_log). The B44a Done when is
tests/test_b44a_submittals.py. SAMPLE data only.
"""

from datetime import date
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team
from test_b19a_grids import _doc, _file
from test_b20a_estimate import team  # noqa: F401
from test_b26a_workbook import _req
from test_b43_vendors_quotes import _item, _started
from test_b44a_submittals import _approve

from app.core.models import ChangeLog
from app.estimating.models import Bid, RegulatoryCheck
from app.purchasing.changerules import submittal_history, withdraw_package
from app.purchasing.changes import STAMPS, changes
from app.purchasing.contracts import EvidenceType, FlowdownApplies, LinkedRecord, RecipientType
from app.purchasing.exceptions import link
from app.purchasing.flowdowns import (
    HISTORY,
    SOURCE,
    FlowdownRefused,
    add_flowdown,
    flowdowns,
    set_applies,
    set_check,
)
from app.purchasing.models import (
    ExceptionLink,
    Flowdown,
    ItemSubmittal,
    PoPackage,
    PurchasingItem,
)
from app.purchasing.quotes import place_quote
from app.purchasing.references import ReferenceRefused
from app.purchasing.submittals import add_submittal, release_blockers, revise_submittal
from app.purchasing.vendors import add_vendor, log_exception
from app.rules.approvals import AUTHORIZED_OFFICIAL, ApprovalRecord
from app.rules.status import PoStatus, TransitionRefused

pytestmark = pytest.mark.django_db
FAR = "SAMPLE 52.000-1"  # SAMPLE clause numbers, not real citations
QUALITY = "SAMPLE AS9100 PO clause Q-7"


def _package(bid: Bid, people: Team, package_id: str, kind: str = "PO") -> PoPackage:
    return PoPackage.objects.create(
        bid=bid, package_id=package_id, kind=kind, created_by=people.estimator
    )


def _in_package(bid: Bid, item_id: str, package_id: str) -> None:
    row = PurchasingItem.objects.get(pk=(bid.bid_id, item_id))
    row.package_id = package_id
    row.save()


def _withdrawal(people: Team) -> ApprovalRecord:
    return ApprovalRecord(
        action="Withdraw package",
        person=str(people.official.pk),
        official_name="SAMPLE Official",
        designation=AUTHORIZED_OFFICIAL,
        on=date.today(),
        evidence_file="SAMPLE-withdrawal.pdf",
    )


def _fields(row: Any) -> dict[str, object]:
    return {f.attname: getattr(row, f.attname) for f in row._meta.concrete_fields}


def test_b44b_flowdowns_one_row_per_clause_per_package(team: Team) -> None:  # noqa: F811
    bid, _, by = _started(team, "SAMPLE-B44B-FLD")
    b = bid.bid_id
    _package(bid, team, "PO-01")
    _package(bid, team, "SUB-01", "Subcontract")
    po_doc = _doc(bid, "D-PO", _file(bid, "SAMPLE customer PO.pdf", team.estimator), team.estimator)
    _req(bid, team, "R-Q7", source_doc_id=po_doc.doc_id)  # the customer quality requirement
    # One row per clause per package: the same clause on two packages is two rows.
    po_far = add_flowdown(
        b,
        "PO-01",
        FAR,
        by=by,
        clause_title="SAMPLE clause",
        recipient_type=RecipientType.SUPPLIER,
        trigger="SAMPLE threshold",
    )
    sub_far = add_flowdown(b, "SUB-01", FAR, by=by, recipient_type=RecipientType.SUBCONTRACTOR)
    with pytest.raises(FlowdownRefused, match="already on package PO-01"):
        add_flowdown(b, "PO-01", FAR, by=by)
    with pytest.raises(IntegrityError), transaction.atomic():
        Flowdown.objects.create(
            bid=bid,
            flowdown_id="FLD-0099",
            package_id="PO-01",
            clause_number=FAR,
            created_by=team.estimator,
        )
    # 9.6: a customer quality flowdown sits beside the FAR/DFARS clauses, citing T1 and the PO.
    quality = add_flowdown(
        b,
        "PO-01",
        QUALITY,
        by=by,
        source_req_id="R-Q7",
        source_doc_id="D-PO",
        recipient_type=RecipientType.LOWER_TIER,
    )
    assert [r.flowdown_id for r in (po_far, sub_far, quality)] == [
        "FLD-0001",
        "FLD-0002",
        "FLD-0003",
    ]
    for bad, match in (
        ({"package_id": "PO-99"}, "not a package"),
        ({"source_req_id": "R-NONE"}, "not a requirement"),
        ({"source_doc_id": "D-NONE"}, "not a document"),
    ):
        args: dict[str, Any] = {"package_id": "PO-01", **bad}
        with pytest.raises(FlowdownRefused, match=match):
            add_flowdown(b, args.pop("package_id"), "SAMPLE 52.000-9", by=by, **args)

    # Applies starts Not verified; Yes/No need a rationale, the reviewer is who decided.
    assert (quality.applies, quality.reviewer) == (FlowdownApplies.NOT_VERIFIED.value, "")
    with pytest.raises(FlowdownRefused, match="needs a rationale"):
        set_applies(b, "FLD-0003", FlowdownApplies.YES, by=by)
    lead = str(team.lead.pk)
    row = set_applies(
        b,
        "FLD-0003",
        FlowdownApplies.YES,
        by=lead,
        rationale="SAMPLE customer PO requires it of outside processors",
    )
    assert (row.applies, row.reviewer) == ("Yes", lead)
    set_applies(b, "FLD-0002", FlowdownApplies.NO, by=by, rationale="SAMPLE under threshold")
    row = set_applies(b, "FLD-0002", FlowdownApplies.NOT_VERIFIED, by=by)
    assert (row.applies, row.reviewer, row.rationale) == ("Not verified", "", "")
    with pytest.raises(IntegrityError), transaction.atomic():  # the CHECK holds outside the app
        Flowdown.objects.filter(pk=(b, "FLD-0001")).update(applies="Yes")

    # Version/date verified: Not verified until a regulatory_check of the bid is recorded.
    check = RegulatoryCheck.objects.create(
        bid=bid,
        subject_type="Clause",
        citation=FAR,
        checked_by="SAMPLE reviewer",
        applies="Yes",
        checked_date=date(2026, 12, 1),
        created_by=team.estimator,
    )
    set_check(b, "FLD-0001", check.check_id, by=by)
    rows = flowdowns(b)
    assert [(r.package_id, r.clause_number) for r in rows] == [
        ("PO-01", FAR),
        ("PO-01", QUALITY),
        ("SUB-01", FAR),
    ]
    assert rows[0].verified == f"{FAR} checked 2026-12-01 by SAMPLE reviewer"
    assert rows[1].verified == "Not verified" and rows[1].source == "D-PO / R-Q7"
    assert (rows[1].applies, rows[1].reviewer, rows[1].state) == ("Yes", lead, "")


def test_b44b_exception_link_checked_per_record_type(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B44B-LNK")
    other, other_item, _ = _started(team, "SAMPLE-B44B-LNK2")
    b, user = bid.bid_id, team.estimator
    vendor = add_vendor(b, "SAMPLE Listed Valve Co", use_flag="Use", by=by)
    quote = place_quote(
        b,
        item,
        1,
        supplier_name="",
        vendor_id=vendor.vendor_id,
        by=by,
        evidence_type=EvidenceType.FORMAL,
    )
    _package(bid, team, "PO-01")
    _package(other, team, "PO-77")
    fld = add_flowdown(b, "PO-01", FAR, by=by)
    add_submittal(b, "SUB-01", "SAMPLE data", items=(item,), by=by)
    revise_submittal(b, "SUB-01", "1", by=by)
    doc = _doc(bid, "D-01", _file(bid, "SAMPLE spec.pdf", user), user)
    exc = log_exception(bid, user, "SAMPLE issue touching every record type")
    good = {
        LinkedRecord.ITEM: item,
        LinkedRecord.QUOTE: quote.quote_id,
        LinkedRecord.SUBMITTAL: "SUB-01",
        LinkedRecord.FLOWDOWN: fld.flowdown_id,
        LinkedRecord.PACKAGE: "PO-01",
        LinkedRecord.VENDOR: vendor.vendor_id,
        LinkedRecord.DOCUMENT: doc.doc_id,
    }
    assert set(good) == set(LinkedRecord)
    for kind, record_id in good.items():
        link(exc, kind, record_id, user)
    assert ExceptionLink.objects.filter(bid=bid, issue_id=exc.issue_id).count() == 7

    # Each record_type is checked against its own table on the same bid, in code and by the
    # database trigger: a missing ID, another type's ID and another bid's record are refused.
    wrong = [
        (LinkedRecord.ITEM, "MP-9999"),
        (LinkedRecord.ITEM, other_item),
        (LinkedRecord.QUOTE, item),
        (LinkedRecord.PACKAGE, "PO-77"),
        (LinkedRecord.VENDOR, quote.quote_id),
        (LinkedRecord.FLOWDOWN, "FLD-0099"),
        (LinkedRecord.DOCUMENT, "D-99"),
        (LinkedRecord.SUBMITTAL, "SUB-NONE"),
    ]
    if other_item == item:  # the two SAMPLE bids number their items alike
        wrong.remove((LinkedRecord.ITEM, other_item))
    for kind, record_id in wrong:
        with pytest.raises(ReferenceRefused, match=f"not a {kind.value}"):
            link(exc, kind, record_id, user)
        with pytest.raises(IntegrityError), transaction.atomic():
            ExceptionLink.objects.create(
                bid=bid,
                issue_id=exc.issue_id,
                record_type=kind.value,
                record_id=record_id,
                created_by=user,
            )
    # Another bid's Exception cannot point at this bid's package either (same bid only).
    other_exc = log_exception(other, user, "SAMPLE issue on the other bid")
    with pytest.raises(IntegrityError), transaction.atomic():
        ExceptionLink.objects.create(
            bid=other,
            issue_id=other_exc.issue_id,
            record_type="Package",
            record_id="PO-01",
            created_by=user,
        )
    # The trigger also runs on update: a link cannot be moved to another bid's package.
    with pytest.raises(IntegrityError), transaction.atomic():
        ExceptionLink.objects.filter(pk=(b, exc.issue_id, "Package", "PO-01")).update(
            record_id="PO-77"
        )


def test_b44b_withdrawn_package_flags_items(team: Team) -> None:  # noqa: F811
    bid, valve, by = _started(team, "SAMPLE-B44B-WD")
    pump = _item(bid, by, "SAMPLE pump")
    b = bid.bid_id
    _package(bid, team, "PO-01")
    _in_package(bid, valve, "PO-01")
    _in_package(bid, pump, "PO-01")
    fld = add_flowdown(b, "PO-01", FAR, by=by)
    set_applies(b, fld.flowdown_id, FlowdownApplies.YES, by=by, rationale="SAMPLE applies")
    before = {i: _fields(PurchasingItem.objects.get(pk=(b, i))) for i in (valve, pump)}
    flow_before = _fields(Flowdown.objects.get(pk=(b, fld.flowdown_id)))

    with pytest.raises(TransitionRefused, match="Authorized Official"):
        withdraw_package(b, "PO-01", by=by, approval=None)
    done = withdraw_package(
        b, "PO-01", by=by, approval=_withdrawal(team), reason="SAMPLE scope moved"
    )
    assert PoPackage.objects.get(pk=(b, "PO-01")).status == PoStatus.WITHDRAWN.value
    # Items keep the package link and every field; the flowdown stays as history.
    for item_id in (valve, pump):
        assert _fields(PurchasingItem.objects.get(pk=(b, item_id))) == before[item_id]
    assert _fields(Flowdown.objects.get(pk=(b, fld.flowdown_id))) == flow_before
    assert [r.state for r in flowdowns(b)] == [HISTORY]
    # One Exception asks the owner to move them, linked to the package and each item.
    exc = done.exception
    assert exc is not None and done.items == tuple(sorted((valve, pump)))
    assert "Move" in exc.action_needed and exc.status == "Open"
    links = ExceptionLink.objects.filter(bid=bid, issue_id=exc.issue_id)
    assert sorted((r.record_type, r.record_id) for r in links) == sorted(
        [("Package", "PO-01"), ("Item", valve), ("Item", pump)]
    )
    with pytest.raises(TransitionRefused):  # WITHDRAWN is final
        withdraw_package(b, "PO-01", by=by, approval=_withdrawal(team))


def test_b44b_new_submittal_revision_keeps_history(team: Team) -> None:  # noqa: F811
    bid, valve, by = _started(team, "SAMPLE-B44B-REV")
    b = bid.bid_id
    add_submittal(b, "SUB-01", "SAMPLE valve data", items=(valve,), by=by)
    _approve(b, "SUB-01", by, evidence="SAMPLE-approval.pdf")
    assert release_blockers(b, valve) == []
    exc = log_exception(bid, team.estimator, "SAMPLE submittal question")
    link(exc, LinkedRecord.SUBMITTAL, "SUB-01", team.estimator)
    old = _fields(ItemSubmittal.objects.get(pk=(b, valve, "SUB-01", "0")))

    revise_submittal(b, "SUB-01", "1", by=by)
    # The old revision's item row is kept unchanged and flagged as history; the approval
    # on revision 0 no longer satisfies the release condition.
    assert _fields(ItemSubmittal.objects.get(pk=(b, valve, "SUB-01", "0"))) == old
    history = submittal_history(b, "SUB-01")
    assert [(h.item_id, h.revision, h.current_revision) for h in history] == [(valve, "0", "1")]
    assert history[0].flag.startswith("History – superseded by revision 1")
    assert release_blockers(b, valve) == ["SUB-01 rev 1: Not started"]
    # The Exception's link is kept and still resolves (to the current revision).
    assert ExceptionLink.objects.filter(bid=bid, issue_id=exc.issue_id).count() == 1
    assert submittal_history(b, "SUB-NONE") == []


def test_b44b_changes_sheet_lists_purchasing_change_log(team: Team) -> None:  # noqa: F811
    bid, _, by = _started(team, "SAMPLE-B44B-CHG")
    other, _, _ = _started(team, "SAMPLE-B44B-CHG2")
    b = bid.bid_id
    _package(bid, team, "PO-01")
    _package(other, team, "PO-01")
    add_flowdown(b, "PO-01", FAR, by=by)
    add_flowdown(other.bid_id, "PO-01", QUALITY, by=by)
    set_applies(b, "FLD-0001", FlowdownApplies.YES, by=by, rationale="SAMPLE rationale")

    rows = changes(b)
    assert rows and all(r.field not in STAMPS for r in rows)
    assert all(not r.record_id.startswith(("UUID", "(")) for r in rows)
    decided = [r for r in rows if r.record_id == "Flowdown FLD-0001" and r.field == "applies"]
    assert [(r.previous, r.new, r.reason, r.source) for r in decided] == [
        ("", "Not verified", "", SOURCE),
        ("Not verified", "Yes", "SAMPLE rationale", SOURCE),
    ]
    assert [r.timestamp for r in rows] == sorted(r.timestamp for r in rows)
    assert not any(r.new == QUALITY for r in rows)  # the other bid's rows are not listed
    assert any(r.record_id.startswith("Item ") for r in rows)  # Initial Build rows too
    # Only Purchasing records: the bid's estimating rows are in change_log but not listed.
    logged = ChangeLog.objects.filter(bid_id=str(b))
    assert logged.exclude(record_type__startswith="purchasing.").exists()
    assert (
        len(rows)
        == logged.filter(record_type__startswith="purchasing.").exclude(field__in=STAMPS).count()
    )
