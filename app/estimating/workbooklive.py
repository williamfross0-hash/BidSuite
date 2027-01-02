"""Live formulas, cross-sheet links and the Product 3 Lists in the estimate workbook
(design 7.4b, 7.7, 7.6, 7.9, 7.9a, 5.1; block B26b).

live_book() gives app.exports.xlsx.write_live_workbook() the live parts of the B26a
workbook:
- T5 Labor Hours, Labor Cost, Material Cost, Equipment Cost and Total Direct Cost and T6
  Calculated Amount as the Product 3 row-2 formulas (7.4b), one per row and pre-filled for
  200 more rows (Product 3 Read Me). Money lines are wrapped in ROUND(…, 2) (5.1 "Exported
  workbooks round at the same lines with ROUND(value, 2)").
- T10 Quantity Variance, Unit Price, Extended Price, Estimate Cost Rollup (from the T5
  sheet), Selling Price, Evaluated Amount and Difference from the 7.7 formulas (T10 is not
  a Product 3 sheet), by each line's unit-rate basis.
- The "T6 Price Check" sheet: T5 direct cost, T6 indirects and markups, cost, markup on
  cost, selling price and margin (7.6) worked out live beside BidSuite's values.
- Input numbers as numbers (Not verified with a note); Unknown and Not applicable stay words.
  Known zero stays "Known zero: <reason>" (round trip, 5.1) and the formulas read it as 0.
- The Lists sheet: Product 3's 14 lists in order, BU from company settings (7.4b).

TODO(design): 7.4b copies T5 AH from row 2, which needs all five components as numbers,
but 7.4b and 5.1 say "A Not applicable component counts with a reason": AH, T10 Selling
Price and the rollups count Not applicable as complete, adding nothing; a Not applicable
driving input (Production Rate, Material Unit Cost, Equipment Hours) makes its component
Not applicable, as B20a does.
TODO(design): 5.1 rounds money "at the line where the source document rounds it" with
ROUND(value, 2), while BidSuite stores T5 and T6 values at 4 places: the file's money lines
equal BidSuite's to the cent. BS-098 (owner, 2026-12-28): where the two differ BidSuite wins,
so T5 Total Direct Cost adds the unrounded costs and rounds once.
TODO(design): 7.9a "the T6 price check" is not defined: the Price Check sheet is this
block's reading of it (7.6 price summary). T5 Quantity and Unit look up T4, which has no
grid yet (Section 8): they are BidSuite's values, as are the bid-rate Base Rate, Fringe and
Burden % (4D.3) and T10 inputs that are not exported (unit-rate basis).
TODO(design): a number with more than 15 digits cannot be held exactly in Excel; it is
written as text, so its formulas show Unknown.
"""

from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any

from openpyxl.utils import get_column_letter

from app.core.companysettings import business_unit_choices
from app.core.models import RATE_UNITS
from app.estimating import costsummaryprice, markups, reconcile
from app.estimating.estimategrid import OWNED_RENTAL
from app.estimating.grids import Column
from app.estimating.models import (
    CONFIDENCE,
    LINE_MARKERS,
    QTY_SOURCES,
    T6_BASES,
    T6_CATEGORIES,
    T6_TYPES,
    Bid,
)
from app.exports.contracts import Sheet
from app.exports.live import LiveBook, LiveCell, LiveSheet
from app.rules.contracts import CENT, Marker
from app.rules.tracked import Tracked

BLANK_ROWS = 200  # Product 3 Read Me: "Formula rows are pre-filled for 200 lines"
PRICE_CHECK = "T6 Price Check"
NA, KZ = "Not applicable", "Known zero"
UNKNOWN = '"Unknown"'

type Ref = Callable[[str], str]  # column name → cell reference on this row
type Formula = Callable[[Ref], str]


def lists() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Product 3 Lists A–N, spelled as in Product 3 (7.4b; Unit with the 8.2 metric units)."""
    return (
        ("Method", ("Counted", "Written Dimension", "Scaled", "Schedule", "Calculated")),
        ("Confidence", CONFIDENCE),
        ("Unit", (*RATE_UNITS, "M", "M2", "M3", "KG", "TONNE")),
        ("BU", tuple(code for code, _ in business_unit_choices())),
        ("QtySource", QTY_SOURCES),
        ("OwnedRental", OWNED_RENTAL),
        ("Marker", LINE_MARKERS),
        ("YN", ("Y", "N")),
        ("ShopField", ("Shop", "Field")),
        ("Process", ("Critical Clean", "Oxygen Clean", "Ultrasonic Clean", "Passivation",
                     "Field Clean", "AM Part Clean", "Fabrication", "Welding", "Blast and Paint")),
        ("Test", ("None", "Hydrostatic", "Pneumatic", "Cryogenic/Coldshock", "Bubble Point",
                  "Valve Recertification")),
        ("Category", T6_CATEGORIES),
        ("Basis", T6_BASES),
        ("MarkupType", T6_TYPES),
    )  # fmt: skip


def na(x: str) -> str:
    return f'LEFT({x},14)="{NA}"'


def v(x: str) -> str:
    """An input cell's value: "Known zero: <reason>" reads as 0 (5.1)."""
    return f'IF(LEFT({x},10)="{KZ}",0,{x})'


def _sum(parts: list[str], money: bool = True, exact: list[str] | None = None) -> str:
    """5.1 total of components: each a number or Not applicable, else Unknown; all Not
    applicable gives Not applicable. exact (BS-098, owner's decision 2026-12-28: BidSuite's
    rounding wins): the unrounded value of each part, added and then rounded once, as
    estimate.compute does (stored at 4 places, shown to the cent)."""
    complete = ",".join(f"OR(ISNUMBER({p}),{na(p)})" for p in parts)
    all_na = ",".join(na(p) for p in parts)
    added = "+".join(f"N({p})" for p in parts)
    if exact is not None:
        added = "+".join(f"IF(ISNUMBER({p}),{e},0)" for p, e in zip(parts, exact, strict=True))
        added = f"ROUND({added},4)"
    value = f"ROUND({added},2)" if money else added
    return f'IF(AND({complete}),IF(AND({all_na}),"{NA}",{value}),{UNKNOWN})'


T5: dict[str, Formula] = {
    "labor_hours": lambda c: (
        f'=IF({c("item_id")}="","",IF({na(c("prod_rate"))},"{NA}",'
        f"IF(AND(COUNT({c('qty')},{v(c('prod_rate'))})=2,N({v(c('prod_rate'))})<>0),"
        f"{c('qty')}/{v(c('prod_rate'))},{UNKNOWN})))"
    ),
    "labor_cost": lambda c: (
        f'=IF({c("labor_hours")}="","",IF({c("labor_hours")}="{NA}","{NA}",'
        f"IF(COUNT({c('labor_hours')},{c('base_rate')},{c('fringe')},{c('burden_pct')})=4,"
        f"ROUND({c('labor_hours')}*({c('base_rate')}+{c('fringe')})*(1+{c('burden_pct')}),2),"
        f"{UNKNOWN})))"
    ),
    "mat_cost": lambda c: (
        f'=IF({c("qty")}="","",IF({na(c("mat_unit_cost"))},"{NA}",'
        f"IF(COUNT({c('qty')},{v(c('mat_unit_cost'))})=2,"
        f"ROUND({c('qty')}*{v(c('mat_unit_cost'))},2),{UNKNOWN})))"
    ),
    "equip_cost": lambda c: (
        f'=IF({c("equip_hours")}="","",IF({na(c("equip_hours"))},"{NA}",'
        f"IF(COUNT({v(c('equip_hours'))},{v(c('equip_rate'))})=2,"
        f"ROUND({v(c('equip_hours'))}*{v(c('equip_rate'))},2),{UNKNOWN})))"
    ),
    "direct_cost": lambda c: (
        f'=IF({c("labor_cost")}="","",'
        + _sum(
            [c("labor_cost"), c("mat_cost"), c("equip_cost"), v(c("sub_cost")), v(c("odc"))],
            exact=[
                f"{c('labor_hours')}*({c('base_rate')}+{c('fringe')})*(1+{c('burden_pct')})",
                f"{c('qty')}*{v(c('mat_unit_cost'))}",
                f"{v(c('equip_hours'))}*{v(c('equip_rate'))}",
                v(c("sub_cost")),
                v(c("odc")),
            ],
        )
        + ")"
    ),
}

T6: dict[str, Formula] = {
    "amount": lambda c: (
        f'=IF({c("markup_id")}="","",IF(AND({c("basis")}="Fixed",{na(c("rate"))}),"{NA}",'
        f'IF({c("basis")}="Fixed",IF(ISNUMBER({v(c("rate"))}),ROUND({v(c("rate"))},2),{UNKNOWN}),'
        f'IF({c("basis")}="% of Cost",IF(COUNT({v(c("rate"))},{v(c("base_amount"))})=2,'
        f"ROUND({v(c('rate'))}*{v(c('base_amount'))},2),{UNKNOWN}),"
        f'IF({c("basis")}="Per Duration",IF(COUNT({v(c("rate"))},{v(c("duration"))})=2,'
        f"ROUND({v(c('rate'))}*{v(c('duration'))},2),{UNKNOWN}),{UNKNOWN})))))"
    ),
}


def _range(sheet: str, letter: str, last: int) -> str:
    return f"'{sheet.replace(chr(39), chr(39) * 2)}'!${letter}$2:${letter}${last}"


def _t10(basis: str, rollup: Callable[[str], str]) -> dict[str, Formula]:
    """The 7.7 formulas for one T10 line, by its unit-rate basis (not in the file)."""
    q = "owner_qty" if basis == reconcile.OWNER else "internal_qty"
    lump = basis == reconcile.LUMP
    out: dict[str, Formula] = {
        "cost_rollup": lambda c: "=" + rollup(c("bid_item")),
        "selling_price": lambda c: "="
        + _sum([c("cost_rollup"), v(c("alloc_indirects")), v(c("alloc_markup"))]),
        "unit_price": lambda c: (
            f"={c('selling_price')}" if lump else
            f"=IF(COUNT({c('selling_price')},{v(c(q))})=2,IF({v(c(q))}<>0,IFERROR(IF(ABS("
            f"LOG10(VALUE({c('rounding_rule')}))-ROUND(LOG10(VALUE({c('rounding_rule')})),0))"
            f"<1E-9,ROUND({c('selling_price')}/{v(c(q))},"
            f"-ROUND(LOG10(VALUE({c('rounding_rule')})),0)),{UNKNOWN}),{UNKNOWN}),{UNKNOWN}),"
            f"{UNKNOWN})"
        ),
        "extended": lambda c: (
            f"={c('selling_price')}" if lump else
            f"=IF(COUNT({v(c(q))},{c('unit_price')})=2,"
            f"ROUND({v(c(q))}*{c('unit_price')},2),{UNKNOWN})"
        ),
        "evaluated_amount": lambda c: (
            f'=IF({c("in_evaluated_total")}="Y",{c("extended")},"{NA}")'
        ),
        "difference": lambda c: (
            f"=IF(COUNT({c('extended')},{c('selling_price')})=2,"
            f"ROUND({c('extended')}-{c('selling_price')},2),{UNKNOWN})"
        ),
    }  # fmt: skip
    if basis == reconcile.OWNER:
        out["qty_variance"] = lambda c: (
            f"=IF(COUNT({v(c('owner_qty'))},{v(c('internal_qty'))})=2,"
            f"{v(c('owner_qty'))}-{v(c('internal_qty'))},{UNKNOWN})"
        )
    return out


def _number(t: Tracked) -> LiveCell | None:
    """A known value as a number; Unknown, Not applicable and Known zero stay words."""
    if t.value is None or t.marker is Marker.KNOWN_ZERO:
        return None
    if len(t.value.normalize().as_tuple().digits) > 15:
        return None  # TODO(design): more digits than Excel holds: kept as text
    note = str(Marker.NOT_VERIFIED.value) if t.marker is Marker.NOT_VERIFIED else ""
    return LiveCell(number=t.value, note=note)


class _Grid:
    """One exported grid: its columns, rows, sheet and column letters."""

    def __init__(self, cols: list[Column], rows: list[Any], sheet: Sheet) -> None:
        self.cols, self.rows, self.sheet = cols, rows, sheet
        self.index = {c.name: i for i, c in enumerate(cols)}
        self.last = len(rows) + 1 + BLANK_ROWS

    def letter(self, name: str) -> str:
        return get_column_letter(self.index[name] + 1)

    def ref(self, r: int) -> Ref:
        return lambda name: f"{self.letter(name)}{r}"

    def col(self, name: str) -> str:
        return _range(self.sheet.name, self.letter(name), self.last)

    def live(
        self,
        formulas: Callable[[Any], Mapping[str, Formula]],
        blank: Mapping[str, Formula] | None = None,
        lists: Mapping[int, str] | None = None,
    ) -> LiveSheet:
        cells: dict[tuple[int, int], LiveCell] = {}
        for i, row in enumerate(self.rows):
            made = formulas(row)
            for name, j in self.index.items():
                if name in made:
                    cells[i, j] = LiveCell(formula=made[name](self.ref(i + 2)))
                elif self.cols[j].kind in ("tracked", "formula") and self.cols[j].read is None:
                    number = _number(getattr(row, name))
                    if number is not None:
                        cells[i, j] = number
        templates = {self.index[n]: _template(f, self.ref) for n, f in (blank or {}).items()}
        return LiveSheet(
            cells=cells,
            blank_formulas=templates,
            blank_rows=BLANK_ROWS if blank else 0,
            lists=lists or {},
        )


def _template(formula: Formula, ref: Callable[[int], Ref]) -> str:
    """A row formula with its row number as "{r}" (braces in the formula are doubled)."""
    marker = 999_999_9
    text = formula(ref(marker)).replace("{", "{{").replace("}", "}}")
    return text.replace(str(marker), "{r}")


def _money(t: Tracked) -> LiveCell | str:
    return str(t.marker.value) if t.value is None else LiveCell(number=t.rounded(CENT).value)


def _fraction(t: Tracked) -> LiveCell | str:
    return str(t.marker.value) if t.value is None else LiveCell(number=t.rounded().value)


def _price_check(bid: Bid, t5: _Grid, t6: _Grid) -> tuple[Sheet, LiveSheet]:
    """7.6 price summary worked out live from the T5 and T6 sheets, beside BidSuite's."""
    summary = markups.price_summary(bid)
    filled5 = f'--({t5.col("item_id")}<>"")'
    filled6 = f'--({t6.col("markup_id")}<>"")'
    cats = t6.col("category")
    overhead_fee = f'(({cats}="Overhead")+({cats}="Fee"))'
    indirect = f'{filled6}*({cats}<>"Overhead")*({cats}<>"Fee")'
    marks = f"{filled6}*{overhead_fee}"

    def total(mask: str, values: str) -> str:
        return (
            f'=IF(SUMPRODUCT({mask}*({values}="Unknown"))>0,{UNKNOWN},'
            f"ROUND(SUMPRODUCT({mask},{values}),2))"
        )

    direct, amounts = t5.col("direct_cost"), t6.col("amount")
    by_summary = costsummaryprice.in_use(bid) is not None  # 7.15.3: no T6 row is in the price

    def priced(mask: str, ours: Tracked) -> str:
        if not by_summary:
            return total(mask, amounts)
        return f"={UNKNOWN if ours.value is None else ours.value}"

    lines: list[tuple[str, str, LiveCell | str, str]] = [
        ("Total Direct Cost (T5)", total(filled5, direct),
         _money(summary.direct.as_tracked()), "0.005"),
        ("Unpriced T5 lines", f'=SUMPRODUCT({filled5}*({direct}="Unknown"))',
         LiveCell(number=Decimal(summary.direct.unknown_count)), "0.5"),
        ("Indirects (Cost Summary)" if by_summary
         else "Indirects (T6: every category but Overhead and Fee)",
         priced(indirect, summary.indirects.as_tracked()),
         _money(summary.indirects.as_tracked()), "0.005"),
        ("Markups (Cost Summary)" if by_summary else "Markups (T6: Overhead and Fee)",
         priced(marks, summary.markups.as_tracked()),
         _money(summary.markups.as_tracked()), "0.005"),
        ("Cost (direct + indirects)", f"=IF(COUNT(B2,B4)=2,B2+B4,{UNKNOWN})",
         _money(summary.cost), "0.005"),
        ("Markup on cost (markups / cost)",
         f"=IF(COUNT(B5,B6)=2,IF(B6<>0,B5/B6,{UNKNOWN}),{UNKNOWN})",
         _fraction(summary.markup), "0.00005"),
        ("Selling price (cost x (1 + markup))",
         f"=IF(COUNT(B6,B7)=2,ROUND(B6*(1+B7),2),{UNKNOWN})", _money(summary.price), "0.005"),
        ("Margin on revenue ((price - cost) / price)",
         f"=IF(COUNT(B6,B8)=2,IF(B8<>0,(B8-B6)/B8,{UNKNOWN}),{UNKNOWN})",
         _fraction(summary.margin), "0.00005"),
    ]  # fmt: skip
    cells: dict[tuple[int, int], LiveCell] = {}
    rows = []
    for i, (label, formula, ours, tolerance) in enumerate(lines):
        r = i + 2
        cells[i, 1] = LiveCell(formula=formula)
        if isinstance(ours, LiveCell):
            cells[i, 2] = ours
        cells[i, 3] = LiveCell(
            formula=f'=IF(B{r}=C{r},"Matches",IF(AND(ISNUMBER(B{r}),ISNUMBER(C{r})),'
            f'IF(ABS(B{r}-C{r})<{tolerance},"Matches","Differs"),"Differs"))'
        )
        rows.append((label, "", ours if isinstance(ours, str) else "", ""))
    headers = ("Line", "In this file (live)", "BidSuite at export", "Check")
    sheet = Sheet(PRICE_CHECK, PRICE_CHECK, headers, tuple(rows), read_only=frozenset({1, 3}))
    return sheet, LiveSheet(cells=cells)


def live_book(
    bid: Bid, data: Mapping[str, tuple[list[Column], list[Any]]], sheets: Mapping[str, Sheet]
) -> LiveBook:
    """The live parts for the workbook sheets_for(bid) wrote (keys are grid keys)."""
    t5 = _Grid(*data["estimate"], sheets["estimate"])
    t6 = _Grid(*data["markups"], sheets["markups"])
    t10 = _Grid(*data["bidform"], sheets["bidform"])
    filled = f'--({t5.col("item_id")}<>"")'
    direct = t5.col("direct_cost")

    def rollup(bid_item: str) -> str:
        """Total of T5 Total Direct Cost for this Bid Item/CLIN (7.7 step 1)."""
        mask = f"{filled}*({t5.col('bid_item')}={bid_item})"
        return (
            f'IF(SUMPRODUCT({mask})=0,{UNKNOWN},IF(SUMPRODUCT({mask}*({direct}="Unknown"))>0,'
            f'{UNKNOWN},IF(SUMPRODUCT({mask}*(LEFT({direct},14)="{NA}"))=SUMPRODUCT({mask}),'
            f'"{NA}",ROUND(SUMPRODUCT({mask},{direct}),2))))'
        )

    formulas = T5
    if costsummaryprice.in_use(bid):  # 7.15.3: labor is the line's share, not hours x rate
        formulas = {k: f for k, f in T5.items() if k not in ("labor_cost", "direct_cost")}
        formulas["direct_cost"] = lambda c: f'=IF({c("labor_cost")}="","",' + _sum(
            [c("labor_cost"), c("mat_cost"), c("equip_cost"), v(c("sub_cost")), v(c("odc"))]
        ) + ")"  # fmt: skip
    parts = {
        "estimate": t5.live(lambda row: formulas, formulas, {t5.index["business_unit"]: "BU"}),
        "markups": t6.live(lambda row: T6, T6),
        "bidform": t10.live(lambda row: _t10(row.unit_rate_basis, rollup)),
    }
    return LiveBook(lists=lists(), sheets=parts, extra=(_price_check(bid, t5, t6),))
