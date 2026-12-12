"""B42a: Purchasing records and Initial Build mapping (design 9.1, 9.2, 9.2a, 9.2b).

Done when (B42a part): takeoff and estimate are carried into Purchasing by Item ID
(test_b42a_takeoff_and_estimate_carried_by_item_id). AT-A2 is finished in B42b (screens).
SAMPLE data only.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from test_b18a_steps import Team, _bid
from test_b20a_estimate import _calc, _item, _t, team  # noqa: F401

from app.core.items import supersede
from app.core.models import Item, ItemOrigin
from app.estimating.contracts import BidType
from app.estimating.estimate import save_line as save_estimate
from app.estimating.models import AwardSetup, Bid, BidDeleteRefused, BidVersion, EstimateLine
from app.purchasing.contracts import (
    DEFAULT_SEARCH_MODE,
    PurchasingMode,
    PurchasingStartRefused,
    QuantityBasis,
    Responsibility,
)
from app.purchasing.initialbuild import map_items, start_purchasing
from app.purchasing.models import PoPackage, PurchasingItem, PurchasingWorkbook
from app.rules.contracts import Marker
from app.rules.status import BidStatus, PoStatus
from app.rules.tracked import Tracked, TrackedDate
from app.takeoff.detail import save_line as save_takeoff
from app.takeoff.models import DetailLine

pytestmark = pytest.mark.django_db


def _awarded(bid: Bid) -> Bid:
    """AWARDED with an accepted SAMPLE award setup (G-14; the setup rules are B49a's)."""
    bid.status = BidStatus.AWARDED.value  # the 5.3 award itself is B25a's (tested there)
    bid.save()
    version = BidVersion.objects.filter(bid=bid).order_by("-seq").first()
    assert version is not None
    now, by = timezone.now(), bid.created_by
    setup = AwardSetup(bid=bid, version=version, award_doc_id="SAMPLE-AWARD", created_by=by,
                       terms_accepted_by=by, terms_accepted_at=now, accepted_by=by,
                       accepted_at=now)  # fmt: skip
    for name in ("notice_to_proceed", "contract_start", "contract_completion"):
        setattr(setup, name, TrackedDate.unknown("SAMPLE"))
    setattr(setup, "ld_rate", Tracked.unknown("SAMPLE"))  # noqa: B010
    setup.save()
    return bid


def _takeoff(bid: Bid, people: Team, qty: str = "4") -> DetailLine:
    """A SAMPLE Counted 4 EA valve line, waste 5 % (Quantity with Waste 4.2)."""
    return save_takeoff(
        bid,
        package="MP",
        description="SAMPLE 2 in ball valve",
        method="Counted",
        unit="EA",
        raw_quantity=_t(qty, src="SAMPLE sheet M-101"),
        confidence="High",
        by=people.estimator,
        waste=_t("0.05"),
        texts={"revision": "A", "sheet_ref": "M-101", "detail": "3", "location": "SAMPLE L1"},
    )


def _row(bid: Bid, item_id: str) -> PurchasingItem:
    return PurchasingItem.objects.get(bid=bid, item_id=item_id)


def _v(row: PurchasingItem | EstimateLine, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def test_b42a_takeoff_and_estimate_carried_by_item_id(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B42A-1")
    line = _takeoff(bid, team)
    both = save_estimate(bid, line.item_id, _calc(), by=team.estimator)
    _item(bid, team, "MP-EST-0001")
    est_only = save_estimate(bid, "MP-EST-0001", _calc("30"), by=team.estimator)
    _item(bid, team, "MP-EST-0002")  # an item with no takeoff or estimate line
    old = _item(bid, team, "MP-EST-0003")
    save_estimate(bid, "MP-EST-0003", _calc(), by=team.estimator)
    supersede(old)
    _awarded(bid)

    result = start_purchasing(bid.bid_id, by=str(team.estimator.pk))

    assert [m.item_id for m in result.added] == sorted([line.item_id, "MP-EST-0001"])
    assert result.mode is PurchasingMode.INITIAL_BUILD and result.already_mapped == ()
    rows = PurchasingItem.objects.filter(bid=bid)
    assert {r.item_id for r in rows} == {line.item_id, "MP-EST-0001"}  # same Item IDs (6.2)

    tk = _row(bid, line.item_id)
    assert tk.item == Item.objects.get(bid=bid, item_id=line.item_id)  # composite reference
    assert (tk.description, tk.takeoff_rev, tk.trade) == ("SAMPLE 2 in ball valve", "A", "MP")
    assert (tk.sheet_detail, tk.location) == ("M-101 / 3", "SAMPLE L1")
    qty = _v(tk, "documented_qty")
    assert (qty.value, qty.marker, tk.base_unit) == (Decimal("4.2"), Marker.NONE, "EA")
    assert qty.source_ref == f"Takeoff Detail S, Item ID {line.item_id}"
    assert (tk.quantity_basis, tk.confidence) == (QuantityBasis.COUNTED.value, "High")
    amount, direct = _v(tk, "basis_amount"), _v(both, "direct_cost")
    assert (amount.value, amount.marker) == (direct.value, direct.marker)
    assert amount.value is not None and amount.value > 0

    est = _row(bid, "MP-EST-0001")
    eq = _v(est, "documented_qty")
    assert (eq.value, est.base_unit, est.quantity_basis) == (Decimal(30), "LF", None)
    assert _v(est, "basis_amount").value == _v(est_only, "direct_cost").value
    for row in rows:  # nothing is invented: the rest stays Unknown, status HOLD (5.3)
        assert _v(row, "override_qty").marker is Marker.UNKNOWN
        assert (row.purchase_status, row.active, row.hold) == (PoStatus.HOLD.value, True, False)
        assert row.responsibility is None and row.package_id is None


def test_b42a_purchasing_starts_on_every_award(team: Team) -> None:  # noqa: F811
    """9.1: Purchasing applies to every award; a Commercial award starts it (first half of
    AT-A2; the federal-only screens are B42b). Not before the award, not for outsiders."""
    bid = _bid(team, "SAMPLE-B42A-2")
    assert bid.bid_type == BidType.COMMERCIAL.value
    _takeoff(bid, team)
    with pytest.raises(PurchasingStartRefused, match="once the bid is awarded"):
        start_purchasing(bid.bid_id, by=str(team.estimator.pk))
    with pytest.raises(PurchasingStartRefused, match="not been started"):
        map_items(bid.bid_id, by=str(team.estimator.pk))
    _awarded(bid)
    with pytest.raises(PurchasingStartRefused, match="creator or team"):
        start_purchasing(bid.bid_id, by=str(team.admin.pk))
    assert not PurchasingWorkbook.objects.filter(bid=bid).exists()

    result = start_purchasing(bid.bid_id, by=str(team.lead.pk))
    assert result.bid_type is BidType.COMMERCIAL and len(result.added) == 1
    wb = PurchasingWorkbook.objects.get(bid=bid)
    assert (wb.mode, wb.search_mode, wb.bid_type) == (
        PurchasingMode.INITIAL_BUILD.value,
        DEFAULT_SEARCH_MODE.value,
        BidType.COMMERCIAL.value,
    )


def test_b42a_rerun_adds_only_new_items_and_keeps_edits(team: Team) -> None:  # noqa: F811
    bid = _awarded(_bid(team, "SAMPLE-B42A-3"))
    first = _takeoff(bid, team)
    start_purchasing(bid.bid_id, by=str(team.estimator.pk))
    row = _row(bid, first.item_id)
    setattr(row, "override_qty", _t("6", src="SAMPLE buyer count"))  # noqa: B010
    row.override_reason = "SAMPLE spares by owner request"
    row.save()

    second = _takeoff(bid, team, "2")
    again = map_items(bid.bid_id, by=str(team.estimator.pk))
    assert [m.item_id for m in again.added] == [second.item_id]
    assert again.already_mapped == (first.item_id,)
    kept = _row(bid, first.item_id)
    assert _v(kept, "override_qty").value == Decimal(6)  # never overwritten (§13)
    assert _v(kept, "documented_qty").value == Decimal("4.2")  # kept separate (9.2a)
    assert start_purchasing(bid.bid_id, by=str(team.estimator.pk)).added == ()
    assert PurchasingWorkbook.objects.filter(bid=bid).count() == 1


def test_b42a_keys_stay_within_the_bid(team: Team) -> None:  # noqa: F811
    """9.2b: every reference carries bid_id; Subcontractor items need their package;
    records are never deleted."""
    bid = _awarded(_bid(team, "SAMPLE-B42A-4"))
    other = _bid(team, "SAMPLE-B42A-5")
    _item(other, team, "MP-EST-0009")
    line = _takeoff(bid, team)
    start_purchasing(bid.bid_id, by=str(team.estimator.pk))
    pkg = PoPackage.objects.create(
        bid=bid, package_id="SUB-01", kind="Subcontract", created_by=team.estimator
    )
    assert pkg.status == PoStatus.HOLD.value

    def refused(**values: object) -> None:
        row = PurchasingItem(bid=bid, item_id="MP-EST-0009", description="SAMPLE",
                             created_by=team.estimator)  # fmt: skip
        for name in ("documented_qty", "allowance_qty", "committed_qty", "override_qty",
                     "basis_amount"):  # fmt: skip
            setattr(row, name, Tracked.unknown("SAMPLE"))
        for k, v in values.items():
            setattr(row, k, v)
        with pytest.raises(IntegrityError), transaction.atomic():
            row.save(force_insert=True)

    refused()  # another bid's item
    _item(bid, team, "MP-EST-0009", ItemOrigin.EST)
    refused(package_id="SUB-99")  # no such package on this bid
    refused(responsibility=Responsibility.SUBCONTRACTOR.value)  # §2A: no package
    refused(responsibility="Vendor")  # not a 9.2a responsibility
    refused(estimate_level_id="LVL-SAMPLE")  # no such T7 level on this bid

    row = _row(bid, line.item_id)
    row.responsibility = Responsibility.SUBCONTRACTOR.value
    row.package_id = "SUB-01"
    row.save()
    assert _row(bid, line.item_id).package == pkg
    with pytest.raises(BidDeleteRefused):
        row.delete()
    with pytest.raises(BidDeleteRefused):
        pkg.delete()
