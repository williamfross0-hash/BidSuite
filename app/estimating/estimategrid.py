"""The T5 estimate grid (block B20b; design 7.4b T5, 7.6, 11.6 grids).

The Product 3 "T5 Estimate" sheet on the B19a grid engine: its 38 columns in its order,
headers word for word from the workbook. The ten formula columns are read-only and show
their formula (7.6 "All formulas are visible in the grid"); every save goes through
estimate.save_line(), which works the formulas out again (B20a). Unknown shows as Unknown.

TODO(design): a Calculated quantity (-EST lines, 7.6) has no T5 input column (Quantity is a
formula column): it is entered in three row-form fields (quantity, unit, formula and source)
that are not grid columns and are not exported.
TODO(design): Estimator is a person on the bid team (Product 3's example cell reads
"Initials"); it exports the username.
TODO(design): a Not verified value reads "40 (Not verified)" on the grid and in the CSV; the
7.9 workbook export decides its own cell format.
"""

from dataclasses import replace
from typing import Any

from django.db import transaction

from app.core import productionrates
from app.core.models import RATE_UNITS, ProductionRate, User
from app.estimating import costsummaryprice, estimate, reprice, repricing, wagedecisions
from app.estimating.grids import Column, Grid, GridInputError, register, tracked_input
from app.estimating.models import CONFIDENCE, LINE_MARKERS, QTY_SOURCES, Bid, EstimateLine
from app.rules.tracked import Marker, Tracked

OWNED_RENTAL = ("Owned", "Rental")  # 7.4b Lists OwnedRental
CALC_FIELDS = ("calc_qty", "calc_unit", "calc_basis")
RATE_TABLE = "the bid rate table (4D.3) row for the Wage Classification"

# Product 3 T5 row-2 formulas (7.4b; letters are the T5 columns) and the 7.6 rules behind them.
FORMULAS = {
    "qty": 'Takeoff: H = IFERROR(INDEX(T4!S, MATCH(Item ID, T4!A, 0)), "Unknown") (T4 Quantity'
    " with Waste, never retyped); Calculated: the quantity entered with its formula and"
    " source; Owner: Unknown (used only on T10, never to cost the work)",
    "unit": 'Takeoff: I = IFERROR(INDEX(T4!P, MATCH(Item ID, T4!A, 0)), "Unknown");'
    " Calculated: the unit entered",
    "labor_hours": 'N = IF(AND(COUNT(H,L)=2, L<>0), H/L, "Unknown")',
    "base_rate": f"From {RATE_TABLE}; Not verified without a Wage Decision ID/Mod",
    "fringe": f"From {RATE_TABLE}; Not verified without a Wage Decision ID/Mod",
    "burden_pct": f"From {RATE_TABLE} (a fraction: 0.30 = 30%)",
    "labor_cost": 'T = IF(COUNT(N,Q,R,S)=4, N*(Q+R)*(1+S), "Unknown")',
    "mat_cost": 'X = IF(COUNT(H,U)=2, H*U, "Unknown")',
    "equip_cost": 'AD = IF(COUNT(AB,AC)=2, AB*AC, "Unknown")',
    "direct_cost": 'AH = IF(COUNT(T,X,AD,AF,AG)=5, T+X+AD+AF+AG, "Unknown"); a Not'
    " applicable component counts with its reason (5.1)",
}
ERROR_COLUMN = {"qty": "calc_qty"}  # save_line's key → the form field the person typed


# BS-010: the cost parts each kind of line does not use. The person picks the kind; BidSuite
# only writes "Not applicable" in the parts that kind leaves out. Nothing is stored for it.
LINE_KINDS = {
    "Labor only": ("mat_unit_cost", "equip_hours", "sub_cost", "odc"),
    "Labor and material": ("equip_hours", "sub_cost", "odc"),
    "Labor, material and equipment": ("sub_cost", "odc"),
    "Material or supply only": ("prod_rate", "equip_hours", "sub_cost", "odc"),
    "Subcontract only": ("prod_rate", "mat_unit_cost", "equip_hours", "odc"),
}


def _mark_unused(values: dict[str, Any]) -> None:
    """Not applicable in every part the chosen kind of line leaves out; a part that holds an
    amount is refused, never overwritten."""
    kind = values["line_kind"]
    unused = LINE_KINDS.get(kind, ())
    amounts = {
        n: f'has an amount, but the kind of line is "{kind}"'
        for n in (*unused, *(("equip_rate",) if "equip_hours" in unused else ()))
        if values[n].value is not None and values[n].marker is not Marker.KNOWN_ZERO
    }
    if amounts:
        raise GridInputError(amounts)
    for name in unused:
        if values[name].marker is Marker.UNKNOWN:
            values[name] = Tracked.not_applicable(f"{kind} line")
    if "prod_rate" in unused and not values["wage_class"]:
        values["wage_decision"] = ""  # no labor: the decision a new line starts with is not used


def _company_rate(values: dict[str, Any]) -> ProductionRate | None:
    """The picked rate goes to the line's empty rate and basis (B160); a rate the person typed
    is never overwritten."""
    rate = productionrates.pick(values["company_rate"]) if values["company_rate"] else None
    if rate is None:
        return None
    typed: Tracked = values["prod_rate"]
    if typed.marker is not Marker.UNKNOWN and typed.value != rate.per_hour:
        raise GridInputError({"company_rate": "the line has its own production rate: clear one"})
    if rate.wage_class and values["wage_class"] not in ("", rate.wage_class):
        raise GridInputError(
            {"company_rate": f"this rate is for {rate.wage_class}, not {values['wage_class']}"}
        )
    values["prod_rate"] = productionrates.value(rate)
    values["prod_basis"] = values["prod_basis"] or productionrates.basis(rate)
    values["wage_class"] = values["wage_class"] or rate.wage_class
    return rate


def _formula(name: str, header: str) -> Column:
    return Column(name, header, "formula", formula=FORMULAS[name])


def _owned(row: EstimateLine) -> str:
    return {True: "Owned", False: "Rental"}.get(row.equip_owned, "")  # type: ignore[arg-type]


def _calc(row: EstimateLine, what: str) -> str:
    if row.quantity_source != "Calculated":
        return ""
    qty: Tracked = getattr(row, "qty")  # noqa: B009 (TrackedField property)
    if what == "calc_qty":
        return tracked_input(qty)
    if what == "calc_unit":
        return row.unit
    return "" if qty.marker is Marker.UNKNOWN else qty.source_ref or ""


def save(bid: Bid, user: User, item_id: str, values: dict[str, Any], row: Any) -> EstimateLine:
    """The grid's save hook: the parsed columns become LineInputs for estimate.save_line()."""
    source = values["quantity_source"]
    qty: Tracked = values["calc_qty"]
    unit, basis = values["calc_unit"], values["calc_basis"]
    if source != "Calculated":
        given = {
            "calc_qty": qty.marker is not Marker.UNKNOWN,
            "calc_unit": unit,
            "calc_basis": basis,
        }
        errors = {k: "only for a Calculated quantity" for k, v in given.items() if v}
        if errors:
            raise GridInputError(errors)
    elif qty.marker is not Marker.UNKNOWN:
        if not basis:
            raise GridInputError(
                {"calc_basis": "a Calculated quantity needs its formula and source"}
            )
        qty = replace(qty, source_ref=basis)
    rate = _company_rate(values)
    _mark_unused(values)
    unit_cell = values["business_unit"]
    inputs = estimate.LineInputs(
        quantity_source=source,
        prod_rate=values["prod_rate"],
        mat_unit_cost=values["mat_unit_cost"],
        equip_hours=values["equip_hours"],
        equip_rate=values["equip_rate"],
        sub_cost=values["sub_cost"],
        odc=values["odc"],
        qty=qty if source == "Calculated" else None,
        unit=unit if source == "Calculated" else "",
        texts={k: values[k] for k in estimate.TEXT_COLUMNS},
        business_unit=unit_cell.code if unit_cell is not None else None,
        estimator=values["estimator"],
        mat_asof=values["mat_asof"],
        equip_owned={"Owned": True, "Rental": False}.get(values["equip_owned"]),
    )
    try:
        with transaction.atomic():
            line = estimate.save_line(bid, item_id, inputs, by=user)
            if rate is not None and line.unit and line.unit != rate.unit:
                raise GridInputError(
                    {"company_rate": f"the rate is per {rate.unit}, the line is in {line.unit}"}
                )
        return line
    except GridInputError as exc:
        raise GridInputError({ERROR_COLUMN.get(k, k): v for k, v in exc.errors.items()}) from exc


def _old_rates(bid: Bid) -> list[str]:
    """BS-110: lines that do not use the bid's current labor rates."""
    n = reprice.count(bid)
    if not n:
        return []
    lines = "line does" if n == 1 else "lines do"
    return [f"{n} estimate {lines} not use this bid's current labor rates: re-price them below"]


def _linked(bid: Bid) -> list[str]:
    """8.9.4: takeoff lines that a linked total counts and another estimate line uses too."""
    from app.takeoff import linkedtotals  # noqa: PLC0415 (takeoff builds on estimating)

    return linkedtotals.double_counted(bid)


GRID = Grid(
    key="estimate",
    template="T5",
    title="Estimate",
    model=EstimateLine,
    save=save,
    initial=wagedecisions.line_start,
    notices=lambda bid: [
        *costsummaryprice.estimate_notice(bid),
        *_old_rates(bid),
        *_linked(bid),
        *repricing.price_notes(bid),
        *repricing.other_item_quotes(bid),
    ],
    columns=(
        Column("item_id", "Item ID", required=True),
        Column("takeoff_rev", "Takeoff Revision"),
        Column("business_unit", "Business Unit", "unit"),
        Column("bid_item", "Bid Item/CLIN"),
        Column("work_package", "Work Package"),
        Column("cost_code", "Cost Code"),
        Column("description", "Description"),
        _formula("qty", "Quantity"),
        Column(
            "unit", "Unit", "formula", formula=FORMULAS["unit"], read=lambda r: r.unit or "Unknown"
        ),
        Column("quantity_source", "Quantity Source", "choice", QTY_SOURCES, required=True),
        Column("crew_id", "Crew ID"),
        Column("prod_rate", "Production Rate (units per labor-hour)", "tracked"),
        Column("prod_basis", "Production Basis (incl. season)"),
        _formula("labor_hours", "Labor Hours"),
        Column("wage_class", "Wage Classification"),
        Column("wage_decision", "Wage Decision ID/Mod"),
        _formula("base_rate", "Base Rate ($/hr)"),
        _formula("fringe", "Fringe ($/hr)"),
        _formula("burden_pct", "Burden %"),
        _formula("labor_cost", "Labor Cost"),
        Column("mat_unit_cost", "Material Unit Cost", "tracked"),
        Column("mat_quote_id", "Material Quote ID"),
        Column("mat_asof", "Material As-Of", "date"),
        _formula("mat_cost", "Material Cost"),
        Column("equip_id", "Equipment ID"),
        Column("equip_owned", "Owned/Rental", "choice", OWNED_RENTAL, read=_owned),
        Column("equip_includes", "Equipment Rate Includes"),
        Column("equip_hours", "Equipment Hours", "tracked"),
        Column("equip_rate", "Equipment Rate ($/hr)", "tracked"),
        _formula("equip_cost", "Equipment Cost"),
        Column("sub_level_id", "Subcontract Level ID"),
        Column("sub_cost", "Subcontract Cost", "tracked"),
        Column("odc", "Other Direct Cost", "tracked"),
        _formula("direct_cost", "Total Direct Cost"),
        Column("basis_notes", "Basis Notes"),
        Column("estimator", "Estimator", "person"),
        Column("confidence", "Confidence", "choice", CONFIDENCE),
        Column("marker", "Marker", "choice", LINE_MARKERS),
        # BS-010: a row-form input only, blank on every opening; not a T5 column.
        Column(
            "line_kind",
            "Kind of line (fills the unused cost parts with Not applicable)",
            "choice",
            tuple(LINE_KINDS),
            export=False,
            listed=False,
            read=lambda r: "",
        ),
        # B160: a row-form input only: copies a company production rate to the line.
        Column(
            "company_rate",
            "Use a company production rate",
            "choice",
            offered=lambda: tuple(productionrates.label(r) for r in productionrates.current()),
            export=False,
            listed=False,
            read=lambda r: "",
        ),
        # Row-form inputs for a Calculated quantity (-EST lines, 7.6); not T5 columns.
        Column(
            "calc_qty",
            "Calculated quantity",
            "tracked",
            export=False,
            listed=False,
            read=lambda r: _calc(r, "calc_qty"),
        ),  # fmt: skip
        Column(
            "calc_unit",
            "Calculated unit",
            "choice",
            RATE_UNITS,
            export=False,
            listed=False,
            read=lambda r: _calc(r, "calc_unit"),
        ),  # fmt: skip
        Column(
            "calc_basis",
            "Calculated quantity: formula and source",
            export=False,
            listed=False,
            read=lambda r: _calc(r, "calc_basis"),
        ),  # fmt: skip
    ),
)


def load() -> None:
    """Called by apps.py: register the T5 grid (key "estimate")."""
    register(GRID)
