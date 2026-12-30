"""Custom takeoff columns (design 8.9.4, 4D.3; block T13a; the first part of AT-T42).

A company's extra Takeoff Detail columns, one ordered list kept as a Setting by
Administrators: save_columns() makes a new version each time, with a reason. A bid copies
the list when its takeoff intake is completed (copy_to_bid); a later company change does not
alter the copy. missing() and add_missing() are the button for a bid whose intake was completed
earlier (design owner, 2026-12-30): they add what the bid lacks and change nothing it has.

A column is {"name", "kind"}, with "choices" for a Choice ({"item"} and, when given,
"package" and "number") and "formula" for a Formula (app.takeoff.formulas).
"""

import csv
import io
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction

from app.core.audit import audit_context
from app.core.companysettings import AnyUser, SettingRefused, _admin
from app.core.models import User
from app.estimating.models import Bid
from app.takeoff import formulas
from app.takeoff.formulas import FormulaRefused
from app.takeoff.models import (
    COLUMN_KINDS,
    TEXT_COLUMNS,
    BidTakeoffColumns,
    TakeoffColumnsVersion,
)

FIELDS = ("name", "kind", "choices", "formula")
MOST_COLUMNS, MOST_CHOICES, MOST_NAME, MOST_ITEM, MOST_BYTES = 30, 1000, 40, 100, 1_000_000
# Names the grid, the workbook, the exports or a formula already use.
TAKEN = {
    *(n.replace("_", " ") for n in TEXT_COLUMNS),
    *(n.casefold() for n in formulas.BUILT_IN),
    "item id", "package", "description", "location", "layer", "tag", "quantity with waste",
    "raw quantity", "unit", "confidence", "sheet", "method", "parent item id",
    "measurement method", "units per purchase unit", "rounded purchase quantity", "how entered",
    "linked rfi id",
}  # fmt: skip


class ColumnRefused(ValueError):
    """A custom column cannot be kept; the message says why."""


def _text(raw: object, what: str, most: int) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ColumnRefused(f"{what} is text")
    text = " ".join(raw.split())
    if len(text) > most:
        raise ColumnRefused(f"keep {what} to {most} characters")
    return text


def number(raw: str) -> Decimal | None:
    """A typed number, with or without thousands commas; None when it is not one."""
    text = raw.strip()
    if re.fullmatch(r"[-+]?\d{1,3}(,\d{3})+(\.\d*)?", text):
        text = text.replace(",", "")
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() and abs(value) < Decimal(10) ** 14 else None


def _choice(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict) or set(raw) - {"item", "package", "number"}:
        raise ColumnRefused("a choice is an item with an optional package and number")
    item = _text(raw.get("item"), "a choice", MOST_ITEM)
    if not item:
        raise ColumnRefused("a choice needs its item")
    package = _text(raw.get("package"), "a choice's package", 9).rstrip("-").upper()
    if package and not (len(package) <= 8 and package.isascii() and package.isalnum()):
        raise ColumnRefused(f"{item}: the package prefix is 1 to 8 of A-Z and 0-9, or blank")
    typed = _text(raw.get("number"), "a choice's number", 40)
    value = number(typed) if typed else None
    if typed and value is None:
        raise ColumnRefused(f"{item}: {typed} is not a number")
    out = {"item": item, "package": package, "number": "" if value is None else f"{value:f}"}
    return {k: v for k, v in out.items() if v}


def _choices(raw: object, name: str) -> list[dict[str, str]]:
    if not isinstance(raw, list) or not raw:
        raise ColumnRefused(f"{name}: enter at least one choice")
    if len(raw) > MOST_CHOICES:
        raise ColumnRefused(f"{name}: at most {MOST_CHOICES} choices")
    out, seen = [_choice(c) for c in raw], set()
    for c in out:
        key = (c["item"].casefold(), c.get("package", ""))
        if key in seen:
            where = f" for {key[1]}" if key[1] else ""
            raise ColumnRefused(f"{name}: {c['item']} is listed twice{where}")
        seen.add(key)
    return out


def clean_column(raw: object) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) - set(FIELDS):
        raise ColumnRefused("a column is a name, a kind, and its choices or its formula")
    name = _text(raw.get("name"), "the column's name", MOST_NAME)
    if not name:
        raise ColumnRefused("enter the column's name")
    if not re.fullmatch(formulas.NAME, name):
        raise ColumnRefused("a column's name is letters, digits and spaces, a letter first")
    if found := formulas.forbidden(name):
        raise ColumnRefused(f"{name}: a takeoff column never holds money: it contains {found}")
    if name.casefold() in TAKEN:
        raise ColumnRefused(f"BidSuite has a column or a value named {name} already")
    kind = raw.get("kind")
    if kind not in COLUMN_KINDS:
        raise ColumnRefused(f"{name}: choose its kind: {', '.join(COLUMN_KINDS)}")
    out: dict[str, Any] = {"name": name, "kind": kind}
    if kind == "Choice":
        out["choices"] = _choices(raw.get("choices"), name)
    elif raw.get("choices"):
        raise ColumnRefused(f"{name}: only a Choice column has choices")
    if kind == "Formula":
        try:
            out["formula"] = formulas.parse(str(raw.get("formula") or "")).text
        except FormulaRefused as e:
            raise ColumnRefused(f"{name}: {e}") from None
    elif raw.get("formula"):
        raise ColumnRefused(f"{name}: only a Formula column has a formula")
    return out


def clean_columns(raw: object) -> list[dict[str, Any]]:
    """The one stored form of the list; every formula may name only the 8.9.4 values and the
    list's Number and Choice columns."""
    if not isinstance(raw, list) or len(raw) > MOST_COLUMNS:
        raise ColumnRefused(f"at most {MOST_COLUMNS} columns")
    out = [clean_column(c) for c in raw]
    kinds: dict[str, str] = {}
    for c in out:
        if c["name"].casefold() in kinds:
            raise ColumnRefused(f"two columns are named {c['name']}; each needs its own name")
        kinds[c["name"].casefold()] = c["kind"]
    usable = {n.casefold() for n in formulas.BUILT_IN}
    usable |= {n for n, kind in kinds.items() if kind in ("Number", "Choice")}
    for c in out:
        if c["kind"] == "Formula":
            if wrong := sorted(formulas.parse(c["formula"]).names - usable):
                raise ColumnRefused(
                    f"{c['name']}: its formula uses {wrong[0]}, which is not a Number or Choice "
                    f"column or one of {', '.join(formulas.BUILT_IN)}"
                )
    return out


def choices_from_csv(data: bytes) -> list[dict[str, str]]:
    """Choice items from a CSV file of item, package (optional) and number (optional). A first
    row that says item is the heading."""
    if len(data) > MOST_BYTES:
        raise ColumnRefused("the file is larger than 1 MB")
    try:
        rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True))
    except UnicodeDecodeError, csv.Error:
        raise ColumnRefused("the file is not a CSV file in UTF-8") from None
    out = []
    for n, row in enumerate(rows, start=1):
        cells = [cell.strip() for cell in row]
        if not any(cells) or (n == 1 and cells[0].casefold() == "item"):
            continue
        if any(cells[3:]):
            raise ColumnRefused(f"row {n} has more than item, package and number")
        try:
            out.append(_choice(dict(zip(("item", "package", "number"), cells, strict=False))))
        except ColumnRefused as e:
            raise ColumnRefused(f"row {n}: {e}") from None
    if not out:
        raise ColumnRefused("the file has no items")
    return out


def choices_as_csv(choices: list[dict[str, str]]) -> str:
    out = io.StringIO()
    rows = [[c["item"], c.get("package", ""), c.get("number", "")] for c in choices]
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def latest() -> TakeoffColumnsVersion | None:
    return TakeoffColumnsVersion.objects.select_related("created_by").order_by("-version").first()


@transaction.atomic
def save_columns(
    user: AnyUser, columns: object, *, reason: str, base: int
) -> TakeoffColumnsVersion:
    """Save the company's list as a new version. base is the version the person was looking
    at (0 = none yet): refused when someone else has saved since."""
    me = _admin(user)
    assert isinstance(user, User)  # _admin lets only accounts through  # noqa: S101
    try:
        cleaned = clean_columns(columns)
    except ColumnRefused as e:
        raise SettingRefused(str(e)) from None
    if not (reason := reason.strip()):
        raise SettingRefused("enter a reason")
    old = latest()
    number_now = old.version if old else 0
    if base != number_now:
        raise SettingRefused(
            f"the columns were changed by someone else (now version {number_now}); "
            "look at them again before saving",
            409,
        )
    if (old.columns if old else []) == cleaned:
        raise SettingRefused("nothing was changed")
    with audit_context(person=me, reason=reason):
        return TakeoffColumnsVersion.objects.create(
            version=number_now + 1, columns=cleaned, reason=reason, created_by=user
        )


def copy_to_bid(bid: Bid, *, by: User) -> BidTakeoffColumns | None:
    """The bid's own copy of the company's columns; one it already has is left as it is."""
    held = BidTakeoffColumns.objects.filter(bid=bid).first()
    version = latest()
    if held is not None or version is None or not version.columns:
        return held
    return BidTakeoffColumns.objects.create(
        bid=bid, columns=version.columns, company_version=version, created_by=by
    )


def of_bid(bid: Bid) -> list[dict[str, Any]]:
    held = BidTakeoffColumns.objects.filter(bid=bid).first()
    return list(held.columns) if held else []


def missing(bid: Bid) -> list[dict[str, Any]]:
    """The company's columns, by name, that the bid does not have."""
    have, version = {c["name"].casefold() for c in of_bid(bid)}, latest()
    held = version.columns if version else []
    return [c for c in held if c["name"].casefold() not in have]


@transaction.atomic
def add_missing(bid: Bid, *, by: User) -> list[str]:
    """Add the company's columns the bid lacks after its own; returns their names."""
    version, new = latest(), missing(bid)
    if version is None or not new:
        return []
    row = BidTakeoffColumns.objects.select_for_update().filter(bid=bid).first()
    if row is None:
        row = BidTakeoffColumns(bid=bid, company_version=version, created_by=by)
    row.columns = clean_columns([*row.columns, *new])
    row.updated_by = by
    with audit_context(person=str(by.pk), reason="Company takeoff columns added to this bid"):
        row.save()
    return [c["name"] for c in new]
