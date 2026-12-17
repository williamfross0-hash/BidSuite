"""B53b2: 9.9 PO and subcontract change orders re-released through the 9.8 checklist, and
retainage held and released per subcontract as Tracked values. SAMPLE data only."""

from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401
from test_b52a_award import PKG
from test_b52b_release import today
from test_b53b_closeout import _evidence, _released

from app.purchasing import changeorders, closeout
from app.purchasing.changeorders import ChangeOrderRefused
from app.purchasing.changes import changes
from app.purchasing.closeout import CloseoutRefused
from app.purchasing.contracts import FlowdownApplies, PackageKind, RecipientType
from app.purchasing.flowdowns import add_flowdown, set_applies
from app.purchasing.models import (
    ChangeOrder,
    ChangeOrderRelease,
    PoPackage,
    ReceiptKind,
    Retainage,
    RetainageKind,
)
from app.rules.contracts import Marker
from app.rules.status import PoStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _money(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE, source_ref="SAMPLE pay application")


def test_b53b2_change_order_rerelease(team: Team) -> None:  # noqa: F811
    bid, releaser, item = _released(team, "SAMPLE-B53B2-CO")
    by = str(team.manager.pk)
    doc = _evidence(bid, team, "SAMPLE-change-order-1.pdf")

    with pytest.raises(ChangeOrderRefused, match="needs its reason"):
        changeorders.add_change_order(
            bid.bid_id,
            PKG,
            by=by,
            document_file_id=doc,
            reason=" ",
            value_change=_money("250.00"),
            company_initiated=True,
        )
    with pytest.raises(ChangeOrderRefused, match="current file of this bid"):
        changeorders.add_change_order(
            bid.bid_id,
            PKG,
            by=by,
            document_file_id="999999",
            reason="SAMPLE",
            value_change=_money("250.00"),
            company_initiated=True,
        )
    order = changeorders.add_change_order(
        bid.bid_id,
        PKG,
        by=by,
        document_file_id=doc,
        reason="SAMPLE added 2 EA valves",
        value_change=_money("250.00"),
        company_initiated=True,
    )
    assert (order.change_order_id, order.revision) == ("CO-0001", 1)
    value: Tracked = getattr(order, "value_change")  # noqa: B009
    assert value.value == Decimal("250.0000")
    assert PoPackage.objects.get(bid=bid, package_id=PKG).status == PoStatus.RELEASED.value
    assert [o.change_order_id for o in changeorders.open_change_orders(bid.bid_id, PKG)] == [
        "CO-0001"
    ]

    # The change shows on the Changes sheet (9.2b change_log rows).
    rows = [r for r in changes(bid.bid_id) if r.record_id == "Change order CO-0001"]
    assert ("reason", "SAMPLE added 2 EA valves") in {(r.field, r.new) for r in rows}
    assert {r.source for r in rows} == {"Change order"}

    # The revision adds a flowdown with no acceptance evidence: check 5 fails, G-15 refuses.
    fld = add_flowdown(bid.bid_id, PKG, "SAMPLE-CLAUSE-CO1", by=by,
                       recipient_type=RecipientType.SUBCONTRACTOR)  # fmt: skip
    set_applies(bid.bid_id, fld.flowdown_id, FlowdownApplies.YES, by=by,
                rationale="SAMPLE: applies to the change")  # fmt: skip
    issued = _evidence(bid, team, "SAMPLE-CO-1-issued.pdf")
    with pytest.raises(ChangeOrderRefused, match="gate G-15") as refused:
        changeorders.rerelease(bid.bid_id, "CO-0001", by=by, evidence_file_id=issued, today=today())
    assert len(refused.value.checks) == 1 and refused.value.checks[0].startswith("Check 5 ")
    assert not ChangeOrderRelease.objects.filter(bid=bid).exists()

    # Closeout also waits on the change order that is not re-released.
    closing = closeout.problems(bid.bid_id, PKG)
    assert "change order CO-0001 (revision 1) is not re-released" in closing

    with pytest.raises(ChangeOrderRefused, match="current file of this bid"):
        changeorders.rerelease(bid.bid_id, "CO-0001", by=by, evidence_file_id="999999",
                               today=today())  # fmt: skip
    set_applies(bid.bid_id, fld.flowdown_id, FlowdownApplies.YES, by=by,
                rationale="SAMPLE: applies",
                acceptance_evidence="SAMPLE-ACCEPTANCE-CO1")  # fmt: skip
    again = changeorders.rerelease(bid.bid_id, "CO-0001", by=by, evidence_file_id=issued,
                                   today=today())  # fmt: skip
    assert again.created_by_id == team.manager.pk
    assert changeorders.open_change_orders(bid.bid_id, PKG) == []
    assert not any("change order" in r for r in closeout.problems(bid.bid_id, PKG))
    with pytest.raises(ChangeOrderRefused, match="already re-released"):
        changeorders.rerelease(bid.bid_id, "CO-0001", by=by, evidence_file_id=issued,
                               today=today())  # fmt: skip

    # The re-releaser joins the releaser in the 9.8 receipt separation.
    with pytest.raises(CloseoutRefused, match="released a package cannot record receipt"):
        closeout.record_receipt(bid.bid_id, PKG, item, ReceiptKind.RECEIVING, by=by,
                                evidence_file_id=doc)  # fmt: skip
    assert releaser != by

    # A second change order is revision 2; an Unknown value change stays Unknown.
    second = changeorders.add_change_order(
        bid.bid_id,
        PKG,
        by=by,
        document_file_id=doc,
        reason="SAMPLE schedule change",
        value_change=Tracked.unknown("SAMPLE not priced yet"),
        company_initiated=True,
    )
    assert (second.change_order_id, second.revision) == ("CO-0002", 2)
    stored = ChangeOrder.objects.get(bid=bid, change_order_id="CO-0002")
    unknown: Tracked = getattr(stored, "value_change")  # noqa: B009
    assert (unknown.marker, unknown.value) == (Marker.UNKNOWN, None)


def test_b53b2_change_order_needs_released_package(team: Team) -> None:  # noqa: F811
    from test_b53a_release_plan import _ready

    bid, _by = _ready(team, "SAMPLE-B53B2-READY")
    doc = _evidence(bid, team, "SAMPLE-change-order.pdf")
    with pytest.raises(ChangeOrderRefused, match="records are kept while RELEASED"):
        changeorders.add_change_order(
            bid.bid_id,
            PKG,
            by=str(team.manager.pk),
            document_file_id=doc,
            reason="SAMPLE",
            value_change=_money("1.00"),
            company_initiated=True,
        )


def test_b53b2_retainage(team: Team) -> None:  # noqa: F811
    bid, _releaser, _item = _released(team, "SAMPLE-B53B2-RET")
    by = str(team.manager.pk)
    assert PoPackage.objects.get(bid=bid, package_id=PKG).kind == PackageKind.SUBCONTRACT.value

    empty = changeorders.retainage(bid.bid_id, PKG)
    assert (empty.balance.marker, empty.balance.value) == (Marker.NONE, Decimal(0))

    changeorders.add_retainage(bid.bid_id, PKG, RetainageKind.HELD, _money("100.00"), by=by)
    changeorders.add_retainage(bid.bid_id, PKG, RetainageKind.HELD, _money("50.00"), by=by)
    with pytest.raises(ChangeOrderRefused, match="would exceed held"):
        changeorders.add_retainage(bid.bid_id, PKG, RetainageKind.RELEASED, _money("150.01"),
                                   by=by)  # fmt: skip
    with pytest.raises(ChangeOrderRefused, match="cannot be negative"):
        changeorders.add_retainage(bid.bid_id, PKG, RetainageKind.HELD, _money("-1"), by=by)
    changeorders.add_retainage(bid.bid_id, PKG, RetainageKind.RELEASED, _money("120.00"), by=by,
                               note="SAMPLE partial release")  # fmt: skip
    state = changeorders.retainage(bid.bid_id, PKG)
    assert (state.held.known_subtotal, state.released.known_subtotal) == (
        Decimal("150.0000"),
        Decimal("120.0000"),
    )
    assert (state.balance.marker, state.balance.value) == (Marker.NONE, Decimal("30.0000"))
    with pytest.raises(ChangeOrderRefused, match="would exceed held"):
        changeorders.add_retainage(bid.bid_id, PKG, RetainageKind.RELEASED, _money("30.01"),
                                   by=by)  # fmt: skip

    # An Unknown held amount keeps the balance Unknown, never zero; the cap cannot be checked.
    changeorders.add_retainage(bid.bid_id, PKG, RetainageKind.HELD,
                               Tracked.unknown("SAMPLE pay app not received"), by=by)  # fmt: skip
    state = changeorders.retainage(bid.bid_id, PKG)
    assert (state.held.unknown_count, state.held.known_subtotal) == (1, Decimal("150.0000"))
    assert (state.balance.marker, state.balance.value) == (Marker.UNKNOWN, None)
    changeorders.add_retainage(bid.bid_id, PKG, RetainageKind.RELEASED, _money("40.00"), by=by)
    assert changeorders.retainage(bid.bid_id, PKG).balance.marker is Marker.UNKNOWN
    assert [r.retainage_id for r in Retainage.objects.filter(bid=bid).order_by("retainage_id")] == [
        "RET-0001",
        "RET-0002",
        "RET-0003",
        "RET-0004",
        "RET-0005",
    ]

    # Refused on a PO package (retainage is per subcontract).
    po = PoPackage.objects.create(bid=bid, package_id="PO-SAMPLE-PO", kind=PackageKind.PO.value,
                                  status=PoStatus.RELEASED.value,
                                  created_by=team.manager)  # fmt: skip
    with pytest.raises(ChangeOrderRefused, match="this package is a PO"):
        changeorders.add_retainage(bid.bid_id, po.package_id, RetainageKind.HELD,
                                   _money("10.00"), by=by)  # fmt: skip
    assert not Retainage.objects.filter(bid=bid, package_id=po.package_id).exists()
    assert {r.source for r in changes(bid.bid_id) if r.record_id.startswith("Retainage")} == {
        "Retainage"
    }


def test_b53b2_rerelease_file_must_be_of_bid(team: Team) -> None:  # noqa: F811
    bid, _releaser, _item = _released(team, "SAMPLE-B53B2-FILE")
    other, _o, _i = _released(team, "SAMPLE-B53B2-OTHER")
    by = str(team.manager.pk)
    doc = _evidence(bid, team, "SAMPLE-co.pdf")
    changeorders.add_change_order(
        bid.bid_id,
        PKG,
        by=by,
        document_file_id=doc,
        reason="SAMPLE",
        value_change=_money("5.00"),
        company_initiated=True,
    )
    foreign = str(_file(other, "SAMPLE-other-issued.pdf", team.manager).file_id)
    with pytest.raises(ChangeOrderRefused, match="current file of this bid"):
        changeorders.rerelease(bid.bid_id, "CO-0001", by=by, evidence_file_id=foreign,
                               today=today())  # fmt: skip
