"""Shared parts of the task response schemas (10.2a "Schemas", 4D.7 1, 10.4 2). Block B28a.

Each task's own schema is a pydantic model in this package, written by the block that adds
the task; it subclasses TaskOutput and carries its rows as fields of the target record,
each a TrackedOut or text value with its citations.

TODO(design): 10.2a does not name the field that holds a task's rows; each task block names
it after its target record. 4D.7 1 gives missing_inputs.step no type: text (a step number
or name) is used.
"""

from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field, field_validator

from app.ai.contracts import Citation
from app.rules.contracts import Marker


class MissingInput(BaseModel):
    """4D.7 1: {field_key, why_needed, step, document_hint}."""

    field_key: str
    why_needed: str
    step: str
    document_hint: str

    def __str__(self) -> str:
        return f"{self.field_key}: {self.why_needed} (step {self.step}; {self.document_hint})"


class CitationOut(BaseModel):
    """A citation in a response: document ID, revision and page, or a record (10.2a)."""

    document_id: str
    revision: str = ""
    page: int | None = None
    record: str = ""

    def to_citation(self) -> Citation:
        return Citation(self.document_id, self.revision, self.page, self.record)


class TrackedOut(BaseModel):
    """A proposed Tracked value (5.1) with its citations. The value is a decimal string
    (never a binary float); null with marker Unknown when the documents do not give it."""

    value: str | None = None
    marker: Marker = Marker.NONE
    citations: list[CitationOut] = Field(default_factory=list)

    @field_validator("value")
    @classmethod
    def _decimal(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                Decimal(value)
            except InvalidOperation:
                raise ValueError(f"{value!r} is not a decimal number") from None
        return value


class TaskOutput(BaseModel):
    """Base of every task schema: the model fills missing_inputs instead of guessing (4D.7)."""

    missing_inputs: list[MissingInput] = Field(default_factory=list)


def _walk(node: object) -> list[object]:
    if isinstance(node, BaseModel):
        out: list[object] = [node]
        for name in type(node).model_fields:
            out.extend(_walk(getattr(node, name)))
        return out
    if isinstance(node, list | tuple):
        return [x for item in node for x in _walk(item)]
    return []


def uncited_not_verified(payload: BaseModel, /) -> BaseModel:
    """10.4 2: every numeric value without a citation becomes Not verified. A PostProcessor
    step; the task's own recompute (10.4 3) runs with it in that task's post-processor."""
    for node in _walk(payload):
        if isinstance(node, TrackedOut) and node.value is not None and not node.citations:
            node.marker = Marker.NOT_VERIFIED
    return payload


def citations_of(payload: BaseModel) -> list[Citation]:
    """Every citation in a validated response, in order, without repeats (AiProposal)."""
    seen: list[Citation] = []
    for node in _walk(payload):
        if isinstance(node, CitationOut) and (c := node.to_citation()) not in seen:
            seen.append(c)
    return seen
