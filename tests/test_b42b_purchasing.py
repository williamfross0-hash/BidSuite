"""B42b: Initial Build Exceptions, Sources, -PUR items and 9.4 screens (design 9.1, 9.2,
9.2a, 9.2b, 9.4; AT-A2).

Done when: takeoff RFIs are carried into Exceptions with their original IDs
(test_b42b_takeoff_rfis_into_exceptions_with_original_ids); Sources list the document
register and mapped Sheet Register entries (test_b42b_sources_list_register_and_sheets);
AT-A2 passes (test_at_a2_purchasing_for_every_award). SAMPLE data only.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team, _bid
from test_b19a_grids import _doc, _file
from test_b20a_estimate import _t, team  # noqa: F401
from test_b42a_purchasing import _awarded, _row, _takeoff, _v

from app.core.models import Item, ItemOrigin
from app.estimating.contracts import BidType, FundingSource, RoutingAnswers
from app.estimating.models import Bid, Rfi, RfiItem
from app.purchasing.contracts import ExceptionSource, LinkedRecord, QuantityBasis
from app.purchasing.exceptions import carry_takeoff_rfis
from app.purchasing.initialbuild import start_purchasing
from app.purchasing.models import ExceptionLink, PurchasingException, PurchasingItem
from app.purchasing.newitems import add_item
from app.purchasing.screens import SCREENS, screens
from app.purchasing.sources import NOT_REGISTERED, SHEET_ROLE, sources
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate
from app.takeoff.models import Sheet

pytestmark = pytest.mark.django_db


def _rfi(bid: Bid, people: Team, rfi_id: str, origin: str = "Takeoff", status: str = "") -> Rfi:
    rfi = Rfi(bid=bid, rfi_id=rfi_id, origin=origin, question=f"SAMPLE question {rfi_id}?",
              location="SAMPLE L1", impact_quantity="SAMPLE 4 EA", status=status,
              suggested_resolution="SAMPLE confirm valve size", owner=people.manager,
              created_by=people.manager)  # fmt: skip
    setattr(rfi, "impact_price", Tracked.unknown("SAMPLE"))  # noqa: B010
    rfi.save()
    return rfi


def _sheet(bid: Bid, people: Team, name: str, page: int, number: str) -> Sheet:
    f = _file(bid, name, people.estimator)
    sheet = Sheet(bid=bid, bid_file=f, page=page, label=f"{name} p{page}", sheet_number=number,
                  title="SAMPLE PLAN", revision="B", kind="Vector",
                  created_by=people.manager)  # fmt: skip
    setattr(sheet, "sheet_date", TrackedDate.unknown("SAMPLE"))  # noqa: B010
    sheet.save()
    return sheet


def _start(bid: Bid, people: Team) -> None:
    start_purchasing(bid.bid_id, by=str(people.estimator.pk))


def test_b42b_takeoff_rfis_into_exceptions_with_original_ids(team: Team) -> None:  # noqa: F811
    bid = _awarded(_bid(team, "SAMPLE-B42B-1"))
    line = _takeoff(bid, team)
    _rfi(bid, team, "RFI-SAMPLE-T07")
    RfiItem.objects.create(bid=bid, rfi_id="RFI-SAMPLE-T07", item_id=line.item_id,
                           created_by=team.manager)  # fmt: skip
    _rfi(bid, team, "RFI-SAMPLE-T03", status="Open")
    _rfi(bid, team, "RFI-SAMPLE-T09", status="Answered")  # not open: not carried
    _rfi(bid, team, "RFI-SAMPLE-E01", origin="Estimating")  # not a takeoff RFI

    _start(bid, team)

    rows = list(PurchasingException.objects.filter(bid=bid).order_by("issue_id"))
    assert [(r.issue_id, r.source_rfi_id) for r in rows] == [
        ("EXC-0001", "RFI-SAMPLE-T03"),
        ("EXC-0002", "RFI-SAMPLE-T07"),
    ]  # the original RFI IDs, never renumbered (Purchasing §2A)
    exc = rows[1]
    assert exc.source_kind == ExceptionSource.TAKEOFF_RFI.value
    assert (exc.description, exc.status, exc.hold) == (
        "SAMPLE question RFI-SAMPLE-T07?",
        "Open",
        False,
    )
    assert exc.consequence == "Quantity: SAMPLE 4 EA" and exc.owner == str(team.manager.pk)
    assert exc.action_needed == "SAMPLE confirm valve size" and exc.evidence == "SAMPLE L1"
    assert exc.source_rfi == Rfi.objects.get(bid=bid, rfi_id="RFI-SAMPLE-T07")
    links = ExceptionLink.objects.filter(bid=bid, issue_id="EXC-0002")
    assert [(k.record_type, k.record_id) for k in links] == [
        (LinkedRecord.ITEM.value, line.item_id)
    ]

    _rfi(bid, team, "RFI-SAMPLE-T10")  # a re-run carries only the new RFI
    added = carry_takeoff_rfis(bid.bid_id, by=str(team.lead.pk))
    assert [(e.issue_id, e.source_rfi_id) for e in added] == [("EXC-0003", "RFI-SAMPLE-T10")]
    assert carry_takeoff_rfis(bid.bid_id, by=str(team.lead.pk)) == []

    bad = {"description": "SAMPLE", "raised_on": exc.raised_on, "created_by": team.manager}
    with pytest.raises(IntegrityError), transaction.atomic():  # 9.2b CHECK: New has no RFI
        PurchasingException.objects.create(
            bid=bid, issue_id="EXC-0099", source_kind="New", source_rfi_id="RFI-SAMPLE-T03", **bad
        )
    with pytest.raises(IntegrityError), transaction.atomic():  # same-bid RFI reference
        PurchasingException.objects.create(
            bid=bid, issue_id="EXC-0098", source_kind="Takeoff RFI", source_rfi_id="RFI-NONE", **bad
        )


def test_b42b_sources_list_register_and_sheets(team: Team) -> None:  # noqa: F811
    bid = _awarded(_bid(team, "SAMPLE-B42B-2"))
    drawing = _sheet(bid, team, "SAMPLE_M_Plans.pdf", 1, "M-101")
    _doc(bid, "D-002", drawing.bid_file, team.estimator, title="SAMPLE Mechanical plans",
         revision="B", purchasing_role="Drawings", sha256=drawing.bid_file.sha256)  # fmt: skip
    spec = _file(bid, "SAMPLE_Spec_23.pdf", team.estimator)
    _doc(bid, "D-001", spec, team.estimator, title="SAMPLE Spec 23", sha256=spec.sha256,
         superseded_by=None, pages_reviewed="1-40", gaps="SAMPLE page 12 unreadable")  # fmt: skip
    loose = _sheet(bid, team, "SAMPLE_Loose.pdf", 2, "M-501")  # its file has no T2 row

    _start(bid, team)
    rows = sources(bid.bid_id)

    assert [(r.doc_id, r.role, r.sheet_id) for r in rows] == [
        ("D-001", "", None),
        ("D-002", "Drawings", None),
        ("D-002", SHEET_ROLE, drawing.pk),  # the sheet maps to its drawing's Document ID
        ("", SHEET_ROLE, loose.pk),
    ]
    d1, sheet, unregistered = rows[0], rows[2], rows[3]
    assert (d1.file_name, d1.status, d1.pages_reviewed, d1.gaps) == (
        "SAMPLE_Spec_23.pdf", "Current", "1-40", "SAMPLE page 12 unreadable")  # fmt: skip
    assert (sheet.title, sheet.revision_date, sheet.pages_reviewed, sheet.readability) == (
        "M-101 SAMPLE PLAN", "B", "PDF page 1", "Vector")  # fmt: skip
    assert unregistered.gaps == NOT_REGISTERED and unregistered.status == "Current"


def test_b42b_new_items_get_pur_suffix(team: Team) -> None:  # noqa: F811
    bid = _awarded(_bid(team, "SAMPLE-B42B-3"))
    line = _takeoff(bid, team)  # MP-0001
    _start(bid, team)

    row = add_item(bid.bid_id, prefix="MP", description="SAMPLE valve tag kit",
                   source="SAMPLE spec 23 05 53 para 2.1", by=str(team.lead.pk),
                   quantity=_t("2"), base_unit="EA")  # fmt: skip
    assert line.item_id == "MP-0001" and row.item_id == "MP-0002-PUR"
    item = Item.objects.get(bid=bid, item_id="MP-0002-PUR")
    assert item.origin == ItemOrigin.PUR
    qty = _v(row, "documented_qty")
    assert (qty.value, qty.source_ref) == (Decimal(2), "SAMPLE spec 23 05 53 para 2.1")
    assert row.quantity_basis == QuantityBasis.USER_ENTERED.value
    assert _v(row, "basis_amount").marker is Marker.UNKNOWN
    second = add_item(bid.bid_id, prefix="MP", description="SAMPLE spare gaskets",
                      source="SAMPLE spec 23 05 23", by=str(team.lead.pk))  # fmt: skip
    assert second.item_id == "MP-0003-PUR" and _v(second, "documented_qty").marker is Marker.UNKNOWN
    with pytest.raises(ValueError, match="source"):
        add_item(bid.bid_id, prefix="MP", description="SAMPLE", source=" ", by=str(team.lead.pk))
    assert _row(bid, "MP-0002-PUR").item == item  # same-bid Item reference
    assert PurchasingItem.objects.filter(bid=bid).count() == 3


def test_at_a2_purchasing_for_every_award(team: Team) -> None:  # noqa: F811
    """AT-A2 (9.1): a commercial award starts Purchasing; federal-only screens read Not
    applicable with a reason. A federal award has every screen except the defense-only one
    to check; a federally assisted State and local job keeps Davis-Bacon and domestic
    content."""
    bid = _awarded(_bid(team, "SAMPLE-B42B-4"))
    assert bid.bid_type == BidType.COMMERCIAL.value
    _takeoff(bid, team)
    _start(bid, team)
    assert PurchasingItem.objects.filter(bid=bid).count() == 1  # Purchasing started

    commercial = {s.name: s for s in screens(bid.bid_id)}
    assert list(commercial) == [name for name, _, _ in SCREENS]
    applies = {n for n, s in commercial.items() if s.applies}
    assert applies == {"Retainage", "Export control (ITAR or EAR)"}
    for name, s in commercial.items():
        if not s.applies:
            assert s.status.startswith("Not applicable – a ")
            assert s.status.endswith("bid type is Commercial"), name
    assert commercial["Retainage"].status.startswith("Not verified – ")

    fed = _awarded(_bid(team, "SAMPLE-B42B-5", routing=RoutingAnswers(
        FundingSource.DIRECT_FEDERAL, defense_buyer=False, dfars_clauses=False)))  # fmt: skip
    assert fed.bid_type == BidType.FEDERAL.value
    _start(fed, team)
    federal = [s for s in screens(fed.bid_id) if not s.applies]
    assert [s.name for s in federal] == ["Specialty-metals restrictions"]
    assert "defense-only" in federal[0].status

    assisted = _awarded(_bid(team, "SAMPLE-B42B-6", routing=RoutingAnswers(
        FundingSource.FEDERALLY_ASSISTED, defense_buyer=False, dfars_clauses=False)))  # fmt: skip
    assert assisted.bid_type == BidType.STATE_LOCAL.value
    _start(assisted, team)
    on = {s.name for s in screens(assisted.bid_id) if s.applies}
    assert on == {"Retainage", "Export control (ITAR or EAR)", "Davis-Bacon for site work",
                  "Domestic content (Buy American, BABA, TAA)"}  # fmt: skip
