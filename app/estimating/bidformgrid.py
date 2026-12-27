"""The T10 bid-form reconciliation grid (block B24b; design 7.7, 7.4 bidform_line, 11.6 grids).

The Product 3 Word "T10. Bid-form reconciliation" on the B19a grid engine: its 20 headers
word for word in Word order (Appendix B Q24). A row is saved only through
app.estimating.reconcile.save_line(), which works out the formula columns (7.7 steps 1-4);
they are never typed. Owner Quantity, Internal Quantity, Allocated Indirects and Allocated
Markup are Tracked (B20b input: blank = Unknown, a bare 0 refused, "Known zero: <reason>" /
"Not applicable: <reason>"); an Unknown is shown and exported as Unknown, never 0 (5.1).
The grid shows the bid's latest version only (7.4 version_id), as reconcile.lines() does.

Explanation, and the difference category and approval behind it, are set only by
reconcile.approve_difference() (a Pricing Approver action, 7.7 step 5): read-only here.

TODO(design): 7.4 gives "form TEXT" with no CHECK: Form is free text (the Word header names
SF 1442/SF 1449/SF 18/AIA/Owner/Prime). The unit-rate basis and the T9 risk of the quantity
variance (7.4 unit_rate_basis, qty_variance_risk_id) have no Word column: row-form inputs,
not exported. The difference category and approval have no Word column: shown read-only on
the row form, not exported.
"""

from typing import Any

from app.core.models import User
from app.estimating import reconcile, repricing
from app.estimating.grids import Column, Grid, register
from app.estimating.models import T10_LINE_TYPES, T10_RATE_BASES, Bid, BidformLine, Risk

YN = ("Y", "N")
ENTERED = "Set by the Pricing Approver's approval of the difference (7.7 step 5)"


def _yn(row: BidformLine) -> str:
    return "Y" if row.in_evaluated_total else "N"


def _explanation(row: BidformLine) -> str:
    return row.explanation


def _category(row: BidformLine) -> str:
    if not row.difference_category:
        return "None"
    approval = row.explanation_approval
    who = f"; approved by {approval.official_name}" if approval is not None else ""
    return f"{row.difference_category}{who}"


def _scope(bid: Bid) -> dict[str, Any]:
    """The latest version's lines only (a bid with no version shows no lines)."""
    return {"version": bid.versions.order_by("-seq").first()}


def save(bid: Bid, user: User, bid_line: str, values: dict[str, Any], row: Any) -> BidformLine:
    """The grid's save hook: the parsed columns become LineInputs for reconcile.save_line()."""
    inputs = reconcile.LineInputs(
        bid_item=values["bid_item"],
        unit_rate_basis=values["unit_rate_basis"],
        line_type=values["line_type"],
        in_evaluated_total=values["in_evaluated_total"] == "Y",
        owner_qty=values["owner_qty"],
        internal_qty=values["internal_qty"],
        alloc_indirects=values["alloc_indirects"],
        alloc_markup=values["alloc_markup"],
        rounding_rule=values["rounding_rule"],
        form=values["form"],
        description=values["description"],
        unit=values["unit"],
        qty_variance_risk_id=values["qty_variance_risk_id"] or None,
    )
    return reconcile.save_line(bid, bid_line, inputs, by=user)


def _check(values: dict[str, Any]) -> dict[str, str]:
    """BS-009: a rounding rule BidSuite cannot read made the unit price Unknown, unsaid."""
    rule = values["rounding_rule"]
    if not rule or reconcile.rounding_step(rule) is not None:
        return {}
    return {"rounding_rule": 'write the step: 0.01 (or "cent") or 1 (or "whole dollar")'}


def load() -> None:
    """Called by apps.py; the grid is registered when this module is imported."""


def _f(name: str, header: str, formula: str) -> Column:
    return Column(name, header, "formula", formula=formula)


GRID = register(
    Grid(
        key="bidform",
        template="T10",
        title="Bid-form reconciliation",
        model=BidformLine,
        save=save,
        check=_check,
        notices=repricing.price_notes,
        scope=_scope,
        prefetch=("explanation_approval",),
        columns=(
            Column("bid_line", "Bid Line", required=True),
            Column("bid_item", "Bid Item/CLIN"),
            Column("form", "Form (SF 1442/SF 1449/SF 18/AIA/Owner/Prime)"),
            Column("description", "Description"),
            Column("owner_qty", "Owner Quantity", "tracked"),
            Column("unit", "Unit"),
            Column("internal_qty", "Internal Quantity", "tracked"),
            Column(
                "unit_rate_basis",
                "Unit-rate basis",
                "choice",
                T10_RATE_BASES,
                required=True,
                listed=False,
                export=False,
            ),
            _f("qty_variance", "Quantity Variance", "Owner Quantity - Internal Quantity"),
            Column(
                "qty_variance_risk_id",
                "Quantity variance risk (T9 Risk ID)",
                "ref",
                target=Risk,
                target_id="risk_id",
                listed=False,
                export=False,
            ),
            _f(
                "unit_price",
                "Unit Price",
                "Selling Price / Owner Quantity (unit-rate basis), rounded by the Rounding Rule",
            ),
            _f("extended", "Extended Price", "Owner Quantity x Unit Price"),
            _f(
                "cost_rollup",
                "Estimate Cost Rollup",
                "Total of T5 Total Direct Cost for this Bid Item/CLIN",
            ),
            Column("alloc_indirects", "Allocated Indirects", "tracked"),
            Column("alloc_markup", "Allocated Markup", "tracked"),
            _f(
                "selling_price",
                "Selling Price",
                "Estimate Cost Rollup + Allocated Indirects + Allocated Markup",
            ),
            Column("rounding_rule", "Rounding Rule"),
            Column(
                "line_type",
                "Line Type (Base/Option/Alternate)",
                "choice",
                T10_LINE_TYPES,
                required=True,
            ),
            Column(
                "in_evaluated_total",
                "Included in Evaluated Total (Y/N)",
                "choice",
                YN,
                required=True,
                read=_yn,
            ),
            _f(
                "evaluated_amount",
                "Evaluated Amount",
                "Extended Price when Included in Evaluated Total = Y",
            ),
            _f("difference", "Difference", "Extended Price - Selling Price"),
            Column("explanation", "Explanation", "formula", formula=ENTERED, read=_explanation),
            Column(
                "difference_category",
                "Difference category and approval",
                "formula",
                formula=ENTERED,
                read=_category,
                listed=False,
                export=False,
            ),
        ),
    )
)
