"""Typed input for the Purchasing work pages (B152, BS-055): each action is a title, its
fields and the service call. Values are parsed here; every rule stays in the service."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Any

from app.estimating.regpages import _date, _tracked
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

NOT_ENTERED = "not entered"


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str = "text"  # text, long, number, date, tdate, bool, int, choice, file
    choices: tuple[tuple[str, str], ...] = ()
    required: bool = True


@dataclass(frozen=True)
class Action:
    key: str
    title: str
    fields: tuple[Field, ...]
    run: Callable[[uuid.UUID, str, dict[str, Any]], object]


def options(values: Sequence[str]) -> tuple[tuple[str, str], ...]:
    return tuple((str(v), str(v)) for v in values)


def enum_field(name: str, label: str, kind: type[StrEnum], required: bool = True) -> Field:
    return Field(name, label, "choice", options([m.value for m in kind]), required)


def one(field: Field, text: str) -> object:
    if field.kind == "number":
        found = _tracked(text, "entered on the purchasing page", field.label, False, False)
        return found if found is not None else Tracked.unknown(NOT_ENTERED)
    if field.kind == "tdate":
        day = _date(text, field.label)
        if day is None:
            return TrackedDate.unknown(NOT_ENTERED)
        return TrackedDate(
            day, Marker.NONE, source_ref="entered on the purchasing page", as_of=date.today()
        )
    if field.kind == "date":
        return _date(text, field.label)
    if field.kind == "bool":
        return bool(text)
    if field.kind == "int":
        if not text.isdecimal():
            raise ValueError(f"{field.label}: enter a whole number")
        return int(text)
    return text


def parse(action: Action, data: dict[str, str]) -> dict[str, Any]:
    """The values of the filled fields; a required blank one is refused."""
    out: dict[str, Any] = {}
    for field in action.fields:
        text = data.get(field.name, "").strip()
        if not text and field.kind not in ("bool", "number", "tdate"):
            if field.required:
                raise ValueError(f"{field.label}: required")
            continue
        out[field.name] = one(field, text)
    return out
