"""The T6 indirects and markups grid (block B21a; design 7.4b T6, 7.6, 11.6 grids).

The Product 3 "T6 Indirects and Markups" sheet on the B19a grid engine: its 14 columns in
A–N order, headers word for word from the workbook. Calculated Amount is a formula column:
it is never typed and is worked out again on every save (markups.prepare).

TODO(design): a % of Cost rate is typed as a fraction (0.10 = 10%), as Product 3's E×F
implies; Approver is a person on the bid team (Product 3's example cell reads "Unknown").
"""

from app.estimating import markups
from app.estimating.grids import Column, Grid, register
from app.estimating.models import T6_BASES, T6_CATEGORIES, T6_TYPES, Markup

YN = ("Y", "N")  # 7.4b Lists YN


def _yn(row: Markup) -> str:
    return {True: "Y", False: "N"}.get(row.ocip_enrolled, "")  # type: ignore[arg-type]


GRID = Grid(
    key="markups",
    template="T6",
    title="Indirects and Markups",
    model=Markup,
    prepare=markups.prepare,
    columns=(
        Column("markup_id", "Markup ID", required=True),
        Column("category", "Category", "choice", T6_CATEGORIES, required=True),
        Column("basis", "Basis", "choice", T6_BASES, required=True),
        Column("applies_to", "Applies To"),
        Column("rate", "Rate or Amount", "tracked"),
        Column("base_amount", "Base Amount (for % of Cost)", "tracked"),
        Column("duration", "Duration (for Per Duration)", "tracked"),
        Column("duration_unit", "Duration Unit"),
        Column("amount", "Calculated Amount", "formula", formula=markups.FORMULA),
        Column("on_cost_or_margin", "Markup on Cost or Margin on Revenue", "choice", T6_TYPES),
        Column("source_approval", "Source/Approval"),
        Column("ocip_enrolled", "OCIP/CCIP Enrolled (Y/N)", "choice", YN, read=_yn),
        Column("contingency_owner", "Contingency Owner"),
        Column("approver", "Approver", "person"),
    ),
)


def load() -> None:
    """Called by apps.py: register the T6 grid (key "markups")."""
    register(GRID)
