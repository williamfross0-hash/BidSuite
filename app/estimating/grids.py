"""Bid register grids (design 7.4c T2 and T3, 11.6 grid rules; block B19a).

A Grid describes one 7.4c table: its Word columns in Word order (header text exact), the
column kinds and how each is entered. The same engine pages, sorts and filters in the
database (11.6), edits one row at a time and exports a CSV with the Word headers. B19b
adds T8 and T1 (app/estimating/registers.py) with register(), and the column kinds money,
items and unit, references to another register, and a per-grid row check. B20b adds T5
(app/estimating/estimategrid.py) with the kinds tracked (5.1 input with Not applicable and
Known zero) and formula (read-only, worked out by the grid's own save hook, formula shown).

Rules built here:
- rows are never deleted (Stamped.delete refuses); IDs are typed once and never changed;
- blank text is "not entered"; a blank rank or lead time is Unknown, never 0;
- references (Superseded By, Changed By Addendum, Back-Scheduled From) must be IDs of the
  same bid; Owner must be on the bid team; files must be the bid's own (B13a);
- every save goes through Django's save() (change log and bid revision, B12a, B18b).

TODO(design): 7.4c gives no ID format for Doc ID or Event ID: typed by the user, unique per
bid, never changed after the first save.
TODO(design): "Grids edit and export" names no export format; openpyxl is not a project
dependency (pyproject is outside app/estimating/), so the export is CSV with the Word
headers; the Product 3 template workbook export is the exports block's (7.9).
TODO(design): 11.6 gives no page size: PAGE_SIZE = 50.
TODO(design): T3 lead time 0 days would be Known zero, which needs a reason the grid does
not ask for: 0 is refused (blank = Unknown).
"""

import zoneinfo
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, time
from decimal import Decimal
from typing import Any

from django.core.exceptions import FieldDoesNotExist
from django.core.paginator import Page, Paginator
from django.db import IntegrityError, transaction
from django.db.models import Model, QuerySet

from app.core.companysettings import business_unit_choices
from app.core.export import safe_cell
from app.core.models import BidFile, BusinessUnit, Item, User
from app.estimating.models import (
    CALENDAR_EVENTS,
    MARKINGS,
    VECTOR_OR_RASTER,
    Bid,
    CalendarEvent,
    Document,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

PAGE_SIZE = 50
KEY_SEP = " | "  # joins the IDs of a several-ID row key (Grid.keys, B54c)
LEAD_DAYS_SOURCE = "Entered on the bid calendar (T3)"
TEXT_KINDS = frozenset({"text", "tz", "ref"})
UNSORTED_KINDS = frozenset({"items"})
NUMBER_KINDS = frozenset({"rank", "days", "money"})  # formatted here, never a formula
TRACKED_KINDS = frozenset({"days", "money", "tracked", "formula"})  # sort on <name>_value
NOT_APPLICABLE = "not applicable:"
KNOWN_ZERO = "known zero:"


class GridInputError(Exception):
    """A row was refused. errors maps a column name (or "" for the row) to a message."""

    def __init__(self, errors: Mapping[str, str]) -> None:
        super().__init__("; ".join(f"{k or 'row'}: {v}" for k, v in errors.items()))
        self.errors = dict(errors)


@dataclass(frozen=True)
class Column:
    """One template column. kind: text, choice, date, time, tz, rank (integer, Unknown
    allowed), days (Tracked whole days), money (Tracked, B19b), ref (an ID of the same
    bid in this grid, or in target's register), person (bid team), file (a B13a file of
    the bid), unit (a company business unit, B19b) or items (Item IDs of the bid, kept in
    the link table target, whose rows point back with related name "item_links", B19b)."""

    name: str
    header: str
    kind: str = "text"
    choices: tuple[str, ...] = ()
    required: bool = False
    export: bool = True  # False for system columns (7.4c: not exported)
    target: type[Model] | None = None  # ref: another register; items: the link table
    target_id: str = ""  # ref: the ID column of target
    formula: str = ""  # formula: the formula as shown in the grid (7.6, B20b)
    read: Callable[[Any], str] | None = None  # a cell reader for a derived column (B20b)
    offered: Callable[[], tuple[str, ...]] | None = None  # choice: read when shown (B160)
    listed: bool = True  # False: an input on the row form only, not a grid column (B20b)


@dataclass(frozen=True)
class Grid:
    key: str
    template: str  # Product 3 template ID
    title: str
    model: type[Model]
    columns: tuple[Column, ...]  # the first column is the row ID
    initial: Callable[[Bid], dict[str, str]] = field(default=lambda bid: {})
    prepare: Callable[[Any], None] = field(default=lambda row: None)
    check: Callable[[dict[str, Any]], dict[str, str]] = field(default=lambda values: {})
    # save(bid, user, row_id, values, row) replaces the generic save (B20b: T5 lines are saved
    # through estimate.save_line, which works out every formula column).
    save: Callable[[Bid, User, str, dict[str, Any], Any], Any] | None = None
    prefetch: tuple[str, ...] = ()  # related rows a reader uses, one query per page (B22)
    # scope(bid) -> extra filter for the grid's rows (B24b: T10 shows the latest version only)
    scope: Callable[[Bid], dict[str, Any]] = field(default=lambda bid: {})
    # keys: the ID columns of a table keyed by several IDs; the row ID is their values
    # joined by KEY_SEP (B54c: quote_scope_item, quote_flowdown_exception, quote_distribution)
    keys: tuple[str, ...] = ()
    # annotate() -> database annotations a reader uses, in the page's one query (B54c)
    annotate: Callable[[], dict[str, Any]] = field(default=lambda: {})
    # preload(rows): read per-page data once before cells are shown (B55c1: T7 ROM check)
    preload: Callable[[Sequence[Any]], None] = field(default=lambda rows: None)
    # notices(bid) -> warnings shown above the grid, no release check (B81b: 7.10 form fill
    # review warnings on the Package index)
    notices: Callable[[Bid], list[str]] = field(default=lambda bid: [])

    # after(bid, user): what follows a save of the generic path (B136: T6 → T10)
    after: Callable[[Bid, User], None] = field(default=lambda bid, user: None)

    def of(self, bid: Bid) -> QuerySet[Any]:
        """The bid's rows of this grid (before any filter or sort)."""
        qs = self.model._default_manager.filter(bid=bid, **self.scope(bid))
        extra = self.annotate()
        return qs.annotate(**extra) if extra else qs

    @property
    def id_column(self) -> Column:
        return self.columns[0]

    @property
    def key_names(self) -> tuple[str, ...]:
        return self.keys or (self.id_column.name,)

    def ident(self, row: Any) -> str:
        """The row ID used in the row page's URL."""
        return KEY_SEP.join(str(getattr(row, n)) for n in self.key_names)

    def lookup(self, row_id: str) -> dict[str, str] | None:
        """The key filter for a row ID, or None when it has the wrong number of parts."""
        parts = row_id.split(KEY_SEP, len(self.key_names) - 1)
        return dict(zip(self.key_names, parts, strict=True)) if len(parts) == len(
            self.key_names
        ) else None  # fmt: skip

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)


GRIDS: dict[str, Grid] = {}


def register(grid: Grid) -> Grid:
    GRIDS[grid.key] = grid
    return grid


# ---- reading --------------------------------------------------------------------------


def _order_field(col: Column) -> str:
    if col.kind in TRACKED_KINDS and col.read is None:
        return f"{col.name}_value"
    return {"person": f"{col.name}__username", "file": f"{col.name}__name",
            "unit": f"{col.name}_id"}.get(col.kind, col.name)  # fmt: skip


def rows(grid: Grid, bid: Bid, params: Mapping[str, str]) -> QuerySet[Any]:
    """The bid's rows, filtered (f_<column>) and sorted (sort=<column> or -<column>) in
    the database. Text columns filter on "contains" (case-insensitive), choices exactly."""
    qs = grid.of(bid)
    for col in grid.columns:
        wanted = (params.get(f"f_{col.name}") or "").strip()
        derived = col.read is not None and col.kind != "items"  # items: a shown reader (B21b)
        if not wanted or not col.listed or derived:  # derived: not filtered
            continue
        if col.kind == "choice":
            qs = qs.filter(**{col.name: wanted})
        elif col.kind in TEXT_KINDS:
            qs = qs.filter(**{f"{col.name}__icontains": wanted})
        elif col.kind == "unit":
            qs = qs.filter(**{f"{col.name}_id": wanted})
        elif col.kind == "items":
            links = col.target._default_manager.filter(  # type: ignore[union-attr]
                bid=bid, item_id__icontains=wanted
            )
            qs = qs.filter(**{f"{grid.id_column.name}__in": links.values(grid.id_column.name)})
    sort = params.get("sort") or ""
    sort_col = grid.column(sort.lstrip("-"))
    order = grid.id_column.name
    derived = sort_col is not None and sort_col.read is not None and not _is_field(grid, sort)
    if (
        sort_col is not None
        and sort_col.listed
        and sort_col.kind not in UNSORTED_KINDS
        and not derived  # a reader with no column of its own is never sorted (B22)
    ):
        order = ("-" if sort.startswith("-") else "") + _order_field(sort_col)
    related = _related(grid)
    if related:  # select_related() with no names is deprecated (Django 6.1)
        qs = qs.select_related(*related)
    qs = qs.order_by(order, grid.id_column.name)
    if any(c.kind == "items" for c in grid.columns):
        qs = qs.prefetch_related("item_links")
    return qs.prefetch_related(*grid.prefetch)


def _is_field(grid: Grid, name: str) -> bool:
    try:
        grid.model._meta.get_field(name.lstrip("-"))
    except FieldDoesNotExist:
        return False
    return True


def _related(grid: Grid) -> list[str]:
    return [c.name for c in grid.columns if c.kind in ("person", "file")]


def page(grid: Grid, bid: Bid, params: Mapping[str, str]) -> Page[Any]:
    return Paginator(rows(grid, bid, params), PAGE_SIZE).get_page(params.get("page"))


def tracked_text(t: Tracked) -> str:
    """A Tracked cell (B20b): the marker in words when there is no value, Not verified and
    Known zero written after the value; never 0 for Unknown (5.1, 11.6 accessibility)."""
    if t.value is None:
        return str(t.marker.value)
    text = f"{t.value.normalize():f}"
    if t.marker in (Marker.NOT_VERIFIED, Marker.KNOWN_ZERO):
        return f"{text} ({t.marker.value})"
    return text


def tracked_input(t: Tracked) -> str:
    """A Tracked value as typed on the row form (the inverse of _parse for kind tracked)."""
    if t.marker is Marker.UNKNOWN:
        return ""
    if t.marker is Marker.NOT_APPLICABLE:
        return f"Not applicable: {t.reason}"
    if t.marker is Marker.KNOWN_ZERO:
        return f"Known zero: {t.reason}"
    return "" if t.value is None else f"{t.value.normalize():f}"


def source(row: Any, col: Column) -> str:
    """Where a formula cell's value came from, or why it is Unknown (shown on the row form)."""
    t = getattr(row, col.name, None)  # None: a reader with no column of its own (B22)
    if not isinstance(t, Tracked):  # a derived text cell (T5 Unit)
        return ""
    parts = [t.source_ref or "", f"as of {t.as_of.isoformat()}" if t.as_of else "", t.reason]
    return "; ".join(p for p in parts if p)


def cell(row: Any, col: Column) -> str:
    """A cell as shown on the page and written to the export."""
    if col.read is not None:
        return col.read(row)
    if col.kind in ("tracked", "formula"):
        return tracked_text(getattr(row, col.name))
    if col.kind == "rank":
        value = getattr(row, col.name)
        return "Unknown" if value is None else str(value)
    if col.kind in ("days", "money"):
        t: Tracked = getattr(row, col.name)
        return str(t.marker.value) if t.value is None else f"{t.value.normalize():f}"
    if col.kind == "unit":
        return str(getattr(row, f"{col.name}_id") or "")
    if col.kind == "items":  # prefetched by rows()
        return item_ids_text(row)
    value = getattr(row, col.name)
    if value is None:
        return ""
    if col.kind == "person":
        return str(value.username)
    if col.kind == "file":
        return f"{value.name} (revision {value.revision})"
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value)


def item_ids_text(row: Any) -> str:
    """A row's linked Item IDs, sorted, joined by "; " (B19b)."""
    return "; ".join(sorted(link.item_id for link in row.item_links.all()))


def raw(row: Any, col: Column) -> str:
    """A cell as the edit form's initial value (an items column: its Item IDs only, even
    when a reader shows more in the grid, B21b)."""
    if col.kind == "items":
        return item_ids_text(row)
    if col.kind == "tracked" and col.read is None:
        return tracked_input(getattr(row, col.name))
    if col.kind in ("person", "file", "unit"):
        value = getattr(row, f"{col.name}_id")
        return "" if value is None else str(value)
    if col.kind in ("rank", "days", "money"):
        text = cell(row, col)
        return "" if text == "Unknown" else text
    if col.kind == "date" and col.read is not None:  # shown text is not the input (B22)
        day = getattr(row, col.name)
        return day.isoformat() if day else ""
    return cell(row, col)


def team_people(bid: Bid) -> list[User]:
    """The bid's creator and team members (4A: who opens the bid)."""
    ids = {bid.created_by_id, *bid.team.values_list("user_id", flat=True)}
    return list(User.objects.filter(pk__in=ids).order_by("username"))


def options(grid: Grid, bid: Bid, col: Column) -> list[tuple[str, str]]:
    """Choices for a select input ("" first unless the column is required)."""
    blank = [] if col.required else [("", "")]
    if col.kind == "choice":
        return blank + [(c, c) for c in (col.offered() if col.offered else col.choices)]
    if col.kind == "person":
        return blank + [(str(u.pk), u.username) for u in team_people(bid)]
    if col.kind == "file":
        files = BidFile.objects.filter(bid_ref=str(bid.bid_id)).order_by("name", "revision")
        return blank + [(str(f.file_id), f"{f.name} (revision {f.revision})") for f in files]
    if col.kind == "unit":
        return blank + business_unit_choices()
    if col.kind == "ref":
        model, id_name = _ref_target(grid, col)
        ids = model._default_manager.filter(bid=bid).values_list(id_name, flat=True)
        return blank + [(i, i) for i in sorted(ids)]
    return []


# ---- writing --------------------------------------------------------------------------


def _ref_target(grid: Grid, col: Column) -> tuple[type[Model], str]:
    if col.target is None:
        return grid.model, grid.id_column.name
    return col.target, col.target_id


def _item_ids(bid: Bid, text: str, linked: set[str]) -> list[str]:
    """Item IDs separated by commas, semicolons or spaces. Each must be an item of this bid;
    a newly linked item must be Active (TODO(design): 7.4c does not say whether a
    superseded item may be linked; already linked ones are kept)."""
    wanted = sorted({p for p in text.replace(";", " ").replace(",", " ").split() if p})
    found = dict(Item.objects.filter(bid=bid, item_id__in=wanted).values_list("item_id", "status"))
    missing = [i for i in wanted if i not in found]
    if missing:
        raise ValueError(f"no Item ID {', '.join(missing)} on this bid")
    retired = [i for i in wanted if i not in linked and found[i] != "Active"]
    if retired:
        raise ValueError(f"Item ID {', '.join(retired)} is superseded")
    return wanted


def _linked(grid: Grid, col: Column, bid: Bid, row_id: str) -> set[str]:
    links = col.target._default_manager.filter(  # type: ignore[union-attr]
        bid=bid, **{grid.id_column.name: row_id}
    )
    return set(links.values_list("item_id", flat=True))


def _save_links(grid: Grid, col: Column, row: Any, user: User, wanted: list[str]) -> None:
    """Adds and removes link rows one save() / delete() at a time (change log, B12a)."""
    row_id = getattr(row, grid.id_column.name)
    links: list[Any] = list(
        col.target._default_manager.filter(  # type: ignore[union-attr]
            bid=row.bid, **{grid.id_column.name: row_id}
        )
    )
    for link in links:
        if link.item_id not in wanted:
            link.delete()  # instance delete: change-logged (B12a post_delete)
    have = {link.item_id for link in links}
    for item_id in wanted:
        if item_id not in have:
            col.target(  # type: ignore[misc]
                bid=row.bid, item_id=item_id, created_by=user, **{grid.id_column.name: row_id}
            ).save()


def _parse(grid: Grid, bid: Bid, col: Column, text: str, row_id: str) -> Any:
    """Turns one form value into what the model column holds, or raises ValueError."""
    if not text:
        if col.required:
            raise ValueError("required")
        if col.kind == "days":
            return Tracked.unknown("not entered on the bid calendar")
        if col.kind in ("money", "tracked"):
            return Tracked.unknown(f"not entered on the {grid.title} ({grid.template})")
        if col.kind == "items":
            return []
        return "" if col.kind in ("text", "choice", "tz") else None
    if col.kind == "choice":
        if text not in (col.offered() if col.offered else col.choices):
            raise ValueError("not one of the listed values")
        return text
    if col.kind == "date":
        return date.fromisoformat(text)
    if col.kind == "time":
        return time.fromisoformat(text)
    if col.kind == "tz":
        if text not in zoneinfo.available_timezones():
            raise ValueError("not an IANA time zone name (for example America/New_York)")
        return text
    if col.kind in ("rank", "days"):
        if not text.isdecimal() or int(text) < 1:
            raise ValueError("a whole number of 1 or more, or blank for Unknown")
        if col.kind == "rank":
            return int(text)
        return Tracked(Decimal(int(text)), Marker.NONE, source_ref=LEAD_DAYS_SOURCE)
    if col.kind == "tracked":
        return _parse_tracked(grid, text)
    if col.kind == "money":
        try:
            amount = Decimal(text.replace(",", ""))
        except ArithmeticError:
            raise ValueError("an amount such as 1250.00, or blank for Unknown") from None
        exponent = amount.as_tuple().exponent
        if not amount.is_finite() or not isinstance(exponent, int) or exponent < -4:
            raise ValueError("an amount with at most 4 decimal places, or blank for Unknown")
        if amount == 0 or abs(amount) >= Decimal(10) ** 14:
            raise ValueError("not 0 (blank = Unknown) and below 100 trillion")
        return Tracked(
            amount, Marker.NONE, source_ref=f"Entered on the {grid.title} ({grid.template})"
        )
    if col.kind == "unit":
        if text not in dict(business_unit_choices()):
            raise ValueError("not a business unit in company settings")
        return BusinessUnit.objects.get(code=text)
    if col.kind == "items":
        return _item_ids(bid, text, _linked(grid, col, bid, row_id))
    if col.kind == "ref":
        model, id_name = _ref_target(grid, col)
        if model is grid.model and text == row_id:
            raise ValueError("a row cannot refer to itself")
        if not model._default_manager.filter(bid=bid, **{id_name: text}).exists():
            raise ValueError(f"no {text} on this bid")
        return text
    if col.kind == "person":
        user = next((u for u in team_people(bid) if str(u.pk) == text), None)
        if user is None:
            raise ValueError("not on the bid team")
        return user
    if col.kind == "file":
        bid_file = None
        if text.isdecimal():  # BS-101: anything else would show the database's own message
            bid_file = BidFile.objects.filter(bid_ref=str(bid.bid_id), file_id=text).first()
        if bid_file is None:
            raise ValueError("not a file of this bid")
        return bid_file
    return text


def _parse_tracked(grid: Grid, text: str) -> Tracked:
    """A number (at most 4 places), "Not applicable: <reason>" or "Known zero: <reason>"
    (5.1: both need a reason). A bare 0 is refused; blank (handled above) is Unknown.
    TODO(design): 5.1 and 7.4b give no input form for a marker and its reason in a grid."""
    lowered = text.lower()
    for prefix, make in (
        (NOT_APPLICABLE, Tracked.not_applicable),
        (KNOWN_ZERO, Tracked.known_zero),
    ):
        if lowered.startswith(prefix):
            reason = text[len(prefix) :].strip()
            if not reason:
                raise ValueError("a reason is required after the colon (5.1)")
            return make(reason)
    try:
        amount = Decimal(text.replace(",", ""))
    except ArithmeticError:
        raise ValueError(
            'a number, "Not applicable: <reason>", "Known zero: <reason>" or blank for Unknown'
        ) from None
    exponent = amount.as_tuple().exponent
    if not amount.is_finite() or not isinstance(exponent, int) or exponent < -4:
        raise ValueError("a number with at most 4 decimal places, or blank for Unknown")
    if amount == 0:
        raise ValueError('0 needs a reason: type "Known zero: <reason>" (5.1)')
    if abs(amount) >= Decimal(10) ** 14:
        raise ValueError("below 100 trillion")
    return Tracked(amount, Marker.NONE, source_ref=f"Entered on the {grid.title} ({grid.template})")


def save_row(
    grid: Grid, bid: Bid, user: User, data: Mapping[str, str], row: Any | None = None
) -> Any:
    """Adds a row (row None) or saves an edit. The row ID is taken from data only when
    adding. Raises GridInputError with one message per refused column."""
    id_col = grid.id_column
    typed = [n for n in grid.key_names if getattr(grid.column(n), "kind", "") != "formula"]
    if row is None:
        parts = {n: (data.get(n) or "").strip() for n in typed}
    else:  # key columns are locked on an edit (B54c: every key column)
        parts = {n: str(getattr(row, n)) for n in grid.key_names}
    row_id = KEY_SEP.join(parts.values())
    errors: dict[str, str] = {n: "required" for n, v in parts.items() if not v}
    values: dict[str, Any] = {}
    bad = [n for n in typed[:-1] if KEY_SEP.strip() in parts[n]]
    errors |= {n: f'cannot contain "{KEY_SEP.strip()}"' for n in bad if row is None}
    if row is None and not errors and len(typed) == len(grid.key_names):
        if grid.of(bid).filter(**parts).exists():  # a formula key part: the save checks
            errors[id_col.name] = f"{row_id} is already used on this bid"
    for col in grid.columns[1:]:
        if col.kind == "formula":
            continue  # never typed: worked out by the grid's save (7.6)
        text = parts[col.name] if col.name in parts else (data.get(col.name) or "").strip()
        try:
            values[col.name] = _parse(grid, bid, col, text, row_id)
        except ValueError as exc:
            errors[col.name] = str(exc) if str(exc) else "not valid"
    if not errors:
        errors |= grid.check(values)
    if errors:
        raise GridInputError(errors)
    if grid.save is not None:
        return grid.save(bid, user, row_id, values, row)
    if row is None:
        row = grid.model(bid=bid, created_by=user, **{id_col.name: row_id})
    else:
        row.updated_by = user
    links = {c.name: values.pop(c.name) for c in grid.columns if c.kind == "items"}
    for name, value in values.items():
        setattr(row, name, value)
        changed = grid.column(name)
        if changed is not None and changed.kind == "rank":
            setattr(row, f"{name}_m", Marker.UNKNOWN if value is None else Marker.NONE)
    grid.prepare(row)
    try:
        with transaction.atomic():
            row.save()
            for name, wanted in links.items():
                _save_links(grid, grid.column(name), row, user, wanted)  # type: ignore[arg-type]
            grid.after(bid, user)
    except (IntegrityError, ValueError) as exc:
        raise GridInputError({"": f"refused by the database: {exc}"}) from exc
    return row


def export_lines(grid: Grid, bid: Bid, params: Mapping[str, str]) -> Iterator[list[str]]:
    """The Word headers, then every row the current filter and sort select (all pages);
        system columns are left out (7.4c). Text cells pass through B12b's formula guard; numbers
    are formatted here (a negative amount is not quoted)."""
    cols = [c for c in grid.columns if c.export]
    yield [c.header for c in cols]
    for row in rows(grid, bid, params).iterator(chunk_size=500):
        yield [_export_cell(row, c) for c in cols]


def _export_cell(row: Any, col: Column) -> str:
    text = cell(row, col)
    if col.kind in NUMBER_KINDS:
        return text
    if col.kind in ("tracked", "formula"):
        try:
            Decimal(text)
            return text  # a plain number stays a number (B19b)
        except ArithmeticError:
            pass
    return safe_cell(text)


# ---- the two B19a grids (7.4c, Word headers verbatim) ---------------------------------


def _fill_file_name(row: Document) -> None:
    if not row.file_name:
        row.file_name = row.attachment.name


register(
    Grid(
        key="documents",
        template="T2",
        title="Document register",
        model=Document,
        initial=lambda bid: {"marking": ""},
        prepare=_fill_file_name,
        columns=(
            Column("doc_id", "Doc ID", required=True),
            Column("attachment", "Bid file", "file", required=True, export=False),
            Column("file_name", "File Name"),  # blank = the bid file's name
            Column("title", "Title"),
            Column("document_type", "Document Type"),
            Column("discipline", "Discipline"),
            Column("revision", "Revision"),
            Column("issue_date", "Issue Date", "date"),
            Column("date_received", "Date Received", "date", required=True),
            Column("received_from", "Received From"),
            Column("precedence_rank", "Precedence Rank", "rank"),
            Column("superseded_by", "Superseded By", "ref"),
            Column("changed_by_addendum", "Changed By Addendum/SF 30", "ref"),
            Column("pages_reviewed", "Pages Reviewed"),
            Column("vector_or_raster", "Vector or Raster", "choice", VECTOR_OR_RASTER),
            Column("readability_status", "Readability/OCR Status"),
            Column(
                "marking",
                "Marking (None/FCI/CUI/Export-controlled)",
                "choice",
                MARKINGS,
                required=True,
            ),
            Column("notes", "Notes"),
        ),
    )
)

register(
    Grid(
        key="calendar",
        template="T3",
        title="Bid calendar",
        model=CalendarEvent,
        initial=lambda bid: {"due_tz": bid.due_tz},
        columns=(
            Column("event_id", "Event ID", required=True),
            Column(
                "event",
                "Event (Questions Due/Site Visit/Addenda Check/Quote Cutoff/Surety Request/"
                "Price Approval/Sign-off/Delivery)",
                "choice",
                CALENDAR_EVENTS,
                required=True,
            ),
            Column("controlling_source", "Controlling Source"),
            Column("due_date", "Due Date", "date"),
            Column("due_time", "Due Time", "time"),
            Column("due_tz", "Time Zone", "tz", required=True),
            Column("back_scheduled_from", "Back-Scheduled From", "ref"),
            Column("lead_days", "Lead Time (days)", "days"),
            Column("owner", "Owner", "person"),
            Column("status", "Status"),
            Column("completed_date", "Completed Date", "date"),
            Column("evidence", "Evidence", "file"),
        ),
    )
)
