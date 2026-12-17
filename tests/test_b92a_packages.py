"""B92a: packages made at Initial Build from the awarded scope (9.1, 7.4f F-12, AT-SC7), a
person's package and items on the Packages page, and SVC- service lines carried into
Purchasing (7.11). SAMPLE data only."""

from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b20a_estimate import team as team  # noqa: PLC0414
from test_b42a_purchasing import _takeoff
from test_b49c_handoff import _accepted

from app.core.items import create_item
from app.core.models import ItemOrigin
from app.estimating import scope
from app.purchasing.initialbuild import start_purchasing
from app.purchasing.models import PoPackage, PurchasingItem
from app.purchasing.packages import PackageRefused, add_package, put_in_package
from app.rules.contracts import Marker
from app.rules.status import PoStatus
from app.rules.tracked import Tracked
from app.servicequote.models import ServiceLine

TRACKED = ("test_pressure", "labor_hours", "labor_rate", "labor_cost", "clean_room_cost",
           "consumables_cost", "lab_cost", "packaging_cost", "documentation_cost",
           "mobilization_cost", "crew_days", "equipment_cost")  # fmt: skip

pytestmark = pytest.mark.django_db


def test_at_sc7_carried_to_purchasing(team: Team) -> None:
    bid, _version = _accepted(team, "SAMPLE-B92A-SC7")
    line = _takeoff(bid, team)
    scope.add_package(bid, "TP-SAMPLE-1", "SAMPLE valve sub", by=team.estimator,
                      performer="Subcontract")  # fmt: skip
    scope.assign(bid, line.item_id, "Subcontract", by=team.estimator, package_id="TP-SAMPLE-1")
    svc = "SVC-SAMPLE-0001"
    create_item(bid_id=bid.bid_id, item_id=svc, origin=ItemOrigin.SVC, description="SAMPLE",
                current_rev="A", created_by=team.estimator)  # fmt: skip
    service = ServiceLine(bid=bid, item_id=svc, part="SAMPLE tube", part_number="T-1",
                          created_by=team.estimator)  # fmt: skip
    for name in TRACKED:
        setattr(service, name, Tracked.unknown("SAMPLE not priced"))
    setattr(service, "quantity", Tracked(Decimal("3"), Marker.NONE, source_ref="SAMPLE"))  # noqa: B010
    setattr(service, "line_total", Tracked(Decimal("90.00"), Marker.NONE, source_ref="SAMPLE"))  # noqa: B010
    service.save()

    start_purchasing(bid.bid_id, by=str(team.estimator.pk))

    row = PurchasingItem.objects.get(bid=bid, item_id=line.item_id)
    assert (row.responsibility, row.package_id) == ("Subcontractor", "TP-SAMPLE-1")
    package = PoPackage.objects.get(bid=bid, package_id="TP-SAMPLE-1")
    assert (package.kind, package.title, package.status) == (
        "Subcontract",
        "SAMPLE valve sub",
        PoStatus.HOLD.value,
    )
    carried = PurchasingItem.objects.get(bid=bid, item_id=svc)
    assert carried.description == "SAMPLE tube T-1"
    assert getattr(carried, "documented_qty").value == Decimal("3")  # noqa: B009
    total = getattr(carried, "basis_amount")  # noqa: B009
    assert total.value == Decimal("90.00") and "Service quote T5-S" in total.source_ref
    assert carried.responsibility is None and carried.package_id is None  # no assignment


def test_person_adds_package_and_items(team: Team) -> None:
    bid, _version = _accepted(team, "SAMPLE-B92A-ADD")
    line = _takeoff(bid, team)
    by = str(team.estimator.pk)
    start_purchasing(bid.bid_id, by=by)
    estimator = _client(team.estimator, team.estimator_secret)
    listing = reverse("bid_packages", args=[bid.bid_id])
    assert "Add package" in estimator.get(listing).content.decode()
    response = estimator.post(listing, {"package_id": "PO-SAMPLE-1", "kind": "PO",
                                        "title": "SAMPLE valves"})  # fmt: skip
    url = reverse("bid_package", args=[bid.bid_id, "PO-SAMPLE-1"])
    assert response.status_code == 302 and response["Location"] == url
    again = estimator.post(listing, {"package_id": "PO-SAMPLE-1", "kind": "PO"})
    assert again.status_code == 400 and "already a package" in again.content.decode()
    assert estimator.post(listing, {"package_id": "X", "kind": "Lease"}).status_code == 400
    html = estimator.get(url).content.decode()
    assert f'<option value="{line.item_id}">' in html
    assert estimator.post(url, {"action": "item", "item_id": line.item_id}).status_code == 302
    assert PurchasingItem.objects.get(bid=bid, item_id=line.item_id).package_id == "PO-SAMPLE-1"
    add_package(bid.bid_id, "SUB-SAMPLE-1", "Subcontract", by=by)
    PoPackage.objects.filter(bid=bid, package_id="PO-SAMPLE-1").update(
        status=PoStatus.RELEASED.value
    )
    with pytest.raises(PackageRefused, match="not on hold"):
        put_in_package(bid.bid_id, line.item_id, "SUB-SAMPLE-1", by=by)
    with pytest.raises(PackageRefused, match="not a package"):
        put_in_package(bid.bid_id, line.item_id, "NOPE", by=by)
