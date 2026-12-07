"""B56: AI task EST-15 ROM draft and its prompt template (design 7.8 row EST-15, 7.4g §9,
10.2a, 10.4 3, 5.5; AT-ROM1).

"Fixture corpus results match" (the B29a pattern): a SAMPLE answer through a fake transport
gives exactly the expected Review rows; lines the Estimator accepts become ROM lines whose
quantities, rates, extensions and totals the program works out; refused rows stay Pending.
The SAMPLE bid is B54a's `_sample` (B24a's T5 line MP-EST-0001: 120 LF calculated, 2 LF
per labor-hour, rate card SAMPLE Pipefitter 40 + 10 at 30 % burden). SAMPLE data only; no
real service.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pydantic
import pytest
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b21a_markups import WAGE
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b22_quotes import _quote
from test_b27a_gateway import Gate, _connector
from test_b54a_scope import _sample
from test_b65_clients import FakeNet

from app.ai import esttemplates, romtask, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs, TaskFailed
from app.ai.gateway import Gateway
from app.ai.models import AiOffer, AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.ai.schemas.estimating import RomLineRow
from app.core.access import DbRoleTable
from app.estimating import romestimate, scope
from app.estimating.models import Bid, RomEstimate, StepApproval
from app.estimating.release import latest_version
from app.rules.tracked import Marker, Tracked

pytestmark = pytest.mark.django_db

CARD = [{"document_id": "", "revision": "", "page": None, "record": f"Bid rate {WAGE}"}]
H1 = [{"document_id": "", "revision": "", "page": None, "record": "SAMPLE history H-1"}]


def _line(item: str, kind: str, source: str = "", ref: str = "", cite: Any = None) -> Any:
    return {"package_id": "PK-SUB", "item_id": item, "cost_kind": kind,
            "rate_source_kind": source, "rate_reference": ref, "citations": cite or []}  # fmt: skip


# ---- the SAMPLE fixture corpus: answer -> expected Review panel rows -------------------
CORPUS: dict[str, Any] = {
    "answer": {
        "lines": [
            _line("MP-EST-0001", "Labor", "RateCard", WAGE, CARD),
            _line("MP-EST-0001", "Material"),
            _line("MP-EST-0001", "Equipment", "History", "SAMPLE H-1", H1),
            _line("MP-EST-0404", "Labor", "RateCard", WAGE, CARD),
            _line("MP-EST-0001", "Sub-tier", "RateCard", WAGE, CARD),
        ],
        "missing_inputs": [
            {
                "field_key": "material_rate",
                "why_needed": "SAMPLE: no material rate card",
                "step": "4",
                "document_hint": "SAMPLE supplier budget",
            },
        ],  # fmt: skip
    },
    "expected": [
        ("MP-EST-0001", "Labor", "RateCard", WAGE),
        ("MP-EST-0001", "Material", "", ""),
        ("MP-EST-0001", "Equipment", "History", "SAMPLE H-1"),
        ("MP-EST-0404", "Labor", "RateCard", WAGE),
        ("MP-EST-0001", "Sub-tier", "RateCard", WAGE),
    ],
}


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(romtask.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(team.compliance.pk), conn, True),
        post_processors={"EST-15": uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _offer(bid: Bid, team: Team, package: str, performer: str = "Subcontract") -> AiOffer:
    """Assigning the item to a quoted package offers EST-15 for it (no AI call)."""
    scope.assign(bid, "MP-EST-0001", performer, by=team.estimator, package_id=package)
    version = latest_version(bid)
    assert version is not None
    return AiOffer.objects.get(
        bid=bid, task_id="EST-15", source=f"package:{bid.bid_id}:{version.pk}:{package}"
    )


def _v(row: object, name: str) -> Tracked:
    t: Tracked = getattr(row, name)
    return t


def test_b56_template_passes_the_harness() -> None:
    """10.2a "Testing": the template fills from SAMPLE fixtures with every rule present."""
    fixtures: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "package": {"package_id": "SAMPLE-PKG"},
        "items": [],
        "rate_cards": [],
        "history": None,
    }
    template = esttemplates.EST_15
    assert Harness().check(template, fixtures, template.task_rules) == []
    for rule in (esttemplates.NO_OWN_RATES, esttemplates.NO_TOTALS, esttemplates.NO_STATUS):
        assert rule in template.task_rules
    assert template.gate_slots == frozenset({"package"})
    assert "EST-15" in tasks.TASKS and tasks.WRITERS["EST-15"] is romtask.write_15
    assert tasks.TASKS["EST-15"].steps == (4, 5)


def test_at_rom1_no_invented_rates(team: Team, ai: FakeNet) -> None:
    """AT-ROM1: a ROM line without a rate source shows Unknown; the AI task cannot fill it.
    The row has no rate, cost, amount or total field, and an answer carrying one fails the
    schema (after the one retry nothing is written)."""
    for name in ("unit_cost_likely", "rate", "amount_likely", "total_likely", "prod_rate"):
        assert name not in RomLineRow.model_fields
    with pytest.raises(pydantic.ValidationError):
        RomLineRow.model_validate(_line("MP-EST-0001", "Material") | {"unit_cost_likely": "9"})

    bid = _sample(team, "SAMPLE-B56-1")
    ai.content = json.dumps({"lines": [_line("MP-EST-0001", "Material")], "missing_inputs": []})
    tasks.accept_offer(_offer(bid, team, "PK-SUB"), team.estimator)
    (row,) = AiReviewRow.objects.filter(task_id="EST-15")
    tasks.decide(row, team.estimator, Decision.ACCEPTED)
    (rom,) = RomEstimate.objects.filter(bid=bid)
    material, ohp = romestimate.lines(rom)
    assert material.rate_source_kind is None and material.confidence is None
    for name in ("unit_cost_likely", "amount_low", "amount_likely", "amount_high"):
        assert _v(material, name).marker is Marker.UNKNOWN and _v(material, name).value is None
    assert _v(rom, "total_likely").marker is Marker.UNKNOWN and rom.evidence_class == "Open item"

    # An answer that fills a rate anyway fails the schema: no rows, no ROM line.
    bad = _line("MP-EST-0001", "Material") | {"unit_cost_likely": "9.00"}
    ai.content = json.dumps({"lines": [bad], "missing_inputs": []})
    scope.add_package(bid, "PK-SUP", "SAMPLE supplier", by=team.estimator, performer="Supplier")
    with pytest.raises(TaskFailed):
        tasks.accept_offer(_offer(bid, team, "PK-SUP", "Supplier"), team.estimator)
    assert AiReviewRow.objects.filter(task_id="EST-15").count() == 1
    assert RomEstimate.objects.filter(bid=bid).count() == 1


def test_b56_fixture_corpus_results_match(team: Team, ai: FakeNet) -> None:
    """Done when: the SAMPLE corpus gives exactly the expected rows; accepted lines become ROM
    lines the program works out; refusals stay Pending; nothing sets an approval, a status
    or a price; no quote is sent (5.5)."""
    bid = _sample(team, "SAMPLE-B56-2")
    status_before = Bid.objects.get(pk=bid.pk).status
    quote_file = _file(bid, "SAMPLE quote LV-001.pdf", team.estimator)
    _quote(bid, team, "LV-001", quote_file.pk, work_package="PK-SUB", original_amount="8765.43")
    assert not AiOffer.objects.filter(task_id="EST-15").exists()  # self-performed so far

    offer = _offer(bid, team, "PK-SUB")
    assert ai.sent == []  # the offer made no AI call
    with pytest.raises(MissingGateInputs):  # a button start names no package (gate slot)
        tasks.start_task("EST-15", bid, team.estimator)
    ai.content = json.dumps(CORPUS["answer"])
    tasks.accept_offer(offer, team.estimator)
    sent = json.dumps(ai.sent[-1].body)
    for wanted in ("SAMPLE insulation", WAGE, "Slot: history", "MP-EST-0001", "prod_rate"):
        assert wanted in sent
    for quote in ("SAMPLE Mech Supply", "LV-001", "8765.43"):  # 5.5: no quote is sent
        assert quote not in sent
    rows = list(AiReviewRow.objects.filter(task_id="EST-15").order_by("pk"))
    got = [(r.proposed["item_id"], r.proposed["cost_kind"], r.proposed["rate_source_kind"],
            r.proposed["rate_reference"]) for r in rows]  # fmt: skip
    assert got == CORPUS["expected"]

    # Only the 7.8 acceptor decides; the first accepted line builds the Draft ROM.
    with pytest.raises(tasks.DecisionRefused, match="Estimator"):
        tasks.decide(rows[0], team.outsider, Decision.ACCEPTED)
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    (rom,) = RomEstimate.objects.filter(bid=bid)
    assert (rom.package_id, rom.purpose, rom.rom_class, rom.basis, rom.status) == (
        "PK-SUB", "Pre-quote", "R1 Quantity-based", romtask.BASIS, "Draft")  # fmt: skip
    labor, ohp = romestimate.lines(rom)
    assert _v(labor, "qty").value == Decimal("120") and labor.quantity_source == "Calculated"
    assert _v(labor, "labor_hours").value == Decimal("60")  # 120 ÷ 2 (T5 production rate)
    assert _v(labor, "amount_likely").value == Decimal("3900")  # 60 × (40 + 10) × 1.3
    assert labor.rate_source_kind == "RateCard" and labor.rate_reference == WAGE
    assert _v(labor, "unit_cost_likely").source_ref == "Company rate card – SAMPLE card"
    assert ohp.cost_kind == "Sub OH&P" and _v(ohp, "amount_likely").marker is Marker.UNKNOWN

    # The second accepted line joins the same Draft ROM; the program works the totals out.
    tasks.decide(rows[1], team.estimator, Decision.ACCEPTED)
    assert RomEstimate.objects.filter(bid=bid).count() == 1
    labor, material, ohp = romestimate.lines(rom)
    assert (material.cost_kind, ohp.cost_kind) == ("Material", "Sub OH&P")
    assert _v(material, "amount_likely").marker is Marker.UNKNOWN
    likely = romestimate.totals(rom)["likely"]
    assert likely.known_subtotal == Decimal("3900") and likely.unknown_count == 2

    # Refusals: History (7.4e not built), an item not in the package, a rate card on a
    # non-labor line, and the same item and cost kind twice.
    for row, why in ((rows[2], "7.4e"), (rows[3], "not assigned"), (rows[4], "Labor lines")):
        with pytest.raises(tasks.DecisionRefused, match=why):
            tasks.decide(row, team.estimator, Decision.ACCEPTED)
        row.refresh_from_db()
        assert row.decision == Decision.PENDING
    tasks.decide(rows[3], team.estimator, Decision.REJECTED)
    with pytest.raises(tasks.DecisionRefused, match="already on ROM-001"):
        tasks.decide(rows[2], team.estimator, Decision.EDITED, CORPUS["answer"]["lines"][0])
    assert len(romestimate.lines(rom)) == 3

    # Nothing set an approval, a status or a price.
    rom.refresh_from_db()
    assert rom.status == "Draft" and rom.approval_id is None
    assert Bid.objects.get(pk=bid.pk).status == status_before
    assert not StepApproval.objects.filter(bid=bid).exists()
