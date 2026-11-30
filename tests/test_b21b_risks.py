"""B21b: the T9 risk log on the B19a grid engine (design 7.4c T9, 6.2 item references,
5.1 Unknown never 0, 11.6 grids). SAMPLE data only.

Done when: T9 risk rows (the 14 Product 3 Word T9 columns in order, Affected Item IDs
through the risk_item link table, Treatment and Material lists, Unknown exposures never 0)
are added, edited and exported on the grid: test_b21b_risk_log_edit_and_export.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.urls import reverse
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b19a_grids import _csv
from test_b19b_grids import _items, _links

from app.core.contracts import Role
from app.core.models import ChangeLog, DownloadLog
from app.estimating import grids, revision
from app.estimating.models import Bid, BidDeleteRefused, Risk, RiskItem
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]

# Product 3 Word "T9. Risk log", word for word, in Word order (Appendix B Q24).
T9_HEADERS = [
    "Risk ID", "Description", "Category", "Affected Item IDs/Work Package", "Low Exposure",
    "Most Likely Exposure", "High Exposure",
    "Treatment (Price/Contingency/Exclude/Qualify/Accept)", "Carried Amount", "Basis",
    "Owner", "Approver", "Material (Y/N/Unknown)", "Status",
]  # fmt: skip
TRACKED = ("low", "likely", "high", "carried")


@pytest.fixture
def team() -> Team:
    return Team()


def _tracked(row: Risk, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _risk(bid: Bid, team: Team, risk_id: str, **values: Any) -> Risk:
    row = Risk(bid=bid, risk_id=risk_id, description="SAMPLE risk", basis="SAMPLE basis",
               owner=team.lead, created_by=team.estimator)  # fmt: skip
    for name in TRACKED:
        setattr(row, name, Tracked.unknown("SAMPLE"))
    for k, v in values.items():
        setattr(row, k, v)
    row.save()
    return row


def test_b21b_risk_log_edit_and_export(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """B21b Done when: T9 rows are added and edited on the grid with their Affected Item
    IDs (risk_item) and work package, the Treatment and Material lists, and Unknown
    exposures that stay Unknown (never 0); the export has the 14 Word headers in order."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B21B-1")
    _items(bid, team, "MP-0001", "MP-0002", "MP-0003")
    client = _client(team.estimator, team.estimator_secret)
    assert "Risk log" in client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()

    page = client.get(reverse("bid_grid", args=[bid.bid_id, "risks"])).content.decode()
    shown = [h for h in T9_HEADERS if f">{h}</a>" in page]
    assert shown == T9_HEADERS  # every Word header is a grid column
    new = reverse("bid_grid_new", args=[bid.bid_id, "risks"])
    form = client.get(new).content.decode()
    assert '<option value="Unknown" selected>' in form  # Material defaults to Unknown
    assert "Work Package" in form
    for treatment in ("Price", "Contingency", "Exclude", "Qualify", "Accept"):
        assert f'<option value="{treatment}"' in form

    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(new, {"risk_id": "RSK-001",
                              "description": "SAMPLE: dewatering may be needed",
                              "category": "Site", "item_links": "MP-0002, MP-0001",
                              "work_package": "SAMPLE Package A", "low": "1000",
                              "likely": "", "high": "8000.25", "treatment": "Contingency",
                              "carried": "4000", "basis": "SAMPLE: judgment from boring logs",
                              "owner": team.lead.pk, "material": "Unknown",
                              "status": "Open"})  # fmt: skip
        assert r.status_code == 302
        assert r["Location"] == reverse("bid_grid", args=[bid.bid_id, "risks"])
        r = client.post(new, {"risk_id": "RSK-002", "description": "SAMPLE: crane access",
                              "basis": "SAMPLE: site walk", "owner": team.estimator.pk,
                              "material": "N"})  # fmt: skip
        assert r.status_code == 302
    risk = Risk.objects.get(bid=bid, risk_id="RSK-001")
    assert _links(RiskItem, bid, risk_id="RSK-001") == ["MP-0001", "MP-0002"]
    assert _tracked(risk, "low").value == Decimal("1000")
    likely = _tracked(risk, "likely")
    assert likely.value is None and likely.marker == Marker.UNKNOWN  # Unknown, never 0
    assert risk.version == bid.versions.order_by("-seq").first() and risk.version is not None
    assert risk.treatment == "Contingency" and risk.material == "Unknown"
    assert revision.bid_of(risk) == bid.bid_id
    other = Risk.objects.get(bid=bid, risk_id="RSK-002")
    assert all(_tracked(other, n).marker == Marker.UNKNOWN for n in TRACKED)
    assert other.treatment == ""

    # Edit: different items, Exclude with a Known zero carried, approver, Material Y.
    edit = reverse("bid_grid_row", args=[bid.bid_id, "risks", "RSK-001"])
    form = client.get(edit).content.decode()
    assert 'value="MP-0001; MP-0002"' in form and 'value="SAMPLE Package A"' in form
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(edit, {"description": "SAMPLE: dewatering may be needed",
                               "category": "Site", "item_links": "MP-0003 MP-0002",
                               "work_package": "", "low": "1000", "likely": "2500",
                               "high": "8000.25", "treatment": "Exclude",
                               "carried": "Known zero: SAMPLE excluded in the offer",
                               "basis": "SAMPLE: judgment from boring logs",
                               "owner": team.lead.pk, "approver": team.estimator.pk,
                               "material": "Y", "status": "Closed"})  # fmt: skip
        assert r.status_code == 302
    risk = Risk.objects.get(bid=bid, risk_id="RSK-001")
    carried = _tracked(risk, "carried")
    assert carried.value == 0 and carried.marker == Marker.KNOWN_ZERO and carried.reason
    assert risk.approver == team.estimator and risk.updated_by == team.estimator
    assert _links(RiskItem, bid, risk_id="RSK-001") == ["MP-0002", "MP-0003"]
    assert ChangeLog.objects.filter(bid_id=str(bid.bid_id), record_type="estimating.Risk",
                                    field="treatment", new="Exclude").exists()  # fmt: skip
    assert ChangeLog.objects.filter(bid_id=str(bid.bid_id), record_type="estimating.RiskItem",
                                    field="(deleted)",
                                    old__endswith="item link MP-0001").exists()  # fmt: skip
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "risks"]),
                      {"f_item_links": "0003"}).content.decode()  # fmt: skip
    assert "RSK-001" in page and "RSK-002" not in page
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "risks"]),
                      {"f_treatment": "Exclude", "sort": "-likely"}).content.decode()  # fmt: skip
    assert "RSK-001" in page and "RSK-002" not in page

    # Export: the 14 Word headers in order, every row, Unknown written as Unknown.
    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(reverse("bid_grid_export", args=[bid.bid_id, "risks"]))
    assert r["Content-Disposition"] == 'attachment; filename="SAMPLE-B21B-1_T9_risks.csv"'
    lines = _csv(r)
    assert lines[0] == T9_HEADERS and [line[0] for line in lines[1:]] == ["RSK-001", "RSK-002"]
    r1 = dict(zip(T9_HEADERS, lines[1], strict=True))
    assert r1 == {
        "Risk ID": "RSK-001",
        "Description": "SAMPLE: dewatering may be needed",
        "Category": "Site",
        "Affected Item IDs/Work Package": "MP-0002; MP-0003",
        "Low Exposure": "1000",
        "Most Likely Exposure": "2500",
        "High Exposure": "8000.25",
        "Treatment (Price/Contingency/Exclude/Qualify/Accept)": "Exclude",
        "Carried Amount": "0 (Known zero)",
        "Basis": "SAMPLE: judgment from boring logs",
        "Owner": team.lead.username,
        "Approver": team.estimator.username,
        "Material (Y/N/Unknown)": "Y",
        "Status": "Closed",
    }
    r2 = dict(zip(T9_HEADERS, lines[2], strict=True))
    for header in ("Low Exposure", "Most Likely Exposure", "High Exposure", "Carried Amount"):
        assert r2[header] == "Unknown"  # never 0
    assert r2["Material (Y/N/Unknown)"] == "N" and r2["Affected Item IDs/Work Package"] == ""
    assert DownloadLog.objects.get(file_ref=f"grid:T9:{bid.bid_id}").outcome == "Allowed"


def test_b21b_work_package_shown_with_items(team: Team) -> None:
    """7.4c T9 column 4 is risk_item + work_package: both are shown in the one cell."""
    bid = _bid(team, "SAMPLE-B21B-2")
    _items(bid, team, "MP-0001")
    t9 = grids.GRIDS["risks"]
    base = {"description": "SAMPLE", "basis": "SAMPLE", "owner": str(team.lead.pk),
            "material": "Unknown"}  # fmt: skip
    for risk_id, extra in (
        ("R-1", {"item_links": "MP-0001", "work_package": "SAMPLE Pkg"}),
        ("R-2", {"work_package": "SAMPLE Pkg only"}),
    ):
        grids.save_row(t9, bid, team.estimator, {"risk_id": risk_id, **base, **extra})
    column = t9.column("item_links")
    assert column is not None
    cells = {r.risk_id: grids.cell(r, column) for r in grids.rows(t9, bid, {})}
    assert cells == {
        "R-1": "MP-0001 / Work package: SAMPLE Pkg",
        "R-2": "Work package: SAMPLE Pkg only",
    }
    assert grids.raw(Risk.objects.get(bid=bid, risk_id="R-1"), column) == "MP-0001"


def test_b21b_grid_refusals(team: Team) -> None:
    """Each refused value names its column; nothing is written."""
    bid = _bid(team, "SAMPLE-B21B-3")
    other = _bid(team, "SAMPLE-B21B-4")
    _items(other, team, "MP-0009")
    outsider, _ = _account("b21b-outsider")
    t9 = grids.GRIDS["risks"]
    good = {"risk_id": "R-1", "description": "SAMPLE", "basis": "SAMPLE",
            "owner": str(team.lead.pk), "material": "Unknown"}  # fmt: skip

    def refused(data: dict[str, Any]) -> dict[str, str]:
        with pytest.raises(grids.GridInputError) as exc:
            grids.save_row(t9, bid, team.estimator, {k: str(v) for k, v in data.items()})
        return exc.value.errors

    for name in ("description", "basis", "owner", "material"):
        assert refused({**good, name: ""}) == {name: "required"}, name
    assert "treatment" in refused({**good, "treatment": "Transfer"})
    assert "material" in refused({**good, "material": "Maybe"})
    assert "owner" in refused({**good, "owner": outsider.pk})
    assert "approver" in refused({**good, "approver": outsider.pk})
    assert refused({**good, "item_links": "MP-0009"}) == {
        "item_links": "no Item ID MP-0009 on this bid"
    }
    for name in TRACKED:
        for bad in ("0", "0.00", "12.34567", "abc", "Known zero:", "Not applicable:"):
            assert name in refused({**good, name: bad}), (name, bad)
    assert not Risk.objects.filter(bid=bid).exists()
    assert not RiskItem.objects.filter(bid=bid).exists()

    client = _client(team.estimator, team.estimator_secret)
    r = client.post(reverse("bid_grid_new", args=[bid.bid_id, "risks"]), {**good, "low": "0"})
    assert r.status_code == 400 and "Known zero" in r.content.decode()


def test_b21b_database_rules(team: Team) -> None:
    """The 7.4c T9 CHECKs and composite keys hold below the grid; rows are never deleted."""
    bid = _bid(team, "SAMPLE-B21B-5")
    other = _bid(team, "SAMPLE-B21B-6")
    _items(other, team, "MP-0009")
    _items(bid, team, "MP-0001")
    risk = _risk(bid, team, "R-1")
    assert risk.material == "Unknown"  # 7.4c DEFAULT 'Unknown'
    bads: list[dict[str, Any]] = [
        {"description": ""},
        {"basis": ""},
        {"treatment": "Transfer"},
        {"material": "Maybe"},
        {"owner": None},
    ]
    for i, bad in enumerate(bads):
        with pytest.raises(IntegrityError), transaction.atomic():
            _risk(bid, team, f"R-X{i}", **bad)
    with pytest.raises(IntegrityError), transaction.atomic():
        _risk(bid, team, "")  # Risk ID filled
    for risk_id, item_id in (("R-1", "MP-0009"), ("R-404", "MP-0001")):
        with pytest.raises(IntegrityError), transaction.atomic():
            RiskItem(bid=bid, risk_id=risk_id, item_id=item_id, created_by=team.estimator).save()
            connection.check_constraints()
    with pytest.raises(IntegrityError), transaction.atomic():
        twin = Risk(bid=bid, risk_id="R-1", description="SAMPLE", basis="SAMPLE",
                    owner=team.lead, created_by=team.estimator)  # fmt: skip
        for name in TRACKED:
            setattr(twin, name, Tracked.unknown("SAMPLE"))
        twin.save(force_insert=True)  # (bid_id, risk_id) is the key
    assert _risk(other, team, "R-1").bid == other  # the same Risk ID on another bid
    with pytest.raises(BidDeleteRefused):
        risk.delete()


@pytest.mark.parametrize("who", ["outsider", "admin", "signed_out"])
def test_b21b_only_the_bid_team_opens_the_risk_log(team: Team, who: str) -> None:
    bid = _bid(team, f"SAMPLE-B21B-{who}")
    if who == "signed_out":
        client = Client()
    else:
        role = Role.ADMINISTRATOR if who == "admin" else Role.USER
        user, secret = _account(f"b21b-{who}", role=role)
        client = _client(user, secret)
    for name in ("bid_grid", "bid_grid_new", "bid_grid_export"):
        r = client.get(reverse(name, args=[bid.bid_id, "risks"]))
        assert r.status_code == (302 if who == "signed_out" else 403)
    assert DownloadLog.objects.get(file_ref=f"grid:T9:{bid.bid_id}").outcome == "Refused"
