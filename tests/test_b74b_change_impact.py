"""Block B74b: AI task EST-17 Change impact and the contract-change release rule (design
7.13, 7.8, 9.9, 9.1, 9.8, 10.2a). Done when: AT-CC2 (test_at_cc2_*); the B74a tests still
pass. SAMPLE data only; no real AI service."""

import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b20a_estimate import team as team  # noqa: PLC0414
from test_b26a_workbook import _req
from test_b27a_gateway import Gate, _connector
from test_b52a_award import PKG
from test_b52b_release import today
from test_b53b_closeout import _evidence, _released
from test_b65_clients import FakeNet

from app.ai import changetask, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiOffer, AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.ai.schemas.estimating import ChangeEffectRow, EffectKindOut
from app.core.access import DbRoleTable
from app.estimating import changeeffects, contractchange
from app.estimating.changeeffects import EffectRefused
from app.estimating.models import EFFECT_KINDS, Bid, ContractChange, ContractChangeEffect
from app.purchasing import changeimpact, changeorders
from app.purchasing.changeimpact import ImpactRefused
from app.purchasing.changeorders import ChangeOrderRefused
from app.purchasing.models import ChangeAtRisk, ChangeOrderRelease
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _money(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE, source_ref="SAMPLE change proposal")


def _change(bid: Bid, team: Team) -> ContractChange:
    return contractchange.record_change(
        bid, by=team.estimator, source="Modification", description="SAMPLE SF 30 adds 2 valves",
        owner=team.estimator,
    )  # fmt: skip


def _order(bid: Bid, team: Team, doc: str, value: str, change_no: str = "") -> str:
    row = changeorders.add_change_order(
        bid.bid_id, PKG, by=str(team.manager.pk), document_file_id=doc, reason="SAMPLE valves",
        value_change=Tracked.unknown("SAMPLE not priced") if value == "?" else _money(value),
        contract_change_no=change_no, company_initiated=not change_no,
    )  # fmt: skip
    return row.change_order_id


def test_at_cc2_change_flows_to_packages(team: Team) -> None:
    """AT-CC2: a package revision caused by a change cannot reach READY FOR AUTHORIZED
    RELEASE (re-release) until the change is Executed or an at-risk release is approved;
    flowdowns are re-reviewed when a clause changes."""
    bid, _releaser, _item = _released(team, "SAMPLE-B74B-CC2")
    by, lead, official = (str(u.pk) for u in (team.manager, team.lead, team.official))
    doc = _evidence(bid, team, "SAMPLE-change-order.pdf")
    issued = _evidence(bid, team, "SAMPLE-CO-issued.pdf")
    change = _change(bid, team)

    # 9.9 / 7.13: the revision names its change or says it is company-initiated, not both.
    for name, both in (("", False), (change.change_no, True)):
        with pytest.raises(ChangeOrderRefused, match="names the contract change"):
            changeorders.add_change_order(
                bid.bid_id, PKG, by=by, document_file_id=doc, reason="SAMPLE",
                value_change=_money("50"), contract_change_no=name, company_initiated=both,
            )  # fmt: skip
    with pytest.raises(ChangeOrderRefused, match="not a contract change of this bid"):
        _order(bid, team, doc, "50", "CC-9999")
    mine = _order(bid, team, doc, "50")  # company-initiated: no change to wait for
    assert changeorders.rerelease(bid.bid_id, mine, by=by, evidence_file_id=issued, today=today())

    # A revision caused by the change is held while the change is not Executed.
    caused = _order(bid, team, doc, "80", change.change_no)
    with pytest.raises(ChangeOrderRefused, match="not Executed, and no at-risk") as held:
        changeorders.rerelease(bid.bid_id, caused, by=by, evidence_file_id=issued, today=today())
    assert (
        held.value.checks
        and not ChangeOrderRelease.objects.filter(bid=bid, change_order_id=caused).exists()
    )

    # An at-risk release: the Authorized Official only, a known cap above zero, a reason.
    cap = _money("100")
    with pytest.raises(ImpactRefused, match="Authorized Official"):
        changeimpact.approve_at_risk(bid.bid_id, caused, cap, by=lead, reason="SAMPLE",
                                     evidence_file_id=doc)  # fmt: skip
    for bad in (Tracked.unknown("SAMPLE"), _money("0")):
        with pytest.raises(ImpactRefused, match="known amount above zero"):
            changeimpact.approve_at_risk(bid.bid_id, caused, bad, by=official, reason="SAMPLE",
                                         evidence_file_id=doc)  # fmt: skip
    with pytest.raises(ImpactRefused, match="needs its reason"):
        changeimpact.approve_at_risk(bid.bid_id, caused, cap, by=official, reason=" ",
                                     evidence_file_id=doc)  # fmt: skip
    with pytest.raises(ImpactRefused, match="company-initiated"):
        changeimpact.approve_at_risk(bid.bid_id, mine, cap, by=official, reason="SAMPLE",
                                     evidence_file_id=doc)  # fmt: skip
    risk = changeimpact.approve_at_risk(bid.bid_id, caused, cap, by=official, reason="SAMPLE",
                                        evidence_file_id=doc)  # fmt: skip
    assert (risk.designation, risk.created_by_id) == ("Authorized Official", team.official.pk)
    with pytest.raises(ImpactRefused, match="already has an at-risk"):
        changeimpact.approve_at_risk(bid.bid_id, caused, cap, by=official, reason="SAMPLE",
                                     evidence_file_id=doc)  # fmt: skip

    # The Contracts Lead accepts that the change alters a clause and affects the package:
    # the Flowdowns sheet must be re-reviewed before the revision goes (check 5, G-15).
    _req(bid, team, "R-CLAUSE")
    with pytest.raises(EffectRefused, match="Contracts Lead"):
        changeeffects.add_effect(change, "Clause", "R-CLAUSE", by=team.estimator)
    changeeffects.add_effect(change, "Clause", "R-CLAUSE", by=team.lead)
    assert changeeffects.alters_clause(change) and changeimpact.reviews_due(bid.bid_id, PKG) == []
    changeeffects.add_effect(change, "Package", PKG, by=team.lead)
    assert [c.change_no for c in changeimpact.reviews_due(bid.bid_id, PKG)] == ["CC-0001"]
    with pytest.raises(ChangeOrderRefused, match="gate G-15") as sheet:
        changeorders.rerelease(bid.bid_id, caused, by=by, evidence_file_id=issued, today=today())
    assert sheet.value.checks[0].startswith("Check 5 ") and "re-reviewed" in sheet.value.checks[0]
    with pytest.raises(ImpactRefused, match="Contracts Lead"):
        changeimpact.review_flowdowns(bid.bid_id, "CC-0001", PKG, by=by)
    changeimpact.review_flowdowns(bid.bid_id, "CC-0001", PKG, by=lead, note="SAMPLE reviewed")
    with pytest.raises(ImpactRefused, match="no flowdown re-review is due"):
        changeimpact.review_flowdowns(bid.bid_id, "CC-0001", PKG, by=lead)

    # Within the cap and re-reviewed: the revision may go. Above the cap it may not.
    assert changeorders.rerelease(bid.bid_id, caused, by=by, evidence_file_id=issued, today=today())
    over = _order(bid, team, doc, "250.50", change.change_no)
    changeimpact.approve_at_risk(bid.bid_id, over, cap, by=official, reason="SAMPLE",
                                 evidence_file_id=doc)  # fmt: skip
    with pytest.raises(ChangeOrderRefused, match="above the at-risk cap 100.00"):
        changeorders.rerelease(bid.bid_id, over, by=by, evidence_file_id=issued, today=today())
    unknown = _order(bid, team, doc, "?", change.change_no)
    changeimpact.approve_at_risk(bid.bid_id, unknown, cap, by=official, reason="SAMPLE",
                                 evidence_file_id=doc)  # fmt: skip
    with pytest.raises(ChangeOrderRefused, match="value change is Unknown"):
        changeorders.rerelease(bid.bid_id, unknown, by=by, evidence_file_id=issued, today=today())

    # Executed: no cap or at-risk approval is needed any more.
    contractchange.set_status(change, "Executed", by=team.estimator)
    with pytest.raises(ImpactRefused, match="Executed"):
        later = _order(bid, team, doc, "10", change.change_no)
        changeimpact.approve_at_risk(bid.bid_id, later, cap, by=official, reason="SAMPLE",
                                     evidence_file_id=doc)  # fmt: skip
    for order_id in (over, unknown, later):
        assert changeorders.rerelease(
            bid.bid_id, order_id, by=by, evidence_file_id=issued, today=today()
        )
    assert ChangeAtRisk.objects.filter(bid=bid).count() == 3


def test_b74b_effects_are_the_contracts_leads(team: Team) -> None:
    """7.13: effects are accepted by the Contracts Lead and must exist on the bid."""
    bid, _by, _item = _released(team, "SAMPLE-B74B-EFFECTS")
    change = _change(bid, team)
    _req(bid, team, "R-EFF")
    with pytest.raises(EffectRefused, match="not on this bid"):
        changeeffects.add_effect(change, "Package", "PO-NOPE", by=team.lead)
    with pytest.raises(EffectRefused, match="not on this bid"):
        changeeffects.add_effect(change, "T1 row", "R-NOPE", by=team.lead)
    with pytest.raises(EffectRefused, match="one of"):
        changeeffects.add_effect(change, "Price", "1", by=team.lead)
    for kind, ref in (("T1 row", "R-EFF"), ("Package", PKG), ("Schedule", "SAMPLE +14 days")):
        changeeffects.add_effect(change, kind, ref, by=team.lead, description="SAMPLE")
    with pytest.raises(EffectRefused, match="already an effect"):
        changeeffects.add_effect(change, "Package", PKG, by=team.lead)
    assert [e.kind for e in changeeffects.effects(change)] == ["T1 row", "Package", "Schedule"]
    assert changeeffects.affected_packages(change) == [PKG]
    assert not changeeffects.alters_clause(change)  # no Clause effect: no flowdown re-review
    assert changeimpact.reviews_due(bid.bid_id, PKG) == []


# --- AI task EST-17 ---------------------------------------------------------------------

D900 = [{"document_id": "D-900", "revision": "", "page": 3, "record": ""}]
ANSWER: dict[str, Any] = {
    "effects": [
        {"change_no": "CC-0001", "kind": "T1 row", "ref": "R-AI-1", "citations": D900},
        {"change_no": "CC-0001", "kind": "Clause", "ref": "R-AI-2", "citations": D900},
        {"change_no": "CC-0001", "kind": "Schedule", "ref": "SAMPLE +14 days", "citations": D900},
        {"change_no": "CC-0001", "kind": "Package", "ref": "PO-NOPE", "citations": D900},
        {"change_no": "CC-0001", "kind": "T1 row", "ref": "R-AI-1", "citations": D900},
    ],
    "missing_inputs": [],
}


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(changetask.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(
            frozenset({InformationCategory.PROPRIETARY_QUOTES}), str(team.compliance.pk), conn
        ),
        post_processors={"EST-17": uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def test_b74b_template_passes_the_harness() -> None:
    """10.2a "Testing": the EST-17 template fills from SAMPLE fixtures with every rule."""
    fixtures = {
        "bid": {"bid_no": "SAMPLE-1"},
        "change": {"change_no": "CC-0001", "description": "SAMPLE SF 30 adds 2 valves"},
        "requirements": [{"req_id": "R-001", "obligation": "SAMPLE obligation"}],
        "items": [{"item_id": "MP-0001", "description": "SAMPLE valve"}],
        "packages": [{"package_id": "PO-SAMPLE", "kind": "PO", "title": None}],
    }
    template = changetask.EST_17
    assert Harness().check(template, fixtures, template.task_rules) == []
    assert template.gate_slots == frozenset({"change"})
    assert changetask.NO_APPROVALS in template.task_rules
    assert tasks.TASKS["EST-17"].acceptors == ("Contracts Lead",)
    assert tasks.WRITERS["EST-17"] is changetask.write_17
    assert set(EffectKindOut.__args__) == set(EFFECT_KINDS)  # type: ignore[attr-defined]
    assert not {"status", "approved_by", "price", "amount"} & set(ChangeEffectRow.model_fields)


def test_b74b_est17_offer_then_accepted_rows_become_effects(team: Team, ai: FakeNet) -> None:
    """Done when: recording a change offers EST-17 without a call; the Contracts Lead's
    accepted rows (and only those) become the change's effects, with citations."""
    bid, _by, _item = _released(team, "SAMPLE-B74B-EST17")
    for req in ("R-AI-1", "R-AI-2"):
        _req(bid, team, req)
    change = _change(bid, team)
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-17")
    assert offer.source == f"change:{bid.bid_id}:CC-0001:1" and offer.accepted_by is None
    assert changetask.offer_impact(change) == offer  # one waiting offer at a time
    assert ai.sent == [] and not AiReviewRow.objects.filter(bid=bid).exists()

    with pytest.raises(MissingGateInputs):  # a button start names no change: the gate stops it
        tasks.start_task("EST-17", bid, team.lead)
    assert ai.sent == []
    ai.content = json.dumps(ANSWER)
    with pytest.raises(tasks.StartRefused, match="Only a person"):
        tasks.accept_offer(offer, team.outsider)
    tasks.accept_offer(offer, team.lead)
    sent = json.dumps(ai.sent[-1].body)
    assert "SAMPLE SF 30 adds 2 valves" in sent and "R-AI-1" in sent and PKG in sent
    assert not ContractChangeEffect.objects.filter(change=change).exists()  # proposals only

    rows = list(AiReviewRow.objects.filter(bid=bid, task_id="EST-17").order_by("row_no"))
    assert len(rows) == 5
    with pytest.raises(tasks.DecisionRefused, match="Contracts Lead"):
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[0], team.lead, Decision.ACCEPTED)
    tasks.decide(rows[1], team.lead, Decision.ACCEPTED)
    tasks.decide(rows[2], team.lead, Decision.REJECTED)
    with pytest.raises(tasks.DecisionRefused, match="not on this bid"):
        tasks.decide(rows[3], team.lead, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="already an effect"):
        tasks.decide(rows[4], team.lead, Decision.ACCEPTED)
    assert rows[3].decision == Decision.PENDING
    bad = {**rows[3].proposed, "change_no": "CC-0042"}
    with pytest.raises(tasks.DecisionRefused, match="not a contract change of this bid"):
        tasks.decide(rows[3], team.lead, Decision.EDITED, bad)

    got = list(ContractChangeEffect.objects.filter(change=change).order_by("id"))
    assert [(e.kind, e.ref, e.source, e.created_by_id) for e in got] == [
        ("T1 row", "R-AI-1", "EST-17", team.lead.pk),
        ("Clause", "R-AI-2", "EST-17", team.lead.pk),
    ]  # the rejected and the refused rows added nothing
    assert got[0].citations and got[0].citations[0]["document_id"] == "D-900"
    assert changeeffects.alters_clause(change)
