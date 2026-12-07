"""B29a: AI tasks EST-01 Register and EST-05 Compliance extract (design 7.8, 10.2a).

"Fixture corpus results match" (12.4 B29): a SAMPLE corpus per task (the bid's records, the
model's answer through a fake transport, the rows the Review panel must show) is run
through tasks.start_task and compared row by row; accepted rows are written to T2, T1 and
T8 through the grid engine. SAMPLE data only; no real service is called.
"""

import hashlib
import json
from collections.abc import Iterator

import pytest
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import Gate, _connector
from test_b65_clients import FakeNet

from app.ai import esttasks, esttemplates, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.core.access import DbRoleTable
from app.core.models import BidFile
from app.estimating.models import Bid, ComplianceReq, Document, Rfi

CITE = [{"document_id": "D-001", "revision": "0", "page": 4, "record": ""}]
SOLICITATION = {"D-001": {"4": "SAMPLE: a bid bond of 5% shall accompany the offer."}}

# ---- the SAMPLE fixture corpus: answer -> expected Review panel rows ------------------
CORPUS_01 = {
    "answer": {
        "documents": [
            {
                "doc_id": "D-001",
                "attachment": "{f1}",
                "title": "SAMPLE Invitation for Bids",
                "document_type": "Solicitation",
                "revision": "0",
                "date_received": "2026-11-02",
                "marking": "None",
                "citations": [{"document_id": "{f1}", "page": 1}],
            },
            {
                "doc_id": "D-002",
                "attachment": "{f2}",
                "title": "SAMPLE Mechanical plan",
                "discipline": "Mechanical",
                "revision": "B",
                "date_received": "2026-11-02",
                "marking": "Secret-ish",  # not a T2 marking: refused when accepted
                "citations": [{"document_id": "{f2}", "page": 1}],
            },
        ]
    },
    "expected": [("D-001", "{f1}", "0", "None"), ("D-002", "{f2}", "B", "Secret-ish")],
}
CORPUS_05 = {
    "answer": {
        "requirements": [
            {
                "req_id": "R-001",
                "source_doc_id": "D-001",
                "section_page_clause": "Sec 00 21 13 p.4",
                "obligation": "SAMPLE: a bid bond of 5% shall accompany the offer.",
                "due_phase": "With Offer",
                "citations": CITE,
            },
            {
                "req_id": "R-002",
                "source_doc_id": "D-001",
                "obligation": "SAMPLE: bid bond amount differs between Sec 00 21 13 and form",
                "conflict": {
                    "rfi_id": "AI-R-002-1",
                    "doc_id": "D-001",
                    "question": "SAMPLE: which bond percentage governs?",
                    "conflict_between": "Sec 00 21 13 p.4 and SAMPLE bid form",
                },
                "citations": CITE,
            },
        ]
    },
    "expected": [("R-001", "With Offer", None), ("R-002", "", "AI-R-002-1")],
}


def _files(team: Team, bid: Bid) -> tuple[str, str]:
    ids = []
    for name in ("SAMPLE-IFB.pdf", "SAMPLE-M-101_RevB.pdf"):
        digest = hashlib.sha256(name.encode()).hexdigest()
        row = BidFile.objects.create(
            bid_ref=str(bid.bid_id), name=name, revision=1, sha256=digest, size=10,
            uploaded_by=str(team.coordinator.pk), path=f"{bid.bid_id}/{digest}",
        )  # fmt: skip
        ids.append(str(row.file_id))
    return ids[0], ids[1]


def _sub(node: object, f1: str, f2: str) -> object:
    return json.loads(json.dumps(node).replace("{f1}", f1).replace("{f2}", f2))


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(esttasks.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(team.compliance.pk), conn, True),
        post_processors={t: uncited_not_verified for t in ("EST-01", "EST-05")},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)
    esttasks.TEXT_SOURCES["solicitation"] = lambda bid: None


def _rows(task_id: str) -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(task_id=task_id).order_by("pk"))


def test_b29a_templates_pass_the_harness() -> None:
    """10.2a "Testing": each template fills from SAMPLE fixtures with every rule present."""
    fixtures_01 = {"bid": {"bid_no": "SAMPLE-1"}, "files": [{"file_id": "7"}],
                   "title_blocks": None, "first_pages": None, "register": []}  # fmt: skip
    fixtures_05 = {"bid": {"bid_no": "SAMPLE-1"}, "register": [{"doc_id": "D-001"}],
                   "solicitation": SOLICITATION, "existing": []}  # fmt: skip
    templates = ((esttemplates.EST_01, fixtures_01), (esttemplates.EST_05, fixtures_05))
    for template, fixtures in templates:
        assert Harness().check(template, fixtures, template.task_rules) == []
    assert esttemplates.EST_05.gate_slots == frozenset({"solicitation"})
    assert set(tasks.TASKS) >= {"EST-01", "EST-05"}
    assert set(tasks.WRITERS) >= {"EST-01", "EST-05"}


@pytest.mark.django_db
def test_b29a_fixture_corpus_results_match(team: Team, ai: FakeNet) -> None:
    """Done when: the SAMPLE corpus gives exactly the expected rows; accepted rows are written
    to T2 (EST-01) and to T1 Not verified with the conflict as a T8 RFI (EST-05); a row the
    register refuses leaves the decision undone; a rejected row writes nothing."""
    bid = _bid(team, "SAMPLE-B29A-1")
    f1, f2 = _files(team, bid)

    ai.content = json.dumps(_sub(CORPUS_01["answer"], f1, f2))
    tasks.start_task("EST-01", bid, team.coordinator)
    sent = json.dumps(ai.sent[-1].body)
    assert "SAMPLE-M-101_RevB.pdf" in sent
    assert '\\"marker\\": \\"Unknown\\"' in sent  # title blocks, first pages: Unknown
    rows = _rows("EST-01")
    got = [(r.proposed["doc_id"], r.proposed["attachment"], r.proposed["revision"],
            r.proposed["marking"]) for r in rows]  # fmt: skip
    expected = _sub(CORPUS_01["expected"], f1, f2)
    assert isinstance(expected, list) and got == [tuple(x) for x in expected]
    assert Document.objects.filter(bid=bid).count() == 0  # nothing until accepted

    with pytest.raises(tasks.DecisionRefused, match="Bid Coordinator"):
        tasks.decide(rows[0], team.outsider, Decision.ACCEPTED)
    tasks.decide(rows[0], team.coordinator, Decision.ACCEPTED)
    doc = Document.objects.get(bid=bid, doc_id="D-001")
    assert (doc.attachment_id, doc.title, doc.created_by) == (
        int(f1),
        "SAMPLE Invitation for Bids",
        team.coordinator,
    )
    with pytest.raises(tasks.DecisionRefused, match="marking"):
        tasks.decide(rows[1], team.coordinator, Decision.ACCEPTED)
    rows[1].refresh_from_db()
    assert rows[1].decision == Decision.PENDING and not Document.objects.filter(doc_id="D-002")
    edited = {**rows[1].proposed, "marking": "None"}
    tasks.decide(rows[1], team.coordinator, Decision.EDITED, edited)
    assert Document.objects.get(bid=bid, doc_id="D-002").marking == "None"

    # EST-05: no solicitation text -> the gate slot stops the call (10.2a).
    with pytest.raises(MissingGateInputs):
        tasks.start_task("EST-05", bid, team.coordinator)
    assert _rows("EST-05") == []
    esttasks.TEXT_SOURCES["solicitation"] = lambda bid: SOLICITATION
    ai.content = json.dumps(CORPUS_05["answer"])
    tasks.start_task("EST-05", bid, team.coordinator)
    assert "D-001" in json.dumps(ai.sent[-1].body)
    rows = _rows("EST-05")
    got5 = [(r.proposed["req_id"], r.proposed["due_phase"],
             (r.proposed["conflict"] or {}).get("rfi_id")) for r in rows]  # fmt: skip
    assert got5 == CORPUS_05["expected"]
    for row in rows:
        tasks.decide(row, team.coordinator, Decision.ACCEPTED)
    reqs = ComplianceReq.objects.filter(bid=bid).order_by("req_id")
    assert [(r.req_id, r.applicability, r.rfi_id or None) for r in reqs] == [
        ("R-001", "Not verified", None),
        ("R-002", "Not verified", "AI-R-002-1"),
    ]
    rfi = Rfi.objects.get(bid=bid, rfi_id="AI-R-002-1")
    assert (rfi.origin, rfi.question) == ("Estimating", "SAMPLE: which bond percentage governs?")
    assert tasks.accepted_rows(bid, "EST-05")[1]["conflict"]["rfi_id"] == "AI-R-002-1"

    # A second run proposing a used Req ID: the register refuses it, the reject writes nothing.
    tasks.start_task("EST-05", bid, team.coordinator)
    again = _rows("EST-05")[2]
    with pytest.raises(tasks.DecisionRefused, match="already used"):
        tasks.decide(again, team.coordinator, Decision.ACCEPTED)
    tasks.decide(again, team.coordinator, Decision.REJECTED)
    assert ComplianceReq.objects.filter(bid=bid).count() == 2
    assert Rfi.objects.filter(bid=bid).count() == 1
