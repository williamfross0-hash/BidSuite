"""The T9 risk log grid (block B21b; design 7.4c T9, 11.6 grids).

The Product 3 Word "T9. Risk log" on the B19a grid engine: its 14 headers word for word in
Word order (Appendix B Q24). Affected Item IDs are kept in risk_item (B19b link tables);
the Word column "Affected Item IDs/Work Package" also shows the work_package text, which
is typed in its own row-form field. Low, Most Likely, High and Carried are Tracked money
(B20b input: blank = Unknown, a bare 0 refused, "Known zero: <reason>" and
"Not applicable: <reason>" allowed); an Unknown exposure is shown and exported as Unknown,
never 0 (5.1).

TODO(design): 7.4c T9 column 4 is one Word header for two columns (risk_item +
work_package): the cell reads "<Item IDs> / Work package: <text>" (either part left out
when empty). 7.4c gives no Risk ID format: typed once, unique per bid, never changed.
Category and Status are free text (7.4c "text"); Treatment may be left blank (no NOT NULL).
TODO(design): 7.4c "approval_record when material": not built (no approval_record table);
a T9 Contingency row is not linked to a T6 Contingency row (7.4c/7.6 do not link them).
"""

from typing import Any

from app.estimating.grids import Column, Grid, item_ids_text, register
from app.estimating.models import T9_MATERIAL, T9_TREATMENTS, Risk, RiskItem


def _affected(row: Risk) -> str:
    """T9 "Affected Item IDs/Work Package" as shown in the grid and the export."""
    parts = [item_ids_text(row)]
    if row.work_package:
        parts.append(f"Work package: {row.work_package}")
    return " / ".join(p for p in parts if p)


def prepare(row: Any) -> None:
    """A new row takes the bid's latest version (7.4c version_id; TODO(design) above Risk)."""
    if row.version_id is None:
        row.version = row.bid.versions.order_by("-seq").first()


def load() -> None:
    """Called by apps.py; the grid is registered when this module is imported."""


GRID = register(
    Grid(
        key="risks",
        template="T9",
        title="Risk log",
        model=Risk,
        initial=lambda bid: {"material": "Unknown"},
        prepare=prepare,
        columns=(
            Column("risk_id", "Risk ID", required=True),
            Column("description", "Description", required=True),
            Column("category", "Category"),
            Column(
                "item_links",
                "Affected Item IDs/Work Package",
                "items",
                target=RiskItem,
                read=_affected,
            ),
            Column("work_package", "Work Package", listed=False, export=False),
            Column("low", "Low Exposure", "tracked"),
            Column("likely", "Most Likely Exposure", "tracked"),
            Column("high", "High Exposure", "tracked"),
            Column(
                "treatment",
                "Treatment (Price/Contingency/Exclude/Qualify/Accept)",
                "choice",
                T9_TREATMENTS,
            ),
            Column("carried", "Carried Amount", "tracked"),
            Column("basis", "Basis", required=True),
            Column("owner", "Owner", "person", required=True),
            Column("approver", "Approver", "person"),
            Column("material", "Material (Y/N/Unknown)", "choice", T9_MATERIAL, required=True),
            Column("status", "Status"),
        ),
    )
)
