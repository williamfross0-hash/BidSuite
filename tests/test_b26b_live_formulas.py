"""B26b: live formulas, cross-sheet links and the Product 3 Lists in the estimate workbook
(design 7.4b, 7.7, 7.6, 7.9, 7.9a, 5.1). SAMPLE data only; no real bids or prices.

Done when: test_b26b_live_formulas_match_bidsuite (the T5, T6 and T10 formula cells and the
T6 Price Check, worked out from the file alone, give BidSuite's values to the cent; T10
rolls up T5), test_b26b_lists_sheet (the Product 3 Lists) and the B26a round trip
(test_b26a_round_trip_keeps_item_ids, unchanged, plus test_b26b_round_trip_ignores_formulas).

No spreadsheet program runs in CI, so `Book` below works the formulas out with the Excel
rules they use (IF, IFERROR, COUNT, AND, OR, N, ISNUMBER, LEFT, ROUND, SUMPRODUCT, VALUE,
LOG10, ABS; blank = "" or 0; text in SUMPRODUCT = 0). Where LibreOffice is installed,
test_b26b_libreoffice_recalculates checks the same cells in a real spreadsheet program.
"""

import io
import math
import re
import shutil
import subprocess
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from openpyxl.formula import Tokenizer
from openpyxl.utils import column_index_from_string, range_boundaries
from test_b18a_steps import Team
from test_b20a_estimate import _calc, _item, _na
from test_b21a_markups import _row, _save
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b24_reconcile import _bid_with_estimate, _line
from test_b26a_workbook import _cell, _edit

from app.core.companysettings import business_unit_choices
from app.estimating import bidformgrid, markups, reconcile, workbooklive
from app.estimating.estimate import save_line as save_estimate_line
from app.estimating.models import Bid, BidformLine, EstimateLine, Markup
from app.estimating.reconcile import save_line
from app.estimating.workbook import apply_book, export_workbook
from app.exports.xlsx import read_workbook
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]
T5, T6, T10 = "T5 Estimate", "T6 Indirects and Markups", "T10 Bid-form reconciliation"
T5_MONEY = ("labor_cost", "mat_cost", "equip_cost", "direct_cost")
T10_LIVE = ("qty_variance", "unit_price", "extended", "cost_rollup", "selling_price",
            "evaluated_amount", "difference")  # fmt: skip


class FormulaError(Exception):
    """An Excel error value (#VALUE!, #DIV/0!, …)."""


class Book:
    """Works out a saved workbook's formulas from its cells (openpyxl, formulas kept)."""

    def __init__(self, data: bytes) -> None:
        self.wb = load_workbook(io.BytesIO(data))
        self.done: dict[tuple[str, int, int], Any] = {}

    def value(self, sheet: str, row: int, col: int) -> Any:
        key = (sheet, row, col)
        if key not in self.done:
            raw: Any = self.wb[sheet].cell(row=row, column=col).value
            if isinstance(raw, str) and raw.startswith("="):
                try:
                    raw = self.formula(sheet, raw[1:])
                except FormulaError as exc:
                    raw = exc
            elif isinstance(raw, int | float | Decimal) and not isinstance(raw, bool):
                raw = float(raw)
            self.done[key] = raw
        found = self.done[key]
        if isinstance(found, FormulaError):
            raise found
        return found

    def at(self, sheet: str, header: str, row_id: str) -> Any:
        ws = self.wb[sheet]
        cell = _cell(ws, header, row_id)
        return self.value(sheet, cell.row, cell.column)

    # ---- parsing: a Pratt parser over openpyxl's tokens ----
    def formula(self, sheet: str, text: str) -> Any:
        tokens = [t for t in Tokenizer("=" + text).items if t.type != "WHITE-SPACE"]
        node, rest = self._expr(tokens, 0)
        assert not rest, f"unparsed: {rest}"
        return self._scalar(self._eval(sheet, node))

    BINARY = {"=": 1, "<>": 1, "<": 1, ">": 1, "<=": 1, ">=": 1, "&": 2, "+": 3, "-": 3,
              "*": 4, "/": 4, "^": 5}  # fmt: skip

    def _expr(self, tokens: list[Any], min_bp: int) -> tuple[Any, list[Any]]:
        tok, rest = tokens[0], tokens[1:]
        if tok.type == "OPERATOR-PREFIX":
            node, rest = self._expr(rest, 6)
            left: Any = ("neg" if tok.value == "-" else "pos", node)
        elif tok.type == "PAREN" and tok.value == "(":
            left, rest = self._expr(rest, 0)
            rest = rest[1:]  # ")"
        elif tok.type == "FUNC" and tok.subtype == "OPEN":
            args: list[Any] = []
            while not (rest[0].type == "FUNC" and rest[0].subtype == "CLOSE"):
                arg, rest = self._expr(rest, 0)
                args.append(arg)
                if rest[0].type == "SEP":
                    rest = rest[1:]
            left, rest = ("call", tok.value[:-1].upper(), args), rest[1:]
        else:
            left = ("operand", tok.subtype, tok.value)
        while rest and rest[0].type == "OPERATOR-INFIX":
            bp = self.BINARY[rest[0].value]
            if bp <= min_bp:
                break
            right, after = self._expr(rest[1:], bp)
            left, rest = ("op", rest[0].value, left, right), after
        return left, rest

    # ---- evaluation ----
    def _range(self, sheet: str, ref: str) -> Any:
        if "!" in ref:
            sheet, ref = ref.rsplit("!", 1)
            sheet = sheet.strip("'").replace("''", "'")
        ref = ref.replace("$", "")
        if ":" not in ref:
            m = re.fullmatch(r"([A-Z]+)(\d+)", ref)
            assert m, ref
            return self.value(sheet, int(m[2]), column_index_from_string(m[1]))
        c1, r1, c2, r2 = range_boundaries(ref)
        assert c1 is not None and c1 == c2 and r1 is not None and r2 is not None, ref
        return [self.value(sheet, r, c1) for r in range(r1, r2 + 1)]

    def _eval(self, sheet: str, node: Any) -> Any:
        kind = node[0]
        if kind == "operand":
            _, sub, value = node
            if sub == "TEXT":
                return value[1:-1].replace('""', '"')
            if sub == "NUMBER":
                return float(value)
            if sub == "LOGICAL":
                return value.upper() == "TRUE"
            return self._range(sheet, value)
        if kind in ("neg", "pos"):
            x = self._eval(sheet, node[1])
            return self._map(lambda a: -_num(a) if kind == "neg" else _num(a), x)
        if kind == "op":
            _, op, a, b = node
            return self._binary(op, self._eval(sheet, a), self._eval(sheet, b))
        return self._call(sheet, node[1], node[2])

    @staticmethod
    def _map(fn: Callable[[Any], Any], x: Any) -> Any:
        return [fn(i) for i in x] if isinstance(x, list) else fn(x)

    def _binary(self, op: str, a: Any, b: Any) -> Any:
        if isinstance(a, list) or isinstance(b, list):
            n = len(a) if isinstance(a, list) else len(b)
            aa = a if isinstance(a, list) else [a] * n
            bb = b if isinstance(b, list) else [b] * n
            return [self._binary(op, x, y) for x, y in zip(aa, bb, strict=True)]
        for x in (a, b):
            if isinstance(x, FormulaError):
                raise x
        if op in ("=", "<>", "<", ">", "<=", ">="):
            return _compare(op, a, b)
        x, y = _num(a), _num(b)
        if op == "/" and y == 0:
            raise FormulaError("#DIV/0!")
        ops: dict[str, Callable[[float, float], float]] = {
            "+": lambda p, q: p + q,
            "-": lambda p, q: p - q,
            "*": lambda p, q: p * q,
            "/": lambda p, q: p / q,
            "^": lambda p, q: p**q,
        }
        return ops[op](x, y)

    def _scalar(self, x: Any) -> Any:
        return x[0] if isinstance(x, list) else ("" if x is None else x)

    def _call(self, sheet: str, name: str, args: list[Any]) -> Any:  # noqa: C901, PLR0911

        def ev(node: Any) -> Any:
            return self._scalar(self._eval(sheet, node))

        if name == "IF":
            test = ev(args[0])
            pick = args[1] if _truth(test) else (args[2] if len(args) > 2 else None)
            return False if pick is None else ev(pick)
        if name == "IFERROR":
            try:
                return ev(args[0])
            except FormulaError:
                return ev(args[1])
        if name == "AND":
            return all(_truth(ev(a)) for a in args)
        if name == "OR":
            return any(_truth(ev(a)) for a in args)
        if name == "SUMPRODUCT":
            arrays = [self._eval(sheet, a) for a in args]
            arrays = [a if isinstance(a, list) else [a] for a in arrays]
            out = 0.0
            for items in zip(*arrays, strict=True):
                out += math.prod(_number_or_zero(i) for i in items)
            return out
        values = [ev(a) for a in args]
        if name == "COUNT":
            return float(sum(isinstance(x, float) for x in values))
        if name == "N":
            return values[0] if isinstance(values[0], float) else 0.0
        if name == "ISNUMBER":
            return isinstance(values[0], float)
        if name == "LEFT":
            return _text(values[0])[: int(_num(values[1]))]
        if name == "ROUND":
            q = Decimal(1).scaleb(-int(_num(values[1])))
            return float(Decimal(repr(_num(values[0]))).quantize(q, ROUND_HALF_UP))
        if name == "VALUE":
            try:
                return float(_text(values[0]))
            except ValueError:
                raise FormulaError("#VALUE!") from None
        if name == "LOG10":
            if _num(values[0]) <= 0:
                raise FormulaError("#NUM!")
            return math.log10(_num(values[0]))
        if name == "ABS":
            return abs(_num(values[0]))
        raise AssertionError(f"function {name} is not handled by the test evaluator")


def _text(x: Any) -> str:
    if x is None:
        return ""
    if isinstance(x, bool):
        return "TRUE" if x else "FALSE"
    if isinstance(x, float):
        return f"{Decimal(repr(x)).normalize():f}"
    return str(x)


def _num(x: Any) -> float:
    if x is None or x == "":
        return 0.0
    if isinstance(x, bool):
        return 1.0 if x else 0.0
    if isinstance(x, float):
        return x
    raise FormulaError(f"#VALUE! ({x!r} is text)")


def _number_or_zero(x: Any) -> float:
    if isinstance(x, bool):
        return 1.0 if x else 0.0
    return x if isinstance(x, float) else 0.0


def _truth(x: Any) -> bool:
    return bool(x) if isinstance(x, bool | float) else bool(_num(x))


def _compare(op: str, a: Any, b: Any) -> bool:
    if a is None:
        a = "" if isinstance(b, str) else 0.0
    if b is None:
        b = "" if isinstance(a, str) else 0.0
    if isinstance(a, str) != isinstance(b, str):
        result = {"=": False, "<>": True}.get(op)
        assert result is not None, "ordering text against a number"
        return result
    if isinstance(a, str):
        a, b = a.lower(), b.lower()
    found: bool = {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b,
                   ">=": a >= b}[op]  # fmt: skip
    return found


# ---- SAMPLE bid ----


def _sample(team: Team, bid_no: str) -> Bid:
    """B24a's bid (T5 MP-EST-0001 = 5500 on bid item 0001; T6 GC Fixed 500 and Fee 25 % of
    6000) plus a T5 line with fractions and a Not applicable and a Known zero component,
    a Per Duration Overhead, and three T10 lines (owner basis, internal basis, lump sum)."""
    bid = _bid_with_estimate(team, bid_no)
    _item(bid, team, "MP-EST-0002")
    inputs = _calc(
        "7",
        prod_rate=Tracked(Decimal(3), Marker.NONE, source_ref="SAMPLE"),
        mat_unit_cost=Tracked(Decimal("9.99"), Marker.NONE, source_ref="SAMPLE"),
        equip_hours=Tracked(Decimal("1.5"), Marker.NONE, source_ref="SAMPLE"),
        equip_rate=Tracked(Decimal(80), Marker.NONE, source_ref="SAMPLE"),
        sub_cost=_na("SAMPLE no subcontract"),
        odc=Tracked.known_zero("SAMPLE no other cost"),
    )
    inputs = replace(inputs, texts={**inputs.texts, "bid_item": "0001"})
    save_estimate_line(bid, "MP-EST-0002", inputs, by=team.estimator)
    _save(bid, team, _row("MK-003", "Overhead", "Per Duration", "250.5", duration="4",
                          duration_unit="weeks"))  # fmt: skip
    _save(bid, team, _row("MK-004", "Bond", "Fixed", "Known zero: SAMPLE no bond"))
    _t10(bid, team)
    return bid


def _t10(bid: Bid, team: Team) -> None:
    """Saves (or re-saves, so BidSuite works them out again) the three T10 lines."""
    save_line(bid, "L-001", _line(owner="3", internal="2.5"), by=team.estimator)
    internal = _line(unit_rate_basis=reconcile.INTERNAL, in_evaluated_total=False,
                     rounding_rule="1", bid_item="0001")  # fmt: skip
    save_line(bid, "L-002", internal, by=team.estimator)
    save_line(bid, "L-003", _line(unit_rate_basis=reconcile.LUMP), by=team.estimator)


def _expect(t: Tracked, places: int) -> object:
    """BidSuite's value as the file should show it: rounded, or the marker in words."""
    if t.value is None:
        return str(t.marker.value)
    return float(t.value.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP))


def _got(value: object, places: int) -> object:
    return round(value, places) if isinstance(value, float) else value


def _check_all(book: Book, bid: Bid) -> int:
    """Every live cell against BidSuite; returns how many cells were checked."""
    checked = 0
    for line in EstimateLine.objects.filter(bid=bid):
        for name, header, places in (("labor_hours", "Labor Hours", 4),
                                     *((n, h, 2) for n, h in zip(T5_MONEY, (
                                         "Labor Cost", "Material Cost", "Equipment Cost",
                                         "Total Direct Cost"), strict=True))):  # fmt: skip
            want = _expect(getattr(line, name), places)
            assert _got(book.at(T5, header, line.item_id), places) == want, (line.item_id, name)
            checked += 1
    for mk in Markup.objects.filter(bid=bid):
        want = _expect(getattr(mk, "amount"), 2)  # noqa: B009
        assert _got(book.at(T6, "Calculated Amount", mk.markup_id), 2) == want, mk.markup_id
        checked += 1
    grid = {c.name: c.header for c in bidformgrid.GRID.columns}
    for ln in reconcile.lines(bid):
        for name in T10_LIVE:
            places = 4 if name == "qty_variance" else 2
            want = _expect(reconcile.tracked(ln, name), places)
            got = _got(book.at(T10, grid[name], ln.bid_line), places)
            assert got == want, (ln.bid_line, name, got, want)
            checked += 1
    for r in range(2, 10):
        assert book.value(workbooklive.PRICE_CHECK, r, 4) == "Matches", r
        checked += 1
    return checked


def test_b26b_live_formulas_match_bidsuite(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """B26b Done when: the T5, T6 and T10 sheets carry live formulas that give BidSuite's
    values; T10 rolls up T5 inside the file and the T6 Price Check matches."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _sample(team, "SAMPLE-B26B-1")
    data = export_workbook(bid, team.estimator.username)
    book = Book(data)
    ws = book.wb[T5]
    assert str(_cell(ws, "Labor Cost", "MP-EST-0001").value).startswith("=IF(")
    assert _cell(ws, "Production Rate (units per labor-hour)", "MP-EST-0001").data_type == "n"
    assert _cell(ws, "Other Direct Cost", "MP-EST-0002").value.startswith("Known zero: ")
    assert _check_all(book, bid) == 2 * 5 + 4 + 3 * 7 + 8
    # SAMPLE numbers, worked by hand: 5500 + (151.67 + 69.93 + 120) = 5841.60 on item 0001.
    assert book.at(T10, "Estimate Cost Rollup", "L-001") == pytest.approx(5841.60)
    assert book.at(T10, "Quantity Variance", "L-001") == pytest.approx(0.5)
    assert book.at(T10, "Quantity Variance", "L-003") == "Not applicable"
    price = book.value(workbooklive.PRICE_CHECK, 8, 2)
    assert price == _expect(markups.price_summary(bid).price, 2)
    # Blank pre-filled rows give "" (7.4b Read Me); a row typed there is worked out.
    blank = len(EstimateLine.objects.filter(bid=bid)) + 2
    assert book.value(T5, blank, 34) == ""
    assert str(book.wb[T5].cell(row=blank + 199, column=34).value).startswith("=IF(")

    # The file reacts to a change: a new T5 cost on item 0001 rolls into T10 and the check.
    def change(wb: Any) -> None:
        _cell(wb[T5], "Other Direct Cost", "MP-EST-0001").value = 200

    edited = Book(_edit(data, change))
    assert edited.at(T5, "Total Direct Cost", "MP-EST-0001") == pytest.approx(5600)
    assert edited.at(T10, "Estimate Cost Rollup", "L-001") == pytest.approx(5941.60)
    assert edited.value(workbooklive.PRICE_CHECK, 2, 4) == "Differs"  # BidSuite still 5500

    # Unknown never becomes zero: an unpriced T5 line makes the rollup and price Unknown.
    _item(bid, team, "MP-EST-0003")
    save_estimate_line(
        bid, "MP-EST-0003",
        replace(_calc(prod_rate=Tracked.unknown("SAMPLE not known")),
                texts={**_calc().texts, "bid_item": "0001"}),
        by=team.estimator,
    )  # fmt: skip
    _t10(bid, team)  # BidSuite works T10 out when a line is saved (B24a); the file is live
    book = Book(export_workbook(bid, team.estimator.username))
    assert book.at(T5, "Total Direct Cost", "MP-EST-0003") == "Unknown"
    assert book.at(T10, "Estimate Cost Rollup", "L-001") == "Unknown"
    assert book.value(workbooklive.PRICE_CHECK, 3, 2) == 1.0  # one unpriced T5 line
    assert book.value(workbooklive.PRICE_CHECK, 8, 2) == "Unknown"
    _check_all(book, bid)


def test_b26b_lists_sheet(team: Team) -> None:
    """The Lists sheet holds the Product 3 lists A–N in order (7.4b), BU from company
    settings, and the T5/T6 dropdowns point at them."""
    bid = _sample(team, "SAMPLE-B26B-2")
    wb = load_workbook(io.BytesIO(export_workbook(bid, team.estimator.username)))
    columns = [[c for c in col if c is not None] for col in wb["Lists"].iter_cols(values_only=True)]
    product3 = [
        ["Method", "Counted", "Written Dimension", "Scaled", "Schedule", "Calculated"],
        ["Confidence", "High", "Medium", "Low"],
        ["Unit", "EA", "LF", "SF", "SY", "CY", "LB", "TON", "LS", "HR", "M", "M2", "M3", "KG",
         "TONNE"],
        ["BU", *(code for code, _ in business_unit_choices())],
        ["QtySource", "Takeoff", "Owner", "Calculated"],
        ["OwnedRental", "Owned", "Rental"],
        ["Marker", "Unknown", "Not verified"],
        ["YN", "Y", "N"],
        ["ShopField", "Shop", "Field"],
        ["Process", "Critical Clean", "Oxygen Clean", "Ultrasonic Clean", "Passivation",
         "Field Clean", "AM Part Clean", "Fabrication", "Welding", "Blast and Paint"],
        ["Test", "None", "Hydrostatic", "Pneumatic", "Cryogenic/Coldshock", "Bubble Point",
         "Valve Recertification"],
        ["Category", "GC Time-Related", "GC Fixed", "Overhead", "Escalation", "Tax",
         "Insurance", "Bond", "Permit", "Allowance", "Contingency", "Fee"],
        ["Basis", "Fixed", "% of Cost", "Per Duration"],
        ["MarkupType", "Markup on Cost", "Margin on Revenue"],
    ]  # fmt: skip
    assert columns[:14] == product3
    assert all(": " in str(col[0]) for col in columns[14:])  # other grids' lists follow

    def lists_of(sheet: str) -> dict[str, str]:
        ws = wb[sheet]
        headers = [c.value for c in ws[1]]
        out: dict[str, str] = {}
        for rule in ws.data_validations.dataValidation:
            first = str(rule.sqref).split(":")[0]
            column = re.match(r"[A-Z]+", first)
            assert column is not None
            out[str(headers[column_index_from_string(column[0]) - 1])] = str(rule.formula1)
        return out

    t5 = lists_of(T5)
    assert t5["Quantity Source"] == "Lists!$E$2:$E$4" and t5["Owned/Rental"] == "Lists!$F$2:$F$3"
    assert t5["Confidence"] == "Lists!$B$2:$B$4" and t5["Marker"] == "Lists!$G$2:$G$3"
    if business_unit_choices():
        assert t5["Business Unit"].startswith("Lists!$D$2:")
    t6 = lists_of(T6)
    assert t6["Category"] == "Lists!$L$2:$L$12" and t6["Basis"] == "Lists!$M$2:$M$4"
    assert t6["Markup on Cost or Margin on Revenue"] == "Lists!$N$2:$N$3"
    assert t6["OCIP/CCIP Enrolled (Y/N)"] == "Lists!$H$2:$H$3"


def test_b26b_round_trip_ignores_formulas(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """The B26a round trip still keeps Item IDs: formula cells, Price Check and Lists are
    never imported; a typed number is; Not verified numbers and Known zero stay as saved."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _sample(team, "SAMPLE-B26B-3")
    data = export_workbook(bid, team.estimator.username)
    book = read_workbook(data)
    assert workbooklive.PRICE_CHECK not in [s.name for s in book.sheets]
    report = apply_book(bid, book, team.estimator)
    assert not any(s.added or s.changed for s in report.sheets)

    def change(wb: Any) -> None:
        _cell(wb[T5], "Total Direct Cost", "MP-EST-0001").value = 1  # a formula cell: ignored
        _cell(wb[T5], "Material Unit Cost", "MP-EST-0002").value = 10.5
        wb[workbooklive.PRICE_CHECK]["B2"].value = 1
        _cell(wb[T5], "Item ID", "MP-EST-0002").offset(column=40).value = "SAMPLE stray"

    report = apply_book(bid, read_workbook(_edit(data, change)), team.estimator)
    t5 = next(s for s in report.sheets if s.key == "estimate")
    assert t5.changed == ["MP-EST-0002"] and not t5.added
    line = EstimateLine.objects.get(bid=bid, item_id="MP-EST-0002")
    assert getattr(line, "mat_unit_cost").value == Decimal("10.5")  # noqa: B009
    assert getattr(line, "odc").marker is Marker.KNOWN_ZERO  # noqa: B009
    assert sorted(EstimateLine.objects.filter(bid=bid).values_list("item_id", flat=True)) == [
        "MP-EST-0001",
        "MP-EST-0002",
    ]
    assert BidformLine.objects.filter(bid=bid).count() == 3


def _libreoffice() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


@pytest.mark.skipif(_libreoffice() is None, reason="needs LibreOffice (soffice)")
def test_b26b_libreoffice_recalculates(team: Team, tmp_path: Path) -> None:
    """A real spreadsheet program gives the same values as the test evaluator."""
    bid = _sample(team, "SAMPLE-B26B-4")
    data = export_workbook(bid, team.estimator.username)
    src = tmp_path / "in" / "book.xlsx"
    src.parent.mkdir()
    src.write_bytes(data)
    out = tmp_path / "out"
    profile = (tmp_path / "profile").as_uri()
    command = [str(_libreoffice()), f"-env:UserInstallation={profile}", "--headless",
               "--convert-to", "xlsx", "--outdir", str(out), str(src)]  # fmt: skip
    subprocess.run(command, check=True, capture_output=True, timeout=180)  # noqa: S603
    calc = load_workbook(out / "book.xlsx", data_only=True)
    ours = Book(data)
    seen = 0
    for sheet in (T5, T6, T10, workbooklive.PRICE_CHECK):
        for row in ours.wb[sheet].iter_rows(min_row=2, max_row=12):
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    want = ours.value(sheet, cell.row, cell.column)
                    got = calc[sheet].cell(row=cell.row, column=cell.column).value
                    got = "" if got is None else got
                    if isinstance(want, float):
                        assert got == pytest.approx(want, abs=1e-6), (sheet, cell.coordinate)
                    else:
                        assert got == want, (sheet, cell.coordinate)
                    seen += 1
    assert seen > 40
