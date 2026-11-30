"""B19b: the T8 RFI log and the T1 compliance matrix on the B19a grid engine (design 7.4c
T1 and T8, 6.2 item references, 11.6 grids). SAMPLE data only.

Done when (B19 "Grids edit and export", T8 and T1 part, including their Linked/Affected
Item IDs): test_b19b_grids_edit_and_export.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b19a_grids import _csv, _doc, _file

from app.core.contracts import Role
from app.core.items import create_item, supersede
from app.core.models import ChangeLog, DownloadLog, Item, ItemOrigin
from app.estimating import grids, revision
from app.estimating.models import (
    Bid,
    BidDeleteRefused,
    ComplianceReq,
    ComplianceReqItem,
    Rfi,
    RfiItem,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]

T8_HEADERS = [
    "RFI ID", "Origin (Estimating/Takeoff)", "Source RFI ID", "Doc ID", "Sheet/Detail/Section",
    "Question", "Conflict Between", "Affected Item IDs", "Impact on Quantity",
    "Impact on Price", "Suggested Resolution", "Owner", "Date Submitted", "Channel",
    "Response", "Response Date", "Addendum/SF 30 Ref", "Status",
]  # fmt: skip
T1_HEADERS = [
    "Req ID", "Business Unit (from company settings)", "Source Doc ID", "Section/Page/Clause",
    "Drawing/Sheet", "Addendum or SF 30 No.", "Effective Revision", "Obligation Text",
    "Due Phase (With Offer/Before Award/Performance)",
    "Applicability (Applicable/Inapplicable/Not verified)", "Applicability Rationale",
    "Information Category (None/FCI/CUI/Export-controlled)", "Responsible Role",
    "Responsible Person", "Due Date", "Due Time", "Time Zone", "Proof Required",
    "Cost Impact", "Schedule Impact", "Bid Destination (Form/Volume/Estimate Line)",
    "Linked RFI ID", "Linked Item IDs", "Status", "Reviewer", "Review Date",
]  # fmt: skip


@pytest.fixture
def team() -> Team:
    return Team()


def _items(bid: Bid, team: Team, *ids: str) -> list[Item]:
    return [
        create_item(
            bid_id=bid.bid_id,
            item_id=i,
            origin=ItemOrigin.EST,
            description=f"SAMPLE item {i}",
            current_rev="A",
            created_by=team.estimator,
        )  # fmt: skip
        for i in ids
    ]


def _links(model: Any, bid: Bid, **key: str) -> list[str]:
    return sorted(model.objects.filter(bid=bid, **key).values_list("item_id", flat=True))


def test_b19b_grids_edit_and_export(team: Team, django_capture_on_commit_callbacks: Commit) -> None:
    """B19 Done when, T8 and T1: rows with their Linked/Affected Item IDs are added and
    edited on the grids and exported with the Word headers in Word order; link rows are
    written to rfi_item / compliance_req_item; writes are logged and bump the revision."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B19B-1")
    _items(bid, team, "MP-0001", "MP-0002", "MP-0003")
    _doc(bid, "D-001", _file(bid, "SAMPLE-drawings.pdf", team.estimator), team.estimator)
    _doc(bid, "A-001", _file(bid, "SAMPLE-addendum.pdf", team.estimator), team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    bid_page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert "RFI log" in bid_page and "Compliance matrix" in bid_page

    # T8: an RFI on two items, then edited to a different set.
    new_rfi = reverse("bid_grid_new", args=[bid.bid_id, "rfi"])
    form = client.get(new_rfi).content.decode()
    assert "Affected Item IDs" in form and "Item IDs of this bid" in form
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(new_rfi, {"rfi_id": "RFI-001", "origin": "Takeoff",
                                  "source_rfi_id": "TO-7", "doc_id": "D-001",
                                  "location": "M-201 detail 4",
                                  "question": "SAMPLE: pipe size conflicts with schedule",
                                  "item_links": "MP-0002, MP-0001", "impact_price": "1250.50",
                                  "owner": team.lead.pk,
                                  "date_submitted": "2026-11-10"})  # fmt: skip
        assert r.status_code == 302
        assert r["Location"] == reverse("bid_grid", args=[bid.bid_id, "rfi"])
    rfi = Rfi.objects.get(bid=bid, rfi_id="RFI-001")
    price: Tracked = getattr(rfi, "impact_price")  # noqa: B009 (mypy does not see the property)
    assert price.value == Decimal("1250.50") and price.marker == Marker.NONE
    assert _links(RfiItem, bid, rfi_id="RFI-001") == ["MP-0001", "MP-0002"]
    edit = reverse("bid_grid_row", args=[bid.bid_id, "rfi", "RFI-001"])
    assert 'value="MP-0001; MP-0002"' in client.get(edit).content.decode()
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(edit, {"origin": "Takeoff", "source_rfi_id": "TO-7", "doc_id": "D-001",
                               "question": "SAMPLE: pipe size conflicts with schedule",
                               "item_links": "MP-0002 MP-0003", "impact_price": "",
                               "response": "SAMPLE: use 2 in.", "response_date": "2026-11-12",
                               "addendum_ref": "A-001", "status": "Answered"})  # fmt: skip
        assert r.status_code == 302
    rfi = Rfi.objects.get(bid=bid, rfi_id="RFI-001")
    price = getattr(rfi, "impact_price")  # noqa: B009
    assert price.value is None and price.marker == Marker.UNKNOWN  # Unknown, never 0
    assert rfi.addendum_ref == "A-001" and rfi.owner is None and rfi.updated_by == team.estimator
    assert _links(RfiItem, bid, rfi_id="RFI-001") == ["MP-0002", "MP-0003"]
    assert revision.bid_of(rfi) == bid.bid_id
    assert ChangeLog.objects.filter(bid_id=str(bid.bid_id), record_type="estimating.RfiItem",
                                    new="MP-0003").exists()  # fmt: skip
    assert ChangeLog.objects.filter(bid_id=str(bid.bid_id), record_type="estimating.RfiItem",
                                    field="(deleted)",
                                    old__endswith="item link MP-0001").exists()  # fmt: skip

    # T1: a requirement reviewed as Applicable, linked to the RFI and two items.
    new_req = reverse("bid_grid_new", args=[bid.bid_id, "compliance"])
    form = client.get(new_req).content.decode()
    assert '<option value="Not verified" selected>' in form
    assert f'value="{bid.business_unit_id}" selected' in form
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(new_req, {"req_id": "R-001", "business_unit": bid.business_unit_id,
                                  "source_doc_id": "D-001", "section_page_clause": "01 33 00",
                                  "obligation": "SAMPLE: submit pipe data with the offer",
                                  "due_phase": "With Offer", "applicability": "Applicable",
                                  "information_category": "CUI",
                                  "responsible_role": "Contracts Lead",
                                  "responsible_person": team.lead.pk,
                                  "due_date": "2026-12-01", "due_time": "14:00",
                                  "due_tz": "America/New_York", "cost_impact": "-300",
                                  "destination": "Volume", "rfi_id": "RFI-001",
                                  "item_links": "MP-0001;MP-0003", "reviewer": team.lead.pk,
                                  "review_date": "2026-11-20"})  # fmt: skip
        assert r.status_code == 302
        r = client.post(new_req, {"req_id": "R-002", "obligation": "SAMPLE: bond",
                                  "applicability": "Not verified"})  # fmt: skip
        assert r.status_code == 302
    req = ComplianceReq.objects.get(bid=bid, req_id="R-001")
    assert req.rfi_id == "RFI-001" and req.reviewer == team.lead
    assert _links(ComplianceReqItem, bid, req_id="R-001") == ["MP-0001", "MP-0003"]
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "compliance"]),
                      {"f_item_links": "0003"}).content.decode()  # fmt: skip
    assert "R-001" in page and "SAMPLE: bond" not in page

    # Exports: Word headers in Word order, item links joined, every row, logged.
    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(reverse("bid_grid_export", args=[bid.bid_id, "rfi"]))
    assert r["Content-Disposition"] == 'attachment; filename="SAMPLE-B19B-1_T8_rfi.csv"'
    lines = _csv(r)
    assert lines[0] == T8_HEADERS and len(lines) == 2
    assert lines[1][:10] == [
        "RFI-001",
        "Takeoff",
        "TO-7",
        "D-001",
        "",
        "SAMPLE: pipe size conflicts with schedule",
        "",
        "MP-0002; MP-0003",
        "",
        "Unknown",
    ]
    assert lines[1][15:] == ["2026-11-12", "A-001", "Answered"]
    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(reverse("bid_grid_export", args=[bid.bid_id, "compliance"]))
    lines = _csv(r)
    assert lines[0] == T1_HEADERS and [line[0] for line in lines[1:]] == ["R-001", "R-002"]
    r1 = dict(zip(T1_HEADERS, lines[1], strict=True))
    assert r1["Linked Item IDs"] == "MP-0001; MP-0003" and r1["Linked RFI ID"] == "RFI-001"
    assert r1["Cost Impact"] == "-300" and r1["Reviewer"] == team.lead.username
    assert r1["Business Unit (from company settings)"] == bid.business_unit_id
    r2 = dict(zip(T1_HEADERS, lines[2], strict=True))
    assert r2["Cost Impact"] == "Unknown" and r2["Linked Item IDs"] == ""
    for template in ("T8", "T1"):
        log = DownloadLog.objects.get(file_ref=f"grid:{template}:{bid.bid_id}")
        assert log.outcome == "Allowed"


def test_b19b_grid_refusals(team: Team) -> None:
    """Each refused value names its column; the Word T1 rules are shown per column."""
    bid = _bid(team, "SAMPLE-B19B-2")
    other = _bid(team, "SAMPLE-B19B-3")
    old, _ = _items(bid, team, "MP-0001", "MP-0002")
    supersede(old)
    _items(other, team, "MP-0009")
    _doc(other, "D-009", _file(other, "SAMPLE-o.pdf", team.estimator), team.estimator)
    outsider, _ = _account("b19b-outsider")
    t8, t1 = grids.GRIDS["rfi"], grids.GRIDS["compliance"]

    def refused(grid: grids.Grid, data: dict[str, Any]) -> dict[str, str]:
        with pytest.raises(grids.GridInputError) as exc:
            grids.save_row(grid, bid, team.estimator, {k: str(v) for k, v in data.items()})
        return exc.value.errors

    rfi = {"rfi_id": "RFI-1", "origin": "Estimating", "question": "SAMPLE?"}
    assert refused(t8, {**rfi, "question": ""}) == {"question": "required"}
    assert "origin" in refused(t8, {**rfi, "origin": "Purchasing"})
    assert "doc_id" in refused(t8, {**rfi, "doc_id": "D-009"})  # another bid's Doc ID
    assert refused(t8, {**rfi, "item_links": "MP-0002, MP-0009"}) == {
        "item_links": "no Item ID MP-0009 on this bid"
    }
    assert refused(t8, {**rfi, "item_links": "MP-0001"}) == {
        "item_links": "Item ID MP-0001 is superseded"
    }
    for amount in ("0", "0.00", "12.34567", "abc", "1e20"):
        assert "impact_price" in refused(t8, {**rfi, "impact_price": amount}), amount
    assert "owner" in refused(t8, {**rfi, "owner": outsider.pk})

    req = {"req_id": "R-1", "obligation": "SAMPLE", "applicability": "Not verified"}
    assert refused(t1, {**req, "applicability": "Inapplicable"}) == {
        "reviewer": "required when Applicability is Inapplicable",
        "review_date": "required when Applicability is Inapplicable",
        "rationale": "required when Applicability is Inapplicable",
    }
    assert set(refused(t1, {**req, "applicability": "Applicable",
                            "reviewer": team.lead.pk})) == {"review_date"}  # fmt: skip
    assert refused(t1, {**req, "due_date": "2026-12-01"}) == {
        "due_tz": "required when a due date is set"
    }
    assert "rfi_id" in refused(t1, {**req, "rfi_id": "RFI-404"})
    assert "business_unit" in refused(t1, {**req, "business_unit": "NOPE"})
    assert "responsible_role" in refused(t1, {**req, "responsible_role": "Estimator"})
    assert "information_category" in refused(t1, {**req, "information_category": "Secret"})
    assert not Rfi.objects.filter(bid=bid).exists()
    assert not ComplianceReq.objects.filter(bid=bid).exists()
    assert not RfiItem.objects.filter(bid=bid).exists()

    client = _client(team.estimator, team.estimator_secret)
    r = client.post(reverse("bid_grid_new", args=[bid.bid_id, "compliance"]),
                    {**req, "applicability": "Inapplicable"})  # fmt: skip
    assert r.status_code == 400 and "required when Applicability is Inapplicable" in (
        r.content.decode()
    )
    # An already linked item stays linked after it is superseded.
    grids.save_row(t8, bid, team.estimator, {**rfi, "item_links": "MP-0002"})
    supersede(Item.objects.get(bid=bid, item_id="MP-0002"))
    row = Rfi.objects.get(bid=bid, rfi_id="RFI-1")
    grids.save_row(t8, bid, team.estimator, {**rfi, "item_links": "MP-0002"}, row)
    assert _links(RfiItem, bid, rfi_id="RFI-1") == ["MP-0002"]


def test_b19b_database_rules(team: Team) -> None:
    """The 7.4c CHECKs and composite keys hold below the grid; rows are never deleted."""
    bid = _bid(team, "SAMPLE-B19B-4")
    other = _bid(team, "SAMPLE-B19B-5")
    _items(other, team, "MP-0009")
    _items(bid, team, "MP-0001")
    by = team.estimator
    rfi = Rfi(bid=bid, rfi_id="RFI-1", origin="Estimating", question="SAMPLE?", created_by=by)
    setattr(rfi, "impact_price", Tracked.unknown("SAMPLE"))  # noqa: B010
    rfi.save()
    rfi_bads: list[dict[str, Any]] = [
        {"origin": "Purchasing"},
        {"question": ""},
        {"doc_id": "D-404"},
        {"addendum_ref": "D-404"},
    ]
    for i, bad in enumerate(rfi_bads):
        with pytest.raises(IntegrityError), transaction.atomic():
            row = Rfi(bid=bid, rfi_id=f"RFI-X{i}", origin="Takeoff", question="SAMPLE?",
                      created_by=by)  # fmt: skip
            setattr(row, "impact_price", Tracked.unknown("SAMPLE"))  # noqa: B010
            for k, v in bad.items():
                setattr(row, k, v)
            row.save()
    link_bads = [("RFI-1", "MP-0009"), ("RFI-404", "MP-0001")]  # other bid's item; no RFI
    for rfi_id, item_id in link_bads:
        with pytest.raises(IntegrityError), transaction.atomic():
            RfiItem(bid=bid, rfi_id=rfi_id, item_id=item_id, created_by=by).save()
            connection.check_constraints()

    reviewed = {"reviewer": team.lead, "review_date": date(2026, 11, 20)}
    req_bads: list[dict[str, Any]] = [
        {"applicability": "Applicable"},  # no reviewer or review date
        {"applicability": "Inapplicable", **reviewed},  # no rationale
        {"applicability": "Maybe"},
        {"due_phase": "Later"},
        {"destination": "Email"},
        {"information_category": "Secret"},
        {"due_date": date(2026, 12, 1)},  # no time zone
        {"rfi_id": "RFI-404"},
        {"source_doc_id": "D-404"},
        {"obligation": ""},
        {"business_unit_id": "NOPE"},
    ]
    for i, bad in enumerate(req_bads):
        with pytest.raises(IntegrityError), transaction.atomic():
            req = ComplianceReq(bid=bid, req_id=f"R-X{i}", obligation="SAMPLE",
                                applicability="Not verified", created_by=by)  # fmt: skip
            setattr(req, "cost_impact", Tracked.unknown("SAMPLE"))  # noqa: B010
            for k, v in bad.items():
                setattr(req, k, v)
            req.save()
            connection.check_constraints()
    good = ComplianceReq(bid=bid, req_id="R-1", obligation="SAMPLE", applicability="Applicable",
                         rfi_id="RFI-1", created_by=by, **reviewed)  # fmt: skip
    setattr(good, "cost_impact", Tracked.unknown("SAMPLE"))  # noqa: B010
    good.save()
    for record in (good, rfi):
        with pytest.raises(BidDeleteRefused):
            record.delete()


@pytest.mark.parametrize("who", ["outsider", "admin", "signed_out"])
def test_b19b_only_the_bid_team_opens_grids(team: Team, who: str) -> None:
    bid = _bid(team, f"SAMPLE-B19B-{who}")
    if who == "signed_out":
        client = Client()
    else:
        role = Role.ADMINISTRATOR if who == "admin" else Role.USER
        user, secret = _account(f"b19b-{who}", role=role)
        client = _client(user, secret)
    for key in ("rfi", "compliance"):
        for name in ("bid_grid", "bid_grid_new", "bid_grid_export"):
            r = client.get(reverse(name, args=[bid.bid_id, key]))
            assert r.status_code == (302 if who == "signed_out" else 403)
    for template in ("T8", "T1"):
        assert DownloadLog.objects.get(file_ref=f"grid:{template}:{bid.bid_id}").outcome == (
            "Refused"
        )


def test_b19b_item_links_page_in_a_fixed_number_of_queries(team: Team) -> None:
    """11.6: the item links are fetched in one query per page, whatever the row count."""
    bid = _bid(team, "SAMPLE-B19B-6")
    _items(bid, team, *(f"MP-{n:04d}" for n in range(1, 6)))
    t8 = grids.GRIDS["rfi"]
    links = t8.column("item_links")
    assert links is not None

    def add(n: int, items: str) -> None:
        data = {"rfi_id": f"RFI-{n:02d}", "origin": "Takeoff", "question": "SAMPLE?",
                "item_links": items}  # fmt: skip
        grids.save_row(t8, bid, team.estimator, data)

    for n in range(1, 4):
        add(n, f"MP-000{n} MP-000{n + 1}")
    with CaptureQueriesContext(connection) as small:
        [grids.cell(r, links) for r in grids.page(t8, bid, {})]
    for n in range(4, 40):
        add(n, "MP-0005")
    with CaptureQueriesContext(connection) as large:
        cells = [grids.cell(r, links) for r in grids.page(t8, bid, {})]
    assert len(large.captured_queries) == len(small.captured_queries) <= 4
    assert cells[0] == "MP-0001; MP-0002" and cells[-1] == "MP-0005"
