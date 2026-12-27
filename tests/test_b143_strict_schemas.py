"""Block B143: task schemas in OpenAI's strict form (bsbugs BS-047; design 10.0 "schema:
strict JSON schema", 10.4). SAMPLE data only; no network. The rules checked here are those of
OpenAI's "Supported schemas" page, read 2026-12-27; no real service was called."""

import copy
import json
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import BaseModel

from app.ai import cfgtask, chat, helpassist
from app.ai.clients import EMPTY_HINT, strict_schema
from app.ai.tasks import TASKS

SCHEMAS: dict[str, type[BaseModel]] = {
    **{task_id: spec.task.schema for task_id, spec in TASKS.items()},
    "CHAT-01": chat.CHAT_01.schema,
    "CHAT-02": helpassist.CHAT_02.schema,
    "CFG-01": cfgtask.CFG_01.schema,
}
TYPES = {"string", "number", "boolean", "integer", "object", "array", "null"}
# The keywords the page lists, plus title and description (notes only).
KEYWORDS = {
    "type", "enum", "const", "anyOf", "$ref", "$defs", "properties", "required", "items",
    "additionalProperties", "title", "description", "minLength", "maxLength", "pattern", "format",
    "multipleOf", "maximum", "exclusiveMaximum", "minimum", "exclusiveMinimum", "minItems",
    "maxItems",
}  # fmt: skip


def _nodes(schema: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield schema
    for group in ("properties", "$defs"):
        for member in schema.get(group, {}).values():
            yield from _nodes(member)
    if "items" in schema:
        yield from _nodes(schema["items"])
    for choice in schema.get("anyOf", []):
        yield from _nodes(choice)


@pytest.mark.parametrize("task_id", sorted(SCHEMAS))
def test_b143_every_task_schema_is_strict(task_id: str) -> None:
    own = SCHEMAS[task_id].model_json_schema()
    before = copy.deepcopy(own)
    strict: Any = strict_schema(own)
    assert own == before  # the gateway hashes and checks the task's own schema
    assert strict["type"] == "object" and "anyOf" not in strict
    for node in _nodes(strict):
        assert set(node) <= KEYWORDS, node
        assert node.get("type", "object") in TYPES
        if "$ref" in node:
            assert set(node) == {"$ref"} and node["$ref"].split("/")[-1] in strict["$defs"]
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert node["required"] == list(node["properties"])
    names = [n for node in _nodes(strict) for n in node.get("properties", {})]
    assert len(names) < 5000 and len(json.dumps(strict)) < 120_000


class Part(BaseModel):
    text: str


class Sample(BaseModel):
    name: str
    note: str = ""
    count: int = 0
    part: Part | None = None
    parts: list[Part] = []


def test_b143_left_out_values_can_still_be_said() -> None:
    """A field with a default is still answered: null or "" where the task allows it. A default
    of 0 is never suggested (5.1: Unknown never becomes zero)."""
    fields: Any = strict_schema(Sample.model_json_schema())["properties"]
    assert fields["note"]["description"] == EMPTY_HINT
    assert "description" not in fields["count"] and "default" not in fields["count"]
    assert {"type": "null"} in fields["part"]["anyOf"]
    answer = '{"name": "SAMPLE", "note": "", "count": 2, "part": null, "parts": []}'
    assert Sample.model_validate_json(answer).part is None
