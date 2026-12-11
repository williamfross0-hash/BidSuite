"""B44a: Submittals with CDRL and FAI types; the item–submittal mapping (9.2a §11, 9.2b, 9.6).

Done when: "Item–submittal mapping is the single authority"
(test_b44a_item_submittal_mapping_is_single_authority). Plus the review history and
user-entered approvals, the 5.3 status machine, the 9.6 deliverable types and the same-bid
keys. SAMPLE data only.
"""

from datetime import date

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team, _bid
from test_b20a_estimate import team  # noqa: F401
from test_b26a_workbook import _req
from test_b43_vendors_quotes import _item, _started

from app.estimating.models import BidDeleteRefused
from app.purchasing.contracts import LinkedRecord, SubmittalEventKind, SubmittalNormalized
from app.purchasing.exceptions import link
from app.purchasing.models import DeliverableType, ItemSubmittal, Submittal, SubmittalEvent
from app.purchasing.submittals import (
    USER_ENTERED,
    SubmittalRefused,
    add_submittal,
    affected_items,
    item_submittals,
    map_item,
    record_event,
    release_blockers,
    revise_submittal,
    set_status,
)
from app.purchasing.vendors import log_exception
from app.rules.status import SubmittalStatus, TransitionRefused
from app.rules.tracked import Marker, TrackedDate

pytestmark = pytest.mark.django_db
DAY = date(2026, 12, 1)
ACTION = SubmittalEventKind.ACTION
APPROVED = SubmittalNormalized.APPROVED


def _approve(bid_id: object, sub_id: str, by: str, evidence: str = "") -> None:
    record_event(bid_id, sub_id, ACTION, by=by, event_date=DAY, actor="SAMPLE A/E",  # type: ignore[arg-type]
                 action_code="NET", normalized=APPROVED, attachment_id=evidence)  # fmt: skip


def test_b44a_item_submittal_mapping_is_single_authority(team: Team) -> None:  # noqa: F811
    bid, valve, by = _started(team, "SAMPLE-B44A-MAP")
    pump = _item(bid, by, "SAMPLE pump")
    b = bid.bid_id
    # Many items per submittal and many submittals per item, all through item_submittal.
    add_submittal(b, "SUB-23-01", "SAMPLE valve product data", items=(valve, pump), by=by)
    add_submittal(b, "SUB-23-02", "SAMPLE valve test report", items=(valve,), by=by,
                  deliverable_type=DeliverableType.CERTIFICATE)  # fmt: skip
    assert affected_items(b, "SUB-23-01") == sorted([valve, pump])
    assert item_submittals(b, valve) == [("SUB-23-01", "0"), ("SUB-23-02", "0")]
    assert item_submittals(b, pump) == [("SUB-23-01", "0")]
    assert not any(f.name in ("item_id", "items") for f in Submittal._meta.get_fields())

    # Item-specific exclusions, partial approval and conditions live on the mapping row.
    map_item(b, "SUB-23-01", pump, by=by, conditions="SAMPLE seal kit to be confirmed")
    _approve(b, "SUB-23-01", by, evidence="SAMPLE-ATT-1")
    _approve(b, "SUB-23-02", by, evidence="SAMPLE-ATT-2")
    assert release_blockers(b, valve) == []
    assert release_blockers(b, pump) == [
        "SUB-23-01 rev 0: conditions: SAMPLE seal kit to be confirmed"
    ]

    # A new revision: the old rows stay as history; only the current revision counts, and
    # "Approved" on rev 0 no longer satisfies the release condition (9.2b).
    map_item(b, "SUB-23-01", pump, by=by, item_exclusions="SAMPLE motor by others")
    rev1 = revise_submittal(b, "SUB-23-01", "1", by=by, title="SAMPLE valve data rev 1")
    assert (rev1.normalized_status, rev1.status) == (SubmittalNormalized.NOT_STARTED.value,
                                                     SubmittalStatus.HOLD.value)  # fmt: skip
    assert affected_items(b, "SUB-23-01") == sorted([valve, pump])
    assert affected_items(b, "SUB-23-01", "0") == sorted([valve, pump])
    copied = ItemSubmittal.objects.get(pk=(b, pump, "SUB-23-01", "1"))
    assert (copied.item_exclusions, copied.conditions) == ("SAMPLE motor by others", "")
    assert release_blockers(b, valve) == ["SUB-23-01 rev 1: Not started"]
    assert ItemSubmittal.objects.filter(bid=bid, submittal_id="SUB-23-01").count() == 4
    old = Submittal.objects.get(pk=(b, "SUB-23-01", "0"))
    assert not old.is_current and old.normalized_status == APPROVED.value

    # Rev 2 covers the valve only: the pump's list is derived again, with no stored copy.
    rev2 = revise_submittal(b, "SUB-23-01", "2", by=by)
    with pytest.raises(BidDeleteRefused):  # Stamped rows are never deleted
        ItemSubmittal.objects.get(pk=(b, pump, "SUB-23-01", "2")).delete()
    assert rev2.title == "SAMPLE valve data rev 1"  # identity carried over
    with pytest.raises(SubmittalRefused, match="exists"):
        revise_submittal(b, "SUB-23-01", "1", by=by)
    with pytest.raises(SubmittalRefused, match="exists"):
        add_submittal(b, "SUB-23-01", "SAMPLE duplicate", by=by)
    with pytest.raises(IntegrityError), transaction.atomic():  # one current per Submittal ID
        _make_current(b)


def _make_current(bid_id: object) -> None:
    row = Submittal.objects.get(pk=(bid_id, "SUB-23-01", "0"))
    row.is_current = True
    row.save()


def test_b44a_review_history_and_user_entered_approval(team: Team) -> None:  # noqa: F811
    bid, valve, by = _started(team, "SAMPLE-B44A-EV")
    b = bid.bid_id
    add_submittal(b, "SUB-01", "SAMPLE shop drawings", items=(valve,), by=by)
    with pytest.raises(SubmittalRefused, match="code"):
        record_event(b, "SUB-01", ACTION, by=by, event_date=DAY, normalized=APPROVED)
    record_event(b, "SUB-01", SubmittalEventKind.RECEIVED, by=by, event_date=DAY,
                 transmittal_no="SAMPLE-T-7")  # fmt: skip
    record_event(b, "SUB-01", ACTION, by=by, event_date=DAY, action_code="B - SAMPLE",
                 normalized=SubmittalNormalized.RETURNED_WITH_CONDITIONS)  # fmt: skip
    _approve(b, "SUB-01", by)  # no attachment: user-entered, Not verified
    events = SubmittalEvent.objects.filter(bid=bid, submittal_id="SUB-01").order_by("event_no")
    assert [(e.event_no, e.event, e.action_code) for e in events] == [
        (1, "Received", ""), (2, "Action", "B - SAMPLE"), (3, "Action", "NET")]  # fmt: skip
    sub = Submittal.objects.get(pk=(b, "SUB-01", "0"))
    approval: TrackedDate = getattr(sub, "approval_date")  # noqa: B009 (TrackedDateField)
    assert (sub.original_code, approval.value) == ("NET", DAY)
    assert approval.marker is Marker.NOT_VERIFIED
    assert release_blockers(b, valve) == [f"SUB-01 rev 0: approval Not verified ({USER_ENTERED})"]


def test_b44a_status_machine_needs_receipt(team: Team) -> None:  # noqa: F811
    bid, valve, by = _started(team, "SAMPLE-B44A-ST")
    b = bid.bid_id
    add_submittal(b, "SUB-02", "SAMPLE product data", items=(valve,), by=by)
    with pytest.raises(TransitionRefused):
        set_status(b, "SUB-02", SubmittalStatus.SUBMITTED, by=by)  # HOLD → SUBMITTED
    set_status(b, "SUB-02", SubmittalStatus.READY, by=by)
    with pytest.raises(TransitionRefused, match="receipt"):
        set_status(b, "SUB-02", SubmittalStatus.SUBMITTED, by=by)
    sub = set_status(b, "SUB-02", SubmittalStatus.SUBMITTED, by=by, receipt_file="SAMPLE-RCPT")
    assert sub.status == SubmittalStatus.SUBMITTED.value
    event = SubmittalEvent.objects.get(bid=bid, submittal_id="SUB-02")
    assert (event.event, event.attachment_id) == ("Submitted", "SAMPLE-RCPT")


def test_b44a_cdrl_fai_and_certificate_records(team: Team) -> None:  # noqa: F811
    bid, valve, by = _started(team, "SAMPLE-B44A-96")
    b = bid.bid_id
    _req(bid, team, "R-SAMPLE-CofC")
    cdrl = add_submittal(b, "CDRL-A001", "SAMPLE test plan", by=by,
                         deliverable_type=DeliverableType.CDRL, cdrl_frequency="SAMPLE ONE/R",
                         cdrl_distribution="SAMPLE 2 copies")  # fmt: skip
    fai = add_submittal(b, "FAI-001", "SAMPLE first article", items=(valve,), by=by,
                        deliverable_type=DeliverableType.FAI,
                        customer_po="SAMPLE-PO-1")  # fmt: skip
    cert = add_submittal(b, "CERT-001", "SAMPLE C of C", items=(valve,), by=by,
                         deliverable_type=DeliverableType.CERTIFICATE,
                         customer_req_id="R-SAMPLE-CofC")  # fmt: skip
    assert (cdrl.deliverable_type, cdrl.cdrl_frequency) == ("CDRL item (DD 1423)", "SAMPLE ONE/R")
    assert affected_items(b, fai.submittal_id) == [valve]  # FAI parts via the same mapping
    assert cert.customer_req_id == "R-SAMPLE-CofC"
    assert getattr(cdrl, "planned_submission").marker is Marker.UNKNOWN  # noqa: B009
    with pytest.raises(IntegrityError), transaction.atomic():  # no such T1 requirement
        add_submittal(b, "CERT-002", "SAMPLE report", by=by, customer_req_id="R-NONE")
    with pytest.raises(IntegrityError), transaction.atomic():  # not a 9.6 type
        _save_type(b)


def _save_type(bid_id: object) -> None:
    row = Submittal.objects.get(pk=(bid_id, "FAI-001", "0"))
    row.deliverable_type = "SAMPLE other"
    row.save()


def test_b44a_same_bid_keys_and_exception_link(team: Team) -> None:  # noqa: F811
    bid, valve, by = _started(team, "SAMPLE-B44A-KEY")
    other = _bid(team, "SAMPLE-B44A-OTHER")
    b = bid.bid_id
    add_submittal(b, "SUB-03", "SAMPLE data", by=by)
    with pytest.raises(SubmittalRefused, match="not a Purchasing item"):
        map_item(b, "SUB-03", "MP-9999", by=by)
    sub = Submittal.objects.get(pk=(b, "SUB-03", "0"))
    with pytest.raises(IntegrityError), transaction.atomic():  # no such revision
        ItemSubmittal.objects.create(bid=bid, item_id=valve, submittal_id="SUB-03",
                                     revision="9", created_by=sub.created_by)  # fmt: skip
    with pytest.raises(IntegrityError), transaction.atomic():  # another bid's submittal
        ItemSubmittal.objects.create(bid=other, item_id=valve, submittal_id="SUB-03",
                                     revision="0", created_by=sub.created_by)  # fmt: skip
    exc = log_exception(bid, sub.created_by, "SAMPLE submittal issue")
    link(exc, LinkedRecord.SUBMITTAL, "SUB-03", sub.created_by)
    with pytest.raises(ValueError, match="not a Submittal"):
        link(exc, LinkedRecord.SUBMITTAL, "SUB-NONE", sub.created_by)
