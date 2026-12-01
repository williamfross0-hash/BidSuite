"""B24b: the T10 bid-form reconciliation grid (design 7.7, 7.4 bidform_line, 11.6 grids) and
the B23 Unit price feed (7.5). SAMPLE data only; no real bids, quantities or prices.

Done when: test_b24b_bidform_grid_edit_and_export (a T10 line is added and edited on the
grid, Unknown stays Unknown, the export has the Word T10 headers in order and is
download-logged, the bid page links the grid) and test_b24b_unit_price_from_t10_lines.

The SAMPLE bid is B24a's _bid_with_estimate: T5 bid item 0001 direct 5500, T6 indirect 500
and markup 1500 → selling price 7500.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b19a_grids import _csv
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b21b_risks import _risk
from test_b24_reconcile import _approval, _bid_with_estimate, _line

from app.core.models import DownloadLog
from app.estimating import grids, pricing, reconcile
from app.estimating.models import Bid, BidformLine, BidVersion, VersionReason
from app.estimating.reconcile import save_line, tracked
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]

T10_HEADERS = [
    "Bid Line", "Bid Item/CLIN", "Form (SF 1442/SF 1449/SF 18/AIA/Owner/Prime)",
    "Description", "Owner Quantity", "Unit", "Internal Quantity", "Quantity Variance",
    "Unit Price", "Extended Price", "Estimate Cost Rollup", "Allocated Indirects",
    "Allocated Markup", "Selling Price", "Rounding Rule", "Line Type (Base/Option/Alternate)",
    "Included in Evaluated Total (Y/N)", "Evaluated Amount", "Difference", "Explanation",
]  # fmt: skip  # Product 3 Word "T10. Bid-form reconciliation", word for word

GOOD = {
    "bid_item": "0001", "form": "SF 1442", "description": "SAMPLE piping, 3 EA",
    "owner_qty": "", "unit": "EA", "internal_qty": "2.5",
    "unit_rate_basis": "SellingPriceOverOwnerQty", "alloc_indirects": "500",
    "alloc_markup": "1500", "rounding_rule": "0.01", "line_type": "Base",
    "in_evaluated_total": "Y",
}  # fmt: skip


def _value(row: BidformLine, name: str) -> Decimal | None:
    return tracked(row, name).value


def _get(bid: Bid, bid_line: str) -> BidformLine:
    return BidformLine.objects.get(bid=bid, bid_line=bid_line)


def test_b24b_bidform_grid_edit_and_export(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """B24b Done when (grid part): add and edit T10 lines on the grid through save_line();
    Unknown stays Unknown (never 0); the export has the 20 Word T10 headers in order and is
    download-logged; the bid page links the grid."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid_with_estimate(team, "SAMPLE-B24B-1")
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert reverse("bid_grid", args=[bid.bid_id, "bidform"]) in page
    assert "Bid-form reconciliation" in page

    page = client.get(reverse("bid_grid", args=[bid.bid_id, "bidform"])).content.decode()
    places = [page.find(f">{h}</a>") for h in T10_HEADERS]
    assert -1 not in places and places == sorted(places)  # every Word header, in Word order
    new = reverse("bid_grid_new", args=[bid.bid_id, "bidform"])
    form = client.get(new).content.decode()
    assert "Unit-rate basis" in form and "Quantity variance risk (T9 Risk ID)" in form
    assert "formula, not typed" in form

    # Add: the owner quantity is left blank, so it and everything worked out from it are
    # Unknown, never 0. A typed formula cell is ignored (7.7 works it out).
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(new, {"bid_line": "0001", **GOOD, "extended": "1"})
        assert r.status_code == 302
        r = client.post(new, {"bid_line": "0002", "bid_item": "0009",
                              "unit_rate_basis": "LumpSumLine", "line_type": "Option",
                              "in_evaluated_total": "N",
                              "alloc_indirects": "Known zero: SAMPLE none",
                              "alloc_markup": "", "rounding_rule": ""})  # fmt: skip
        assert r.status_code == 302
    line = _get(bid, "0001")
    owner = tracked(line, "owner_qty")
    assert owner.value is None and owner.marker == Marker.UNKNOWN
    for name in ("unit_price", "extended", "qty_variance", "evaluated_amount", "difference"):
        assert tracked(line, name).marker == Marker.UNKNOWN, name
    assert _value(line, "cost_rollup") == Decimal("5500")
    assert _value(line, "selling_price") == Decimal("7500")
    assert line.form == "SF 1442" and line.in_evaluated_total is True
    assert line.version == bid.versions.order_by("-seq").first()
    lump = _get(bid, "0002")
    assert tracked(lump, "cost_rollup").marker == Marker.UNKNOWN  # no T5 line for 0009
    assert tracked(lump, "alloc_indirects").marker == Marker.KNOWN_ZERO
    assert tracked(lump, "evaluated_amount").marker == Marker.NOT_APPLICABLE

    # Edit: give the owner quantity; the worked-out columns follow (7.7 step 3).
    edit = reverse("bid_grid_row", args=[bid.bid_id, "bidform", "0001"])
    form = client.get(edit).content.decode()
    assert 'value="2.5"' in form and 'value="0.01"' in form
    _risk(bid, team, "RSK-001", description="SAMPLE: owner quantity short")
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(edit, {**GOOD, "owner_qty": "3", "qty_variance_risk_id": "RSK-001"})
        assert r.status_code == 302
    line = _get(bid, "0001")
    assert _value(line, "unit_price") == Decimal("2500")
    assert _value(line, "extended") == Decimal("7500")
    assert _value(line, "qty_variance") == Decimal("0.5")
    assert _value(line, "difference") == Decimal("0")
    assert line.qty_variance_risk_id == "RSK-001" and line.updated_by == team.estimator

    # The explanation comes only from the Pricing Approver's approval (7.7 step 5).
    reconcile.approve_difference(
        bid.bid_id, "0001", "BuyerRounding", "SAMPLE buyer rounds to the cent",
        _approval(team.pricing),
    )  # fmt: skip
    form = client.get(edit).content.decode()
    assert "BuyerRounding; approved by SAMPLE" in form
    assert 'name="explanation"' not in form  # never typed

    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(reverse("bid_grid_export", args=[bid.bid_id, "bidform"]))
    assert r["Content-Disposition"] == 'attachment; filename="SAMPLE-B24B-1_T10_bidform.csv"'
    rows = _csv(r)
    assert rows[0] == T10_HEADERS and [x[0] for x in rows[1:]] == ["0001", "0002"]
    r1 = dict(zip(T10_HEADERS, rows[1], strict=True))
    assert r1 == {
        "Bid Line": "0001",
        "Bid Item/CLIN": "0001",
        "Form (SF 1442/SF 1449/SF 18/AIA/Owner/Prime)": "SF 1442",
        "Description": "SAMPLE piping, 3 EA",
        "Owner Quantity": "3",
        "Unit": "EA",
        "Internal Quantity": "2.5",
        "Quantity Variance": "0.5",
        "Unit Price": "2500",
        "Extended Price": "7500",
        "Estimate Cost Rollup": "5500",
        "Allocated Indirects": "500",
        "Allocated Markup": "1500",
        "Selling Price": "7500",
        "Rounding Rule": "0.01",
        "Line Type (Base/Option/Alternate)": "Base",
        "Included in Evaluated Total (Y/N)": "Y",
        "Evaluated Amount": "7500",
        "Difference": "0",
        "Explanation": "SAMPLE buyer rounds to the cent",
    }
    r2 = dict(zip(T10_HEADERS, rows[2], strict=True))
    for header in ("Owner Quantity", "Allocated Markup", "Estimate Cost Rollup", "Selling Price"):
        assert r2[header] == "Unknown", header  # never 0
    assert r2["Included in Evaluated Total (Y/N)"] == "N"
    assert r2["Explanation"] == ""
    assert DownloadLog.objects.get(file_ref=f"grid:T10:{bid.bid_id}").outcome == "Allowed"


def test_b24b_grid_refusals_and_access(team: Team) -> None:
    """Refusals per column (a bare 0, an unknown T9 risk, the required choices) and access
    (an outsider and a signed-out visitor are refused; the refused export is logged)."""
    bid = _bid_with_estimate(team, "SAMPLE-B24B-2")
    t10 = grids.GRIDS["bidform"]

    def refused(data: dict[str, str]) -> dict[str, str]:
        with pytest.raises(grids.GridInputError) as exc:
            grids.save_row(t10, bid, team.estimator, data)
        return exc.value.errors

    good = {"bid_line": "0001", **GOOD}
    for name in ("unit_rate_basis", "line_type", "in_evaluated_total"):
        assert refused({**good, name: ""}) == {name: "required"}, name
    assert "alloc_markup" in refused({**good, "alloc_markup": "0"})  # never a bare 0
    assert "qty_variance_risk_id" in refused({**good, "qty_variance_risk_id": "RSK-404"})
    assert not BidformLine.objects.filter(bid=bid).exists()
    grids.save_row(t10, bid, team.estimator, good)
    assert refused(good) == {"bid_line": "0001 is already used on this bid"}

    outsider, secret = _account("b24b-outsider")
    for client in (Client(), _client(outsider, secret)):
        for name in ("bid_grid", "bid_grid_new", "bid_grid_export"):
            r = client.get(reverse(name, args=[bid.bid_id, "bidform"]))
            assert r.status_code in (302, 403), name
    logged = DownloadLog.objects.filter(file_ref=f"grid:T10:{bid.bid_id}")
    assert logged.exists() and set(logged.values_list("outcome", flat=True)) == {"Refused"}


def test_b24b_grid_shows_the_latest_version_only(team: Team) -> None:
    """7.4 version_id: the grid, like reconcile.lines(), reads the bid's latest version."""
    bid = _bid_with_estimate(team, "SAMPLE-B24B-3")
    t10 = grids.GRIDS["bidform"]
    grids.save_row(t10, bid, team.estimator, {"bid_line": "0001", **GOOD})
    first = bid.versions.get()
    BidVersion.objects.create(
        bid=bid, seq=2, parent_version=first, reason=VersionReason.BAFO.value,
        created_by=team.estimator,
    )  # fmt: skip
    assert list(grids.rows(t10, bid, {})) == []
    row = grids.save_row(t10, bid, team.estimator, {"bid_line": "0001", **GOOD})
    assert row.version.seq == 2 and BidformLine.objects.filter(bid=bid).count() == 2
    assert [r.version.seq for r in grids.rows(t10, bid, {})] == [2]


def test_b24b_unit_price_from_t10_lines(team: Team) -> None:
    """B24b Done when (pricing part): pricing.context_for(bid) feeds the T10 lines and the
    buyer's rounding step, and the B23 Unit price strategy prices the bid from them."""
    bid = _bid_with_estimate(team, "SAMPLE-B24B-4")
    routing = bid.routing
    routing.q4_payment = "Unit price"
    routing.save()
    bid.refresh_from_db()
    c = pricing.context_for(bid)
    assert c.payment_type == "Unit price" and c.bidform_lines == () and c.rounding is None
    res, findings = pricing.price_bid(c)
    assert res.price.marker == Marker.UNKNOWN  # no lines: Unknown, never 0
    assert "No bid lines with owner quantities" in [f.message for f in findings]

    save_line(bid, "0001", _line("3", "2.5"), by=team.estimator)
    c = pricing.context_for(bid)
    assert c.rounding == Decimal("0.01")
    (fed,) = c.bidform_lines
    assert (fed.line_id, fed.selling_price.value) == ("0001", Decimal("7500"))
    assert (fed.owner_qty.value, fed.internal_qty.value) == (Decimal("3"), Decimal("2.5"))
    res, findings = pricing.price_bid(c)
    assert res.price.value == Decimal("7500")
    assert res.price.value == reconcile.reconcile(bid).bid_lines.value  # same as 7.7 lines
    assert res.lines[0].unit_rate.value == Decimal("2500")
    assert any("0001" in f.message for f in findings)  # owner vs internal variance: risk

    # No buyer quantity: the internal quantity is the basis (7.7 step 3).
    save_line(
        bid, "0001",
        _line("3", "2.5", unit_rate_basis="SellingPriceOverInternalQty"), by=team.estimator,
    )  # fmt: skip
    (fed,) = pricing.context_for(bid).bidform_lines
    assert fed.owner_qty.value == Decimal("2.5")
    res, _ = pricing.price_bid(pricing.context_for(bid))
    assert res.price.value == reconcile.reconcile(bid).bid_lines.value == Decimal("7500")

    # Lines with different rounding rules: the bid's step is Unknown and the price holds.
    save_line(bid, "0002", _line("1", "1", bid_item="0009", rounding_rule="1"),
              by=team.estimator)  # fmt: skip
    c = pricing.context_for(bid)
    assert c.rounding is None
    res, findings = pricing.price_bid(c)
    assert res.price.marker == Marker.UNKNOWN
    assert "Buyer rounding rule not stated" in [f.message for f in findings]
