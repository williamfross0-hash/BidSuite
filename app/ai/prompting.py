"""10.2a dynamic prompt templates and the shared template test harness. Block B28a.

TaskTemplate satisfies app.ai.contracts.PromptTemplate: one in-code template per task ID,
built from the 10.2a parts (clear task and role, labelled context slots, rules, output
format, SAMPLE-only examples) and the task's 10.2 prompt-asset sections. Harness satisfies
app.ai.contracts.TemplateHarness. Each task block writes its template and a test that runs
Harness().check(...) on it with synthetic fixtures (10.2a "Testing").

TODO(design): 10.2a lists "Output format: the task's JSON schema" in the template, and its
closing note says the provider client places the schema as the connector's mode needs. The
template names the schema and its fields; the client sends the full JSON schema (B65), so it
is not written twice.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.ai.contracts import UNKNOWN_SLOT, PromptTemplate, RenderedPrompt, SlotSpec
from app.ai.prompts import SHARED_RULES, asset_text

SAMPLE = "SAMPLE"  # every example is built from synthetic fixtures (10.2a "Examples")


@dataclass(frozen=True)
class TaskTemplate:
    template_id: str
    version: str
    role: str  # the role the model plays
    task: str  # the one task, stated plainly
    system_prompt_id: str  # 10.2 asset sections, e.g. "estimating@10.1:§3,§4"
    schema: type[BaseModel]
    slots: tuple[SlotSpec, ...]
    gate_slots: frozenset[str] = frozenset()
    task_rules: tuple[str, ...] = ()  # rules specific to the task (e.g. Takeoff §3 counting)
    examples: tuple[str, ...] = field(default=())

    @property
    def rules(self) -> tuple[str, ...]:
        """The shared rules (10.2, 4D.7), then the task's own."""
        return SHARED_RULES + self.task_rules

    def render(self, filled: Mapping[str, str]) -> RenderedPrompt:
        """filled: every slot name to its JSON text; a missing or extra slot is refused."""
        names = [s.name for s in self.slots]
        missing = [n for n in names if n not in filled]
        extra = sorted(set(filled) - set(names))
        if missing or extra:
            raise ValueError(f"{self.template_id}: unfilled {missing}, unknown {extra}")
        rules = "\n".join(f"{i}. {rule}" for i, rule in enumerate(self.rules, 1))
        system = (
            f"Role: {self.role}\nTask: {self.task}\n\n"
            f"{asset_text(self.system_prompt_id)}\n\nRules:\n{rules}"
        )
        context = "\n\n".join(
            f"## {s.label}\nSource: {s.source}\nSlot: {s.name}\n{filled[s.name]}"
            for s in self.slots
        )
        fields = ", ".join(self.schema.model_fields)
        parts = [
            f"# Context\n\n{context}",
            f"# Output format\n\nReturn one JSON object that matches the "
            f"{self.schema.__name__} schema (fields: {fields}).",
        ]
        parts += [f"# Example ({SAMPLE} data only)\n\n{ex}" for ex in self.examples]
        return RenderedPrompt(system, "\n\n".join(parts))


def fill(template: PromptTemplate, values: Mapping[str, object]) -> dict[str, str]:
    """Each slot's JSON text as the gateway fills it: a missing or None value becomes
    UNKNOWN_SLOT (10.2a, 4D.7 2), never dropped or 0."""
    out: dict[str, str] = {}
    for slot in template.slots:
        value = values.get(slot.name)
        out[slot.name] = json.dumps(
            UNKNOWN_SLOT if value is None else value, sort_keys=True, default=str
        )
    return out


class Harness:
    """The shared template test harness (10.2a "Testing"). check() returns every problem;
    an empty list passes."""

    def check(
        self,
        template: PromptTemplate,
        fixtures: Mapping[str, object],
        required_rules: tuple[str, ...],
    ) -> list[str]:
        problems: list[str] = []
        names = [s.name for s in template.slots]
        if not template.template_id or not template.version:
            problems.append("the template has no ID or version")
        if len(set(names)) != len(names):
            problems.append("a slot name is used twice")
        for slot in template.slots:
            if slot.name not in fixtures:
                problems.append(f"slot {slot.name} is left unfilled (no fixture)")
            if not slot.label.strip() or not slot.source.strip():
                problems.append(f"slot {slot.name} has no label or source")
        problems += [f"fixture {k} matches no slot" for k in sorted(set(fixtures) - set(names))]
        problems += [
            f"gate slot {g} is not a slot" for g in sorted(template.gate_slots - set(names))
        ]
        filled = fill(template, fixtures)
        try:
            prompt = template.render(filled)
        except Exception as exc:  # noqa: BLE001 (any failure to render is a problem)
            return [*problems, f"render failed: {exc}"]
        for slot in template.slots:
            if filled[slot.name] not in prompt.user_text or slot.label not in prompt.user_text:
                problems.append(f"slot {slot.name} is not in the prompt with its label")
        for rule in dict.fromkeys(SHARED_RULES + required_rules):
            if rule not in template.rules:
                problems.append(f"required rule missing: {rule}")
            elif rule not in prompt.system:
                problems.append(f"rule not in the system prompt: {rule}")
        examples: tuple[str, ...] = getattr(template, "examples", ())
        problems += [
            f"example {i} is not {SAMPLE} data"
            for i, ex in enumerate(examples, 1)
            if SAMPLE not in ex
        ]
        return problems
