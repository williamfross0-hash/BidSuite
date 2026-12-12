"""B49b: AI task EST-16 Award comparison (design 7.8, 7.12, 10.2a, 10.4; gate G-14).

Done when: the EST-16 template passes the shared harness; an uploaded (linked) award
document offers EST-16 without running it; an accepted EST-16 row becomes an
award_difference (source "EST-16", with its citations) that keeps the award setup open until
approved (AT-A1 still passes in test_b49a_award); a rejected row adds nothing. SAMPLE data
only; no real AI service.
"""

import json
from collections.abc import Iterator
from typing import Any, get_args

import pytest
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b27a_gateway import Gate, _connector
from test_b49a_award import _award_doc, _awarded
from test_b65_clients import FakeNet

from app.ai import awardtask, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiOffer, AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.ai.schemas.estimating import AwardAreaOut, AwardDiffRow
from app.core.access import DbRoleTable
from app.estimating import award
from app.estimating.award import AwardRefused
from app.estimating.models import AwardArea, AwardDifference, Bid
from app.rules.categories import InformationCategory

AWARD_TEXT = "SAMPLE award D-900 p.2: line 0001 awarded at 100 LF; completion 2027-06-30"
D900 = [{"document_id": "D-900", "revision": "", "page": 2, "record": ""}]
ANSWER: dict[str, Any] = {
    "differences": [
        {
            "area": "Quantity by bid line",
            "bid_line": "0001",
            "submitted": "SAMPLE 120 LF",
            "awarded": "SAMPLE 100 LF",
            "price_differs": True,
            "citations": D900,
        },
        {
            "area": "Period of performance",
            "submitted": "SAMPLE 180 days",
            "awarded": "SAMPLE completion 2027-06-30",
            "citations": D900,
        },
        {
            "area": "Key terms",
            "submitted": "SAMPLE no retainage",
            "awarded": "SAMPLE 5 percent retainage",
            "citations": [{"document_id": "D-777", "page": 1}],
        },
        {
            "area": "Scope",
            "submitted": "SAMPLE insulation excluded",
            "awarded": "SAMPLE insulation included",
            "citations": D900,
        },
    ],
    "missing_inputs": [],
}


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(awardtask.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(
            frozenset({InformationCategory.PROPRIETARY_QUOTES}), str(team.compliance.pk), conn
        ),
        post_processors={"EST-16": uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)
    awardtask.AWARD_TEXT["award"] = lambda bid, doc: None


def _linked(team: Team, bid_no: str) -> Bid:
    bid = _awarded(team, bid_no)
    award.link_award_document(bid, _award_doc(bid, team), by=team.estimator)
    return bid


def _rows(bid: Bid) -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(bid=bid, task_id="EST-16").order_by("row_no"))


def test_b49b_template_passes_the_harness() -> None:
    """10.2a "Testing": the EST-16 template fills from SAMPLE fixtures with every rule."""
    fixtures = {
        "bid": {"bid_no": "SAMPLE-1"},
        "award": {"award_doc_id": "D-900", "version_seq": 1},
        "award_text": AWARD_TEXT,
        "submission": None,
        "bid_lines": [{"bid_line": "0001", "owner_qty": {"value": "120", "marker": "None"}}],
        "differences": [],
    }
    template = awardtask.EST_16
    assert Harness().check(template, fixtures, template.task_rules) == []
    assert template.gate_slots == frozenset({"award_text"})
    assert awardtask.NO_APPROVALS in template.task_rules
    assert tasks.TASKS["EST-16"].acceptors == ("Bid Manager",)
    assert tasks.WRITERS["EST-16"] is awardtask.write_16
    assert set(get_args(AwardAreaOut)) == set(AwardArea.values)
    assert not {"manager_approved_by", "pricing_approved_by", "diff_no"} & set(
        AwardDiffRow.model_fields
    )


@pytest.mark.django_db
def test_b49b_award_document_offers_est16(team: Team, ai: FakeNet) -> None:
    """7.8: an uploaded award document offers EST-16; nothing runs until a person does."""
    bid = _awarded(team, "SAMPLE-B49B-OFFER")
    assert not AiOffer.objects.filter(bid=bid, task_id="EST-16").exists()
    award.link_award_document(bid, _award_doc(bid, team), by=team.estimator)
    award.set_contract(bid, by=team.estimator, contract_number="SAMPLE-C-1")  # re-save
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-16")
    assert offer.source == f"award:{bid.bid_id}:D-900" and offer.accepted_by is None
    assert ai.sent == [] and not AiReviewRow.objects.filter(bid=bid).exists()
    with pytest.raises(tasks.StartRefused, match="Only a person"):
        tasks.accept_offer(offer, team.outsider)
    with pytest.raises(MissingGateInputs):  # no award text extraction yet: the call stops
        tasks.accept_offer(offer, team.manager)
    assert ai.sent == [] and _rows(bid) == []


@pytest.mark.django_db
def test_b49b_accepted_rows_become_open_differences(team: Team, ai: FakeNet) -> None:
    """Done when: an accepted EST-16 row becomes an award_difference (source EST-16, with
    its citations) that keeps the setup open until approved; a rejected row adds nothing."""
    bid = _linked(team, "SAMPLE-B49B-ROWS")
    awardtask.AWARD_TEXT["award"] = lambda b, doc: AWARD_TEXT if doc.doc_id == "D-900" else None
    ai.content = json.dumps(ANSWER)
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-16")
    tasks.accept_offer(offer, team.manager)
    sent = json.dumps(ai.sent[-1].body)
    assert AWARD_TEXT in sent and "Slot: bid_lines" in sent and "Slot: submission" in sent
    rows = _rows(bid)
    assert [r.proposed["area"] for r in rows] == [a["area"] for a in ANSWER["differences"]]
    assert not AwardDifference.objects.filter(bid=bid).exists()  # proposals only

    with pytest.raises(tasks.DecisionRefused, match="Bid Manager"):
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[0], team.manager, Decision.ACCEPTED)
    tasks.decide(rows[1], team.manager, Decision.REJECTED)
    with pytest.raises(tasks.DecisionRefused, match="cite the award document D-900"):
        tasks.decide(rows[2], team.manager, Decision.ACCEPTED)
    rows[2].refresh_from_db()
    assert rows[2].decision == Decision.PENDING
    edited = {**rows[3].proposed, "owner": str(team.estimator.pk)}
    tasks.decide(rows[3], team.manager, Decision.EDITED, edited)

    diffs = list(AwardDifference.objects.filter(bid=bid).order_by("diff_no"))
    assert [(d.area, d.source, d.owner_id) for d in diffs] == [
        ("Quantity by bid line", "EST-16", team.manager.pk),
        ("Scope", "EST-16", team.estimator.pk),
    ]  # the rejected and the refused rows added nothing
    first = diffs[0]
    assert (first.bid_line, first.submitted, first.awarded) == ("0001", "SAMPLE 120 LF",
                                                                 "SAMPLE 100 LF")  # fmt: skip
    assert first.price_differs and first.citations[0]["document_id"] == "D-900"
    assert first.citations[0]["page"] == 2
    assert first.manager_approved_at is None and first.pricing_approved_at is None

    # The accepted rows keep the award setup open (G-14) until people approve them.
    award.accept_terms(bid, by=team.lead)
    state = award.state(bid)
    assert not state.accepted and state.open_differences == (1, 2)
    with pytest.raises(AwardRefused, match="Differences not approved: 1, 2"):
        award.accept(bid, by=team.manager)
    for diff in diffs:
        award.approve_difference(bid, diff.diff_no, by=team.manager, designation="Bid Manager")
    with pytest.raises(AwardRefused, match="Differences not approved: 1"):  # price differs
        award.accept(bid, by=team.manager)
    award.approve_difference(bid, 1, by=team.pricing, designation="Pricing Approver")
    award.accept(bid, by=team.manager)
    assert award.state(bid).accepted


@pytest.mark.django_db
def test_b49b_owner_must_be_on_the_team(team: Team, ai: FakeNet) -> None:
    """An edited owner outside the bid team is refused like a manual difference (7.12)."""
    bid = _linked(team, "SAMPLE-B49B-OWNER")
    awardtask.AWARD_TEXT["award"] = lambda b, doc: AWARD_TEXT
    ai.content = json.dumps({"differences": ANSWER["differences"][:1], "missing_inputs": []})
    tasks.start_task("EST-16", bid, team.manager)
    (row,) = _rows(bid)
    outside = {**row.proposed, "owner": str(team.outsider.pk)}
    with pytest.raises(tasks.DecisionRefused, match="owner of a difference must be on"):
        tasks.decide(row, team.manager, Decision.EDITED, outside)
    with pytest.raises(tasks.DecisionRefused, match="No person"):
        tasks.decide(row, team.manager, Decision.EDITED, {**row.proposed, "owner": "SAMPLE"})
    assert not AwardDifference.objects.filter(bid=bid).exists()
