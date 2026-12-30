"""The custom columns' values on the takeoff lines (design 8.9.4, 5.1; block T13b; AT-T42).

A bid's columns are its own copy (app.takeoff.customcolumns). A TakeoffValue holds what a
person entered for one line in one column; a Formula column stores nothing: shown() works it
out each time from the line and its Number and Choice values. A blank is not a value: a blank
Number is Unknown in a formula, never 0.

save() takes one page of typed cells. All are kept or none; a cell someone else has changed
since the page was opened is refused, never overwritten. carry() gives a line made from
another line (measured again, split, copied, changed) the same values.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.grids import tracked_text
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate
from app.takeoff import customcolumns, formulas
from app.takeoff.detail import quantity_with_waste
from app.takeoff.models import DetailLine, SupersededLine, TakeoffValue

YES, MOST_TEXT = "Yes", 500


class ValueRefused(ValueError):
    """What was typed cannot be kept; the message says why."""


@dataclass(frozen=True)
class Cell:
    column: dict[str, Any]
    text: str  # as entered, in the form it is typed in; "" = blank
    value: Tracked | None  # a Number's or a Formula's value; None for the other kinds

    @property
    def shown(self) -> str:
        """In words: Unknown for a formula or a number with no value, never 0."""
        return tracked_text(self.value) if self.value is not None else self.text


def _tracked(row: object, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def choices_for(column: dict[str, Any], package: str) -> list[dict[str, str]]:
    """The items offered on a line of this package; its own item comes before the general one
    of the same name."""
    offered = [c for c in column["choices"] if c.get("package", "") in ("", package)]
    out: dict[str, dict[str, str]] = {}
    for c in offered:
        if c["item"].casefold() not in out or c.get("package"):
            out[c["item"].casefold()] = c
    return list(out.values())


def _choice(column: dict[str, Any], package: str, item: str) -> dict[str, str] | None:
    found = (c for c in choices_for(column, package) if c["item"].casefold() == item.casefold())
    return next(found, None)


def _text(row: TakeoffValue | None, kind: str) -> str:
    if row is None:
        return ""
    if kind == "Number":
        value = _tracked(row, "number").value
        return "" if value is None else f"{value.normalize():f}"
    if kind == "Date":
        day: TrackedDate = getattr(row, "day")  # noqa: B009
        return day.value.isoformat() if day.value is not None else ""
    return row.text


def _operands(line: DetailLine, columns: list[dict[str, Any]],
              held: dict[str, TakeoffValue]) -> dict[str, Tracked]:  # fmt: skip
    """What a formula may name on this line (8.9.4), by casefolded name."""
    m = line.measurement
    out = {
        "quantity": _tracked(line, "raw_quantity"),
        "quantitywithwaste": quantity_with_waste(line),
        "waste": _tracked(line, "waste"),
        "depth": _tracked(m, "depth")
        if m is not None and m.tool == "Volume"
        else Tracked.unknown("the line has no depth"),
    }
    for c in columns:
        row, name = held.get(c["name"]), c["name"]
        if c["kind"] == "Number" and row is not None:
            out[name.casefold()] = _tracked(row, "number")
        elif c["kind"] == "Choice" and row is not None and row.text:
            found = _choice(c, line.package, row.text)
            given = found.get("number") if found else None
            out[name.casefold()] = (
                Tracked(Decimal(given), Marker.NONE, source_ref=f"{name}: {row.text}")
                if given
                else Tracked.unknown(f"{row.text} has no number")
            )
    return out


def rows_for(bid: Bid, lines: Iterable[DetailLine]) -> dict[int, list[Cell]]:
    """Every custom column of each line, by the line's pk, in the columns' order."""
    columns = customcolumns.of_bid(bid)
    lines = list(lines)
    if not columns:
        return {line.pk: [] for line in lines}
    held: dict[int, dict[str, TakeoffValue]] = {}
    for row in TakeoffValue.objects.filter(line__bid=bid, line__in=[ln.pk for ln in lines]):
        held.setdefault(row.line_id, {})[row.column] = row
    worked = {c["name"]: formulas.parse(c["formula"]) for c in columns if c["kind"] == "Formula"}
    out = {}
    for line in lines:
        mine = held.get(line.pk, {})
        operands = _operands(line, columns, mine) if worked else {}
        cells = []
        for c in columns:
            name, kind = c["name"], c["kind"]
            value, text = None, _text(mine.get(name), kind)
            if kind == "Formula":
                value = worked[name].evaluate(operands)
            elif kind == "Number":
                row_held = mine.get(name)
                value = (_tracked(row_held, "number") if row_held is not None
                         else Tracked.unknown("not entered"))  # fmt: skip
            cells.append(Cell(c, text, value))
        out[line.pk] = cells
    return out


def _read(line: DetailLine, column: dict[str, Any], typed: str) -> dict[str, Any]:
    """The typed text as the fields of a TakeoffValue."""
    name, kind, text = column["name"], column["kind"], " ".join(typed.split())
    blank = f"{name} not entered"
    out: dict[str, Any] = {
        "text": "",
        "number": Tracked.unknown(blank),
        "day": TrackedDate(None, Marker.UNKNOWN, reason=blank),
    }
    if not text:
        return out
    if kind == "Number":
        value = customcolumns.number(text)
        if value is None:
            raise ValueRefused(f"{name}: {text} is not a number")
        if value != value.quantize(Decimal("0.0001")):
            raise ValueRefused(f"{name}: at most 4 decimal places")
        out["number"] = (
            Tracked(value, Marker.NONE, source_ref="typed")
            if value
            else Tracked.known_zero("0 typed")
        )
    elif kind == "Date":
        try:
            out["day"] = TrackedDate(date.fromisoformat(text), Marker.NONE)
        except ValueError:
            raise ValueRefused(f"{name}: enter a date as year-month-day") from None
    elif kind == "Choice":
        found = _choice(column, line.package, text)
        if found is None:
            raise ValueRefused(f"{name}: {text} is not a choice for {line.package}")
        out["text"] = found["item"]
    elif kind == "Checkmark":
        if text != YES:
            raise ValueRefused(f"{name}: ticked or not ticked")
        out["text"] = YES
    elif len(text) > MOST_TEXT:
        raise ValueRefused(f"{name}: keep it to {MOST_TEXT} characters")
    else:
        out["text"] = text
    return out


@dataclass(frozen=True)
class Typed:
    line: int  # the line's pk
    column: str
    was: str  # what the page showed
    now: str


def save(bid: Bid, typed: Iterable[Typed], *, by: User) -> tuple[int, dict[tuple[int, str], str]]:
    """Keep the changed cells. Returns how many changed, and why each refused cell was; when
    there is one refused nothing is kept."""
    changed = [t for t in typed if t.was != " ".join(t.now.split())]
    columns = {c["name"]: c for c in customcolumns.of_bid(bid) if c["kind"] != "Formula"}
    refused: dict[tuple[int, str], str] = {}
    with transaction.atomic():
        lines = {
            ln.pk: ln
            for ln in DetailLine.objects.select_for_update(of=("self",))
            .filter(bid=bid, pk__in={t.line for t in changed})
            .order_by("pk")
        }
        gone = set(SupersededLine.objects.filter(line__in=lines).values_list("line_id", flat=True))
        held = {
            (v.line_id, v.column): v for v in TakeoffValue.objects.filter(line__in=lines.keys())
        }
        with audit_context(person=str(by.pk), reason="Custom takeoff columns (8.9.4)"):
            for t in changed:
                key, line, column = (t.line, t.column), lines.get(t.line), columns.get(t.column)
                if line is None or column is None:
                    raise ValueRefused("the line or the column is not on this bid")
                row = held.get(key)
                try:
                    if line.pk in gone:
                        raise ValueRefused(f"{line.item_id} is superseded and cannot be changed")
                    if _text(row, column["kind"]) != t.was:
                        raise ValueRefused(f"{t.column} was changed by someone else; look again")
                    fields = _read(line, column, t.now)
                except ValueRefused as e:
                    refused[key] = str(e)
                    continue
                if row is None:
                    row = TakeoffValue(line=line, column=t.column, created_by=by)
                else:
                    row.updated_by = by
                for name, value in fields.items():
                    setattr(row, name, value)
                row.save()
        if refused:
            transaction.set_rollback(True)
    return (0 if refused else len(changed)), refused


def carry(old: DetailLine, new: DetailLine, *, by: User) -> None:
    """Give a line made from another line the values entered on it. A choice that the new
    line's package does not offer is left blank."""
    columns = {c["name"]: c for c in customcolumns.of_bid(new.bid)}
    for row in TakeoffValue.objects.filter(line=old).order_by("pk"):
        column = columns.get(row.column)
        if column is None:
            continue
        if column["kind"] == "Choice" and _choice(column, new.package, row.text) is None:
            continue
        copy = TakeoffValue(line=new, column=row.column, text=row.text, created_by=by)
        for name in ("number", "day"):
            setattr(copy, name, getattr(row, name))
        copy.save()
