"""B45a: 9.2b change rules, source citations and the no-delete rule (9.2b).

Done when (B45 was split into B45a, B45b, B45c): a Quote, citation or Exception link naming
an ID of another bid is refused by the database (test_at_p6_cross_bid_reference_rejected;
the workbook-import half of AT-P6 is B45c); a carried takeoff RFI keeps its ID and its
answer flags the Exception without closing it or clearing HOLD (test_at_p7_…); a reopened
RFI reopens its closed Exceptions and re-evaluates HOLD (test_at_p8_…); a superseded source
marks citations stale and opens one recheck Exception (test_at_p9_…); a revised selected
quote keeps the selection, shown Not verified (test_at_p10_…); referenced records cannot be
deleted (test_at_p11_…); a Do not use (or SAM.gov-excluded) selected or mandatory vendor
puts the item on HOLD with an Exception and keeps the quote (test_at_p12_…). SAMPLE data only.
"""

from datetime import date
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team
from test_b19a_grids import _doc, _file
from test_b20a_estimate import team  # noqa: F401
from test_b42b_purchasing import _rfi
from test_b43_vendors_quotes import _item, _started
from test_b44b_flowdowns import FAR, _package

from app.core.audit import audit_context
from app.core.models import ChangeLog
from app.estimating.models import Bid, Document, Rfi
from app.purchasing.citations import add_citation, citations
from app.purchasing.contracts import CitationRecord, EvidenceType, LinkedRecord
from app.purchasing.exceptions import carry_takeoff_rfis, link
from app.purchasing.flowdowns import add_flowdown
from app.purchasing.models import (
    ExceptionLink,
    Flowdown,
    PurchasingException,
    PurchasingItem,
    Quote,
    SourceCitation,
    Submittal,
    Vendor,
)
from app.purchasing.quotes import QuoteRefused, place_quote, reserve_mandatory, revise_quote
from app.purchasing.references import ReferenceRefused
from app.purchasing.ruleevents import (
    FLAG_ANSWERED,
    FLAG_REOPENED,
    FLAG_WITHDRAWN,
    SOURCE,
    SUPERSEDED,
)
from app.purchasing.selection import (
    BASIS_SUPERSEDED,
    CONDITIONAL,
    SELECTED_SUPERSEDED,
    VENDOR_DO_NOT_USE,
    item_flags,
    quote_flags,
    select_quote,
)
from app.purchasing.submittals import add_submittal
from app.purchasing.vendors import add_vendor, log_exception, record_sam_check, update_vendor

pytestmark = pytest.mark.django_db


def _item_row(bid: Bid, item_id: str) -> PurchasingItem:
    return PurchasingItem.objects.get(bid=bid, item_id=item_id)


def _exc(bid: Bid, issue_id: str) -> PurchasingException:
    return PurchasingException.objects.get(bid=bid, issue_id=issue_id)


def _set(row: Any, person: Team, **values: Any) -> None:
    """A person's edit of a T8, T2 or Vendors row made outside Purchasing (a grid page)."""
    for name, value in values.items():
        setattr(row, name, value)
    row.updated_by = person.manager
    with audit_context(person=str(person.manager.pk), source="SAMPLE grid"):
        row.save()


def _carried(bid: Bid, people: Team, rfi_id: str, item: str, by: str) -> PurchasingException:
    """A takeoff RFI carried into Exceptions, linked to the item, both on HOLD."""
    _rfi(bid, people, rfi_id)
    exc = carry_takeoff_rfis(bid.bid_id, by=by)[0]
    link(exc, LinkedRecord.ITEM, item, people.estimator)
    exc.hold = True
    exc.save()
    row = _item_row(bid, item)
    row.hold = True
    row.save()
    return exc


def _quote(bid: Bid, item: str, vendor: Vendor, by: str, slot: int = 1) -> Quote:
    return place_quote(bid.bid_id, item, slot, supplier_name="", vendor_id=vendor.vendor_id,
                       evidence_type=EvidenceType.FORMAL, by=by)  # fmt: skip


def test_at_p6_cross_bid_reference_rejected(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B45A-P6")
    other, _, other_by = _started(team, "SAMPLE-B45A-P6B")
    other_item = _item(other, other_by, "SAMPLE item only on the other bid")
    assert not PurchasingItem.objects.filter(bid=bid, item_id=other_item).exists()
    user = team.estimator
    doc = _doc(bid, "D-01", _file(bid, "SAMPLE spec.pdf", user), user)
    other_doc = _doc(other, "D-09", _file(other, "SAMPLE other.pdf", user), user)
    exc = log_exception(bid, user, "SAMPLE issue")

    with pytest.raises(ReferenceRefused):  # in code, with a plain message
        add_citation(bid.bid_id, doc.doc_id, CitationRecord.ITEM, other_item, by=by)
    with pytest.raises(ReferenceRefused):
        add_citation(bid.bid_id, other_doc.doc_id, CitationRecord.ITEM, item, by=by)
    with pytest.raises(ReferenceRefused):
        link(exc, LinkedRecord.ITEM, other_item, user)
    refused: list[Any] = [  # by the database when the code is bypassed
        lambda: Quote.objects.create(
            bid=bid,
            quote_id="QTE-9001",
            item_id=other_item,
            slot=1,
            is_current=True,
            created_by=user,
        ),  # fmt: skip
        lambda: SourceCitation.objects.create(
            bid=bid,
            citation_id="CIT-9001",
            doc_id="D-01",
            record_type="Item",
            record_id=other_item,
            created_by=user,
        ),  # fmt: skip
        lambda: SourceCitation.objects.create(
            bid=bid,
            citation_id="CIT-9002",
            doc_id="D-09",
            record_type="Item",
            record_id=item,
            created_by=user,
        ),  # fmt: skip
        lambda: SourceCitation.objects.create(
            bid=bid,
            citation_id="CIT-9003",
            doc_id="D-01",
            record_type="Exception",
            record_id="EXC-9999",
            created_by=user,
        ),  # fmt: skip
        lambda: ExceptionLink.objects.create(
            bid=bid,
            issue_id=exc.issue_id,
            record_type="Item",
            record_id=other_item,
            created_by=user,
        ),  # fmt: skip
    ]
    for make in refused:
        with pytest.raises(IntegrityError), transaction.atomic():
            make()
    good = add_citation(bid.bid_id, "D-01", CitationRecord.EXCEPTION, exc.issue_id, by=by,
                        pdf_page=3, spec_paragraph="SAMPLE 2.1.A")  # fmt: skip
    assert good.citation_id == "CIT-0001"
    cited = citations(bid.bid_id, CitationRecord.EXCEPTION, exc.issue_id)
    assert [c.citation_id for c in cited] == ["CIT-0001"]
    with pytest.raises(IntegrityError), transaction.atomic():  # update checked too
        good.record_id = other_item
        good.record_type = "Item"
        good.save()


def test_at_p7_rfi_carried_with_original_id(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B45A-P7")
    exc = _carried(bid, team, "RFI-SAMPLE-07", item, by)
    assert exc.source_rfi_id == "RFI-SAMPLE-07"  # never renumbered

    _set(Rfi.objects.get(bid=bid, rfi_id="RFI-SAMPLE-07"), team, status="Answered")
    exc = _exc(bid, exc.issue_id)
    assert (exc.source_rfi_id, exc.status, exc.review_flag, exc.hold) == (
        "RFI-SAMPLE-07", "Open", FLAG_ANSWERED, True)  # fmt: skip
    assert _item_row(bid, item).hold is True  # HOLD not cleared automatically

    second = _carried(bid, team, "RFI-SAMPLE-08", item, by)
    _set(Rfi.objects.get(bid=bid, rfi_id="RFI-SAMPLE-08"), team, status="Withdrawn")
    second = _exc(bid, second.issue_id)
    assert (second.status, second.review_flag) == ("Open", FLAG_WITHDRAWN)


def test_at_p8_rfi_reopened(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B45A-P8")
    exc = _carried(bid, team, "RFI-SAMPLE-11", item, by)
    rfi = Rfi.objects.get(bid=bid, rfi_id="RFI-SAMPLE-11")
    _set(rfi, team, status="Answered")
    exc = _exc(bid, exc.issue_id)  # the owner closes it and clears the item's HOLD
    exc.status = "Closed"
    exc.save()
    row = _item_row(bid, item)
    row.hold = False
    row.save()

    _set(Rfi.objects.get(bid=bid, rfi_id="RFI-SAMPLE-11"), team, status="Open")
    exc = _exc(bid, exc.issue_id)
    assert (exc.status, exc.review_flag, exc.source_rfi_id) == (
        "Open", FLAG_REOPENED, "RFI-SAMPLE-11")  # fmt: skip
    assert _item_row(bid, item).hold is True  # re-evaluated: an open HOLD Exception
    logged = ChangeLog.objects.filter(bid_id=str(bid.bid_id), field="status", old="Closed",
                                      new="Open", source=SOURCE)  # fmt: skip
    assert [r.reason for r in logged] == ["RFI RFI-SAMPLE-11 Answered → Open"]


def test_at_p9_superseded_source(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B45A-P9")
    both = _item(bid, by, "SAMPLE strainer")
    user = team.estimator
    old = _doc(bid, "D-01", _file(bid, "SAMPLE spec r0.pdf", user), user)
    _doc(bid, "D-02", _file(bid, "SAMPLE spec r1.pdf", user), user)
    _doc(bid, "D-03", _file(bid, "SAMPLE drawing.pdf", user), user)
    _package(bid, team, "PO-01")
    fd = add_flowdown(bid.bid_id, "PO-01", FAR, source_doc_id="D-01", by=by)
    vendor = add_vendor(bid.bid_id, "SAMPLE Valve Co", use_flag="Use", by=by)
    quote = _quote(bid, item, vendor, by)
    only = add_citation(bid.bid_id, "D-01", CitationRecord.ITEM, item, by=by, pdf_page=4)
    add_citation(bid.bid_id, "D-01", CitationRecord.ITEM, both, by=by)
    keep = add_citation(bid.bid_id, "D-03", CitationRecord.ITEM, both, by=by)
    add_citation(bid.bid_id, "D-01", CitationRecord.QUOTE, quote.quote_id, by=by)

    _set(old, team, superseded_by="D-02")
    stale = SourceCitation.objects.filter(bid=bid, doc_id="D-01")
    assert stale.count() == 3 and all(c.stale for c in stale)  # never re-pointed
    assert SourceCitation.objects.get(bid=bid, citation_id=keep.citation_id).stale is False
    assert Flowdown.objects.get(bid=bid, flowdown_id=fd.flowdown_id).source_doc_id == "D-01"
    opened = PurchasingException.objects.filter(bid=bid, description=SUPERSEDED)
    assert opened.count() == 1
    links = ExceptionLink.objects.filter(bid=bid, issue_id=opened[0].issue_id)
    assert {(x.record_type, x.record_id) for x in links} == {
        ("Document", "D-01"), ("Item", item), ("Item", both),
        ("Flowdown", fd.flowdown_id)}  # fmt: skip
    assert CONDITIONAL in item_flags(bid.bid_id, item)  # its only source is superseded
    assert CONDITIONAL not in item_flags(bid.bid_id, both)  # D-03 still stands
    assert only.doc_id == "D-01"

    _set(Document.objects.get(bid=bid, doc_id="D-01"), team, title="SAMPLE retitled")
    assert PurchasingException.objects.filter(bid=bid, description=SUPERSEDED).count() == 1
    exc = opened[0]
    exc.status = "Closed"
    exc.save()
    assert CONDITIONAL not in item_flags(bid.bid_id, item)  # reviewed


def test_at_p10_quote_revision_keeps_selection(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B45A-P10")
    vendor = add_vendor(bid.bid_id, "SAMPLE Valve Co", use_flag="Use", by=by)
    first = _quote(bid, item, vendor, by)
    select_quote(bid.bid_id, item, first.quote_id, by=by)
    select_quote(bid.bid_id, item, first.quote_id, by=by, estimate_basis=True)
    assert item_flags(bid.bid_id, item) == []

    second = revise_quote(bid.bid_id, first.quote_id, by=by, evidence="SAMPLE revised offer")
    archived = Quote.objects.get(bid=bid, quote_id=first.quote_id)
    assert archived.is_current is False and second.supersedes_quote_id == first.quote_id
    row = _item_row(bid, item)
    assert (row.selected_quote_id, row.estimate_basis_quote_id) == (first.quote_id,) * 2
    assert item_flags(bid.bid_id, item) == [SELECTED_SUPERSEDED, BASIS_SUPERSEDED]

    with pytest.raises(QuoteRefused):  # an archived quote cannot be chosen again
        select_quote(bid.bid_id, item, first.quote_id, by=by)
    select_quote(bid.bid_id, item, second.quote_id, by=by)  # the user chooses
    assert item_flags(bid.bid_id, item) == [BASIS_SUPERSEDED]


def test_at_p11_no_deletes(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B45A-P11")
    user = team.estimator
    doc = _doc(bid, "D-01", _file(bid, "SAMPLE spec.pdf", user), user)
    vendor = add_vendor(bid.bid_id, "SAMPLE Valve Co", use_flag="Use", by=by)
    quote = _quote(bid, item, vendor, by)
    select_quote(bid.bid_id, item, quote.quote_id, by=by)
    add_citation(bid.bid_id, "D-01", CitationRecord.ITEM, item, by=by)
    _carried(bid, team, "RFI-SAMPLE-21", item, by)
    sub = add_submittal(bid.bid_id, "SUB-01", "SAMPLE valve data", by=by, items=(item,))
    records: list[Any] = [
        doc,
        Rfi.objects.get(bid=bid, rfi_id="RFI-SAMPLE-21"),
        _item_row(bid, item),
        quote,
        sub,
        vendor,
    ]
    for record in records:
        model = type(record)
        with pytest.raises(Exception), transaction.atomic():  # noqa: B017, PT011
            record.delete()
        with pytest.raises(Exception), transaction.atomic():  # noqa: B017, PT011
            model._default_manager.filter(pk=record.pk).delete()
        assert model._default_manager.filter(pk=record.pk).exists(), model.__name__
    assert Submittal.objects.filter(bid=bid, submittal_id="SUB-01").count() == 1


def test_at_p12_do_not_use_vendor(team: Team) -> None:  # noqa: F811
    bid, selected, by = _started(team, "SAMPLE-B45A-P12")
    mandatory = _item(bid, by, "SAMPLE pump seal kit")
    other = _item(bid, by, "SAMPLE gauge")
    excluded_item = _item(bid, by, "SAMPLE strainer")
    vendor = add_vendor(bid.bid_id, "SAMPLE Valve Co", use_flag="Use", by=by)
    later = add_vendor(bid.bid_id, "SAMPLE Strainer Co", use_flag="Use", by=by)
    q_sel = _quote(bid, selected, vendor, by)
    select_quote(bid.bid_id, selected, q_sel.quote_id, by=by)
    q_man = reserve_mandatory(bid.bid_id, mandatory, supplier_name="", vendor_id=vendor.vendor_id,
                              requirement_source="SAMPLE contract clause H-2", by=by)  # fmt: skip
    q_other = _quote(bid, other, vendor, by)  # neither selected nor mandatory
    q_exc = _quote(bid, excluded_item, later, by)
    select_quote(bid.bid_id, excluded_item, q_exc.quote_id, by=by)
    assert not any(_item_row(bid, i).hold for i in (selected, mandatory, other, excluded_item))
    before = {q.quote_id: (q.is_current, q.vendor_id, q.supplier_name)
              for q in Quote.objects.filter(bid=bid)}  # fmt: skip

    update_vendor(bid.bid_id, vendor.vendor_id, use_flag="Do not use", by=by)
    record_sam_check(bid.bid_id, later.vendor_id, registration="Active", exclusion="Excluded",
                     checked=date(2026, 12, 11), by=by)  # fmt: skip

    assert [_item_row(bid, i).hold for i in (selected, mandatory, other, excluded_item)] == [
        True, True, False, True]  # fmt: skip
    after = {q.quote_id: (q.is_current, q.vendor_id, q.supplier_name)
             for q in Quote.objects.filter(bid=bid)}  # fmt: skip
    assert after == before  # quotes kept, unchanged
    assert VENDOR_DO_NOT_USE in quote_flags(bid.bid_id, q_other.quote_id)
    for item_id, quote, v in ((selected, q_sel, vendor), (mandatory, q_man, vendor),
                              (excluded_item, q_exc, later)):  # fmt: skip
        issues = ExceptionLink.objects.filter(bid=bid, record_type="Item", record_id=item_id,
                                              issue_id__in=PurchasingException.objects.filter(
                                                  bid=bid, hold=True,
                                                  description__startswith="Mandatory or selected",
                                              ).values("issue_id"))  # fmt: skip
        assert issues.count() == 1, item_id
        links = ExceptionLink.objects.filter(bid=bid, issue_id=issues[0].issue_id)
        assert {(x.record_type, x.record_id) for x in links} == {
            ("Item", item_id), ("Vendor", v.vendor_id), ("Quote", quote.quote_id)}  # fmt: skip
    with pytest.raises(QuoteRefused):  # a Do not use vendor's quote cannot be chosen
        select_quote(bid.bid_id, other, q_other.quote_id, by=by)
