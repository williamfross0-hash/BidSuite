"""B28a: 10.2 prompt assets, 10.2a task templates and the shared template test harness,
4D.7 missing inputs and the 10.4 2 citation rule. SAMPLE data only."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest
from pydantic import ValidationError
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import Gate, _connector

from app.ai.contracts import (
    UNKNOWN_SLOT,
    AiInput,
    AiTask,
    Citation,
    Connector,
    MissingGateInputs,
    ProviderResult,
    RenderedPrompt,
    Service,
    SlotSpec,
    Usage,
)
from app.ai.gateway import Gateway
from app.ai.models import AiCallLog
from app.ai.prompting import Harness, TaskTemplate, fill
from app.ai.prompts import ASSETS, PREAMBLE, SHARED_RULES, PromptAssetError, asset_text, sections
from app.ai.schemas import (
    CitationOut,
    TaskOutput,
    TrackedOut,
    citations_of,
    uncited_not_verified,
)
from app.core.access import DbRoleTable
from app.rules.contracts import Marker

DOCS = Path(__file__).resolve().parents[1] / "docs" / "design" / "sections"
SP = "estimating@10.1:§3,§4"


class SampleRow(TaskOutput):
    """SAMPLE task schema: one proposed quantity and one text value."""

    quantity: TrackedOut
    unit: str


SLOTS = (
    SlotSpec("bid", "SAMPLE bid record", "bid record and routing answers"),
    SlotSpec("sheet", "SAMPLE sheet register entry", "T2 document register"),
    SlotSpec("validity", "SAMPLE bid validity period", "bid record"),
)
TEMPLATE = TaskTemplate(
    template_id="TPL-EST-SAMPLE",
    version="1.0",
    role="SAMPLE estimating assistant",
    task="Propose the SAMPLE quantity from the supplied sheet.",
    system_prompt_id=SP,
    schema=SampleRow,
    slots=SLOTS,
    gate_slots=frozenset({"validity"}),
    task_rules=("SAMPLE task rule: count each symbol once.",),
    examples=('SAMPLE: {"quantity": {"value": "4", "citations": [...]}, "unit": "EA"}',),
)
FIXTURES: dict[str, object] = {
    "bid": {"bid_no": "SAMPLE-B28A", "funding_source": "Commercial"},
    "sheet": {"sheet": "M-101", "revision": "0", "scale": None},
    "validity": None,  # Unknown: filled with UNKNOWN_SLOT
}
TASK = AiTask("EST-SAMPLE", "TPL-EST-SAMPLE", SP, SampleRow, False, None)


def test_b28a_prompt_assets() -> None:
    """10.2: the three source prompts ship as versioned assets split into sections."""
    for asset in ASSETS.values():
        source = (DOCS / f"{asset.appendix}.md").read_text(encoding="utf-8")
        assert asset.text == source.split("\n", 1)[1]  # Appendix C text as written
        assert len(asset.sha256) == 64
    assert set(sections("estimating")) == {PREAMBLE, "§1", "§2", "§3", "§4", "§5"}
    assert {"§1", "§7"} <= set(sections("takeoff"))
    assert {"Role and deliverable", "§0", "§2", "§2A", "§15"} <= set(sections("purchasing"))
    text = asset_text(SP)
    assert text.startswith("#### Estimating §3. ") and "#### Estimating §4. " in text
    assert "#### Estimating §5." not in text
    for bad in ("estimating@9:§3", "estimating@10.1:§9", "sample@10.1:§1", "estimating@10.1:"):
        with pytest.raises(PromptAssetError):
            asset_text(bad)


def test_b28a_harness_passes_and_finds_problems() -> None:
    """10.2a Testing: the harness fails a template with an unfilled slot or a missing rule."""
    harness = Harness()
    assert harness.check(TEMPLATE, FIXTURES, TEMPLATE.task_rules) == []
    prompt = TEMPLATE.render(fill(TEMPLATE, FIXTURES))
    assert json.dumps(UNKNOWN_SLOT, sort_keys=True) in prompt.user_text  # never dropped or 0
    assert "Source: T2 document register" in prompt.user_text
    assert all(rule in prompt.system for rule in SHARED_RULES)
    assert "SampleRow" in prompt.user_text and "missing_inputs" in prompt.user_text

    unfilled = {k: v for k, v in FIXTURES.items() if k != "sheet"}
    assert "slot sheet is left unfilled (no fixture)" in harness.check(TEMPLATE, unfilled, ())
    extra = {**FIXTURES, "spare": 1}
    assert "fixture spare matches no slot" in harness.check(TEMPLATE, extra, ())
    found = harness.check(TEMPLATE, FIXTURES, ("SAMPLE rule the task needs",))
    assert found == ["required rule missing: SAMPLE rule the task needs"]
    real = replace(TEMPLATE, examples=("an example taken from a real bid",))
    assert harness.check(real, FIXTURES, ()) == ["example 1 is not SAMPLE data"]
    bad_gate = replace(TEMPLATE, gate_slots=frozenset({"nowhere"}))
    assert harness.check(bad_gate, FIXTURES, ()) == ["gate slot nowhere is not a slot"]
    blank = replace(TEMPLATE, slots=(*SLOTS, SlotSpec("note", "", "")))
    assert "slot note has no label or source" in harness.check(blank, {**FIXTURES, "note": "x"}, ())

    @dataclass
    class Careless:
        """A hand-made template that drops a slot and the shared rules."""

        template_id: str = "TPL-CARELESS"
        version: str = "1.0"
        slots: tuple[SlotSpec, ...] = SLOTS
        gate_slots: frozenset[str] = frozenset()
        rules: tuple[str, ...] = ("SAMPLE rule",)
        seen: list[str] = field(default_factory=list)

        def render(self, filled: Mapping[str, str]) -> RenderedPrompt:
            return RenderedPrompt("SAMPLE system", filled["bid"])

    found = harness.check(Careless(), FIXTURES, ())
    assert "slot sheet is not in the prompt with its label" in found
    assert f"required rule missing: {SHARED_RULES[0]}" in found


@dataclass
class Recorder:
    """Fake provider client: records the prompt and returns the queued text."""

    texts: list[str]
    seen: list[tuple[str, str]] = field(default_factory=list)

    def complete(
        self,
        connector: Connector,
        system: str,
        user_text: str,
        images: list[bytes],
        schema_name: str,
        schema: dict[str, object],
        timeout_s: int,
    ) -> ProviderResult:
        self.seen.append((system, user_text))
        return ProviderResult(self.texts.pop(0), Usage(50, 10), "sample-model")

    def chat(
        self, connector: Connector, system: str, messages: list[dict[str, str]], timeout_s: int
    ) -> ProviderResult:
        raise NotImplementedError


ANSWER = {
    "quantity": {"value": "4", "citations": []},
    "unit": "EA",
    "missing_inputs": [
        {
            "field_key": "validity",
            "why_needed": "SAMPLE reason",
            "step": "1",
            "document_hint": "SAMPLE Section 00 21 13",
        }
    ],
}


@pytest.mark.django_db
def test_b28a_template_through_gateway(team: Team) -> None:
    """The B27a gateway fills a TaskTemplate, logs its ID, version and prompt asset ID, and
    10.4 2 marks an uncited number Not verified; an Unknown gate slot stops the call."""
    bid, conn = _bid(team, "SAMPLE-B28A"), _connector().as_connector()
    client = Recorder([json.dumps(ANSWER)])
    gateway = Gateway(
        clients={Service.OLLAMA: client},
        templates={TEMPLATE.template_id: TEMPLATE},
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(team.compliance.pk), conn, True),
        post_processors={TASK.task_id: uncited_not_verified},
        require_start=False,  # B28b: tests of the gateway itself
    )
    with pytest.raises(MissingGateInputs) as stop:
        gateway.run(TASK, bid, AiInput(slots={"bid": FIXTURES["bid"]}), team.estimator)
    assert stop.value.slots == ("validity",) and client.seen == []

    slots = {"bid": FIXTURES["bid"], "validity": {"days": "60"}}  # sheet stays Unknown
    proposal = gateway.run(TASK, bid, AiInput(slots=slots), team.estimator)
    system, user_text = client.seen[0]
    assert system.startswith("Role: SAMPLE estimating assistant")
    assert "#### Estimating §3." in system and SHARED_RULES[-1] in system
    assert json.dumps(UNKNOWN_SLOT, sort_keys=True) in user_text
    payload = proposal.payload
    assert isinstance(payload, SampleRow)
    assert payload.quantity.marker == Marker.NOT_VERIFIED  # uncited number (10.4 2)
    assert proposal.marker == Marker.NOT_VERIFIED
    assert proposal.missing_inputs == ["validity: SAMPLE reason (step 1; SAMPLE Section 00 21 13)"]
    log = AiCallLog.objects.get(pk=proposal.call_log_id)
    assert (log.template_id, log.template_version, log.prompt_version) == (
        "TPL-EST-SAMPLE",
        "1.0",
        SP,
    )
    assert set(log.input_hashes) == {"bid", "sheet", "validity"}


def test_b28a_schema_parts() -> None:
    """Citations are collected for AiProposal; a cited number keeps its marker; a number is
    a decimal string, never a binary float."""
    cited = SampleRow(
        quantity=TrackedOut(value="4", citations=[CitationOut(document_id="SAMPLE-D1", page=3)]),
        unit="EA",
    )
    uncited_not_verified(cited)
    assert cited.quantity.marker == Marker.NONE
    assert citations_of(cited) == [Citation("SAMPLE-D1", "", 3, "")]
    for bad in (4.5, "four"):
        with pytest.raises(ValidationError):
            TrackedOut.model_validate({"value": bad})
    unknown = TrackedOut.model_validate({"value": None, "marker": "Unknown"})
    assert unknown.marker == Marker.UNKNOWN
