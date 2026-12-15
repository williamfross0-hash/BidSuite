"""Block B75d: AI task PUR-07 Terms comparison (design 7.8, 9.8a, 10.2a, 10.4).

Done when: the PUR-07 template passes the harness; recording a package's terms offers PUR-07
once, with no AI call; the Contracts Lead's accepted rows (and only those) become checklist
rows with source PUR-07 and their citations; no proposal approves a difference, so check 14
fails until the Contracts Lead approves (AT-P23, PUR-07 half). SAMPLE data only; no real AI
service.
"""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b20a_estimate import team as team  # noqa: PLC0414
from test_b26a_workbook import _req
from test_b27a_gateway import Gate, _connector
from test_b52a_award import PKG
from test_b52b_release import _row
from test_b65_clients import FakeNet
from test_b75a_consent_ethics import _clean
from test_b75c_package_terms import _match_rest, _n, _record

from app.ai import tasks, termstask
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiOffer, AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.ai.schemas.purchasing import TermsCompareRow, TermsResultOut
from app.core.access import DbRoleTable
from app.purchasing import packageterms
from app.purchasing.models import TermsApproval, TermsResult
from app.purchasing.releasechecks import Result
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db

T1 = [{"document_id": "", "revision": "", "page": None, "record": "R-PT-1"}]
DOC = [{"document_id": "D-900", "revision": "B", "page": 3, "record": ""}]


def _answer() -> dict[str, Any]:
    return {
        "comparisons": [
            {"package_id": PKG, "seq": 1, "package_value": "SAMPLE $500/day",
             "prime_value": "SAMPLE $1,000/day", "result": "Different", "citations": T1},
            {"package_id": PKG, "seq": 2, "package_value": "SAMPLE broad form",
             "result": "Match", "citations": DOC},
            {"package_id": PKG, "seq": 5, "result": "Different", "citations": T1},
            {"package_id": PKG, "seq": 3, "result": "Different", "citations": []},
            {"package_id": PKG, "seq": 4, "result": "Unknown", "citations": []},
        ],
        "missing_inputs": [],
    }  # fmt: skip


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(termstask.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(
            frozenset({InformationCategory.PROPRIETARY_QUOTES}), str(team.compliance.pk), conn
        ),
        post_processors={"PUR-07": uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def test_b75d_template_passes_the_harness() -> None:
    """10.2a "Testing": the PUR-07 template fills from SAMPLE fixtures with every rule."""
    fixtures = {
        "bid": {"bid_no": "SAMPLE-1"},
        "package": {"package_id": "PO-SAMPLE-1", "kind": "Subcontract"},
        "terms": {"form_used": "Company subcontract form"},
        "checklist": [{"seq": 1, "item": "liquidated damages", "result": "Unknown"}],
        "exceptions": [{"exception_id": "EXC-0001", "clause": "SAMPLE 7", "summary": "SAMPLE"}],
        "prime_terms": [{"req_id": "R-001", "obligation": "SAMPLE obligation"}],
    }
    template = termstask.PUR_07
    assert Harness().check(template, fixtures, template.task_rules) == []
    assert template.gate_slots == frozenset({"package"})
    assert termstask.NO_APPROVALS in template.task_rules
    assert tasks.TASKS["PUR-07"].acceptors == ("Contracts Lead",)
    assert tasks.WRITERS["PUR-07"] is termstask.write_pur07
    assert set(TermsResultOut.__args__) == {r.value for r in TermsResult}  # type: ignore[attr-defined]
    fields = set(TermsCompareRow.model_fields)
    assert not {"material", "status", "approved_by", "price", "amount"} & fields


def test_b75d_pur07_offer_then_accepted_rows_become_checklist_rows(team: Team, ai: FakeNet) -> None:
    """Recording terms offers PUR-07 once; the Contracts Lead's accepted rows become checklist
    rows with source PUR-07; no proposal approves, so check 14 fails until the Lead does."""
    bid, by = _clean(team, "SAMPLE-B75D-PUR07")
    _req(bid, team, "R-PT-1")
    assert not AiOffer.objects.filter(bid=bid, task_id="PUR-07").exists()
    _record(bid.bid_id, by, days=_n("30"), pct=_n("10"))
    _record(bid.bid_id, by, days=_n("30"), pct=_n("10"))  # an update makes no second offer
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="PUR-07")
    assert offer.source == f"terms:{bid.bid_id}:{PKG}:1" and offer.accepted_by is None
    assert termstask.offer_comparison(bid, PKG) == offer  # one waiting offer at a time
    with pytest.raises(tasks.StartRefused, match="not a package"):
        termstask.offer_comparison(bid, "PO-NOPE")
    assert ai.sent == [] and not AiReviewRow.objects.filter(bid=bid).exists()

    with pytest.raises(MissingGateInputs):  # a button start names no package: the gate stops it
        tasks.start_task("PUR-07", bid, team.lead)
    assert ai.sent == []
    ai.content = json.dumps(_answer())
    with pytest.raises(tasks.StartRefused, match="Only a person"):
        tasks.accept_offer(offer, team.outsider)
    tasks.accept_offer(offer, team.lead)
    sent = json.dumps(ai.sent[-1].body)
    assert PKG in sent and "R-PT-1" in sent and "liquidated damages" in sent
    assert packageterms.items(bid.bid_id, PKG)[0].source == "Manual"  # proposals only

    rows = list(AiReviewRow.objects.filter(bid=bid, task_id="PUR-07").order_by("row_no"))
    assert len(rows) == 5
    with pytest.raises(tasks.DecisionRefused, match="Contracts Lead"):
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[0], team.lead, Decision.ACCEPTED)
    tasks.decide(rows[1], team.lead, Decision.REJECTED)
    with pytest.raises(tasks.DecisionRefused, match="worked out from the payment numbers"):
        tasks.decide(rows[2], team.lead, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="must cite"):
        tasks.decide(rows[3], team.lead, Decision.ACCEPTED)
    tasks.decide(rows[4], team.lead, Decision.ACCEPTED)  # Unknown needs no citation
    bad = {**rows[3].proposed, "package_id": "PO-NOPE", "citations": T1}
    with pytest.raises(tasks.DecisionRefused, match="no package terms"):
        tasks.decide(rows[3], team.lead, Decision.EDITED, bad)

    got = {i.seq: i for i in packageterms.items(bid.bid_id, PKG)}
    assert (got[1].result, got[1].source, got[1].package_source, got[1].updated_by_id) == (
        "Different", "PUR-07", "PUR-07: R-PT-1", team.lead.pk)  # fmt: skip
    assert got[1].package_value == "SAMPLE $500/day" and got[1].prime_value == "SAMPLE $1,000/day"
    assert (got[2].source, got[3].source, got[5].source) == ("Manual", "Manual", "Manual")
    assert (got[4].result, got[4].source) == ("Unknown", "PUR-07")
    assert got[1].material == "Unknown"  # materiality stays the bid team's

    # AT-P23 (PUR-07 half): the accepted difference fails check 14 until the Lead approves.
    assert not TermsApproval.objects.filter(bid=bid).exists()
    packageterms.set_item(bid.bid_id, PKG, 4, by=by, result=TermsResult.MATCH, material="Y")
    _match_rest(bid.bid_id, by, {1, 4})
    packageterms.set_item(bid.bid_id, PKG, 1, by=by, result=TermsResult.DIFFERENT, material="Y")
    result, reasons = _row(bid, 14)
    assert result is Result.FAIL and reasons[0].startswith("liquidated damages: Different")
    packageterms.approve(bid.bid_id, PKG, 1, by=str(team.lead.pk), reason="SAMPLE: accepted")
    assert _row(bid, 14)[0] is Result.PASS
