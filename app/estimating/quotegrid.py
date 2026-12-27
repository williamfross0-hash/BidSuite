"""The T7 quote leveling grids and the B3 invitation log (block B22; design 7.4b T7, 7.4,
7.9b B3, 11.6 grids).

- "quotes" (T7): the 29 Product 3 "T7 Quote Leveling" headers in A–AC order. Adjustment
  Description, Amount and Basis (V–X) are read from the quote's level_adjustment rows
  (7.4b "multiple adjustments are summed into W with their bases listed"); Leveled Amount
  (Y) is a formula column. The original amount and file cannot change once saved.
- "level-adjustments": the separate adjustment rows (7.4 level_adjustment), each with a
  basis; saving one re-levels its quote.
- "invitations": sub_invitation records for the B3 quote coverage and outreach log.

TODO(design): Product 3 header E reads "Internal (Example Service Co) Quote (Y/N)", a
placeholder company name; 7.4b's "Internal (service) Quote (Y/N)" is used (no company name
in the code, CLAUDE.md 1).
TODO(design): T7 "SAM.gov Exclusion Check Date ... Unchecked = Not verified": a blank date
is shown and exported as "Not verified".
TODO(design): level_adjustment and sub_invitation have no Product 3 or Word columns: the
headers are the 7.4 / 7.9b field names.

B55c1 adds the 7.4g §5 / §10 columns "ROM likely", "ROM range" and "Variance" (with the
flag in words), worked out on read from the package's Accepted ROM (romestimate.
quote_check), once per package on a page (Grid.preload). They are not exported: a ROM is
internal and never goes to a buyer or prime (7.4g §4, AT-ROM8).
TODO(design): 7.4g §10 names the three columns but not where the flag is shown: it is
written after the variance in the same cell.
"""

from collections.abc import Callable, Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.core.models import Item
from app.estimating import quotes, quotevalidity, repricing, romestimate
from app.estimating.grids import Column, Grid, register, tracked_text
from app.estimating.models import B3_RESPONSES, LevelAdjustment, QuoteLevel, SubInvitation
from app.rules.tracked import Tracked

YN = ("Y", "N")  # 7.4b Lists YN


def _yn(name: str) -> Callable[[Any], str]:
    return lambda row: {True: "Y", False: "N"}.get(getattr(row, name), "")


def _sam(row: QuoteLevel) -> str:
    day = row.sam_exclusion_check_date
    return day.isoformat() if day else "Not verified"


def _adj_text(name: str) -> Callable[[Any], str]:
    return lambda row: "; ".join(getattr(a, name) for a in quotes.adjustments(row))


def _adj_amount(row: QuoteLevel) -> str:
    return tracked_text(quotes.adjustment_total(quotes.adjustments(row)))


VALIDITY_FORMULA = "Expiration against the bid's due date and validity period (7.8a)"
ROM_FORMULA = "package's Accepted ROM (7.4g §5); internal, not exported"
CHECK = "_rom_check"  # the row's QuoteCheck, set by _preload or on first read


def _preload(rows: Sequence[Any]) -> None:
    """One ROM lookup per package shown on the page, shared by the three ROM columns."""
    found: dict[tuple[Any, str], tuple[Any, str]] = {}
    for row in rows:
        key = (row.bid_id, row.work_package)
        if key not in found:
            found[key] = romestimate.package_check(*key)
        setattr(row, CHECK, romestimate.quote_check(row, found[key]))


def _check(row: QuoteLevel) -> romestimate.QuoteCheck:
    check: romestimate.QuoteCheck | None = getattr(row, CHECK, None)
    if check is None:
        check = romestimate.quote_check(row)
        setattr(row, CHECK, check)
    return check


def _rom_likely(row: QuoteLevel) -> str:
    check = _check(row)
    return f"{tracked_text(check.likely)} ({check.rom_id})" if check.rom_id else "No ROM accepted"


def _rom_range(row: QuoteLevel) -> str:
    check = _check(row)
    if check.rom_id is None:
        return "No ROM accepted"
    return f"{tracked_text(check.low)} to {tracked_text(check.high)}"


def _percent(t: Tracked) -> str:
    if t.value is None:
        return str(t.marker.value)
    return f"{(t.value * 100).quantize(Decimal('0.1'), ROUND_HALF_UP)} %"


def _variance(row: QuoteLevel) -> str:
    """Variance and the flag in words (prompts, not rejections: 7.4g §5)."""
    check = _check(row)
    return f"{_percent(check.variance)} – {check.flag}: {check.message}"


QUOTES = Grid(
    key="quotes",
    template="T7",
    title="Quote Leveling",
    model=QuoteLevel,
    prepare=quotes.prepare,
    prefetch=("adjustments",),
    preload=_preload,
    notices=repricing.price_notes,
    columns=(
        Column("level_id", "Level ID", required=True),
        Column("item_id", "Item ID", "ref", target=Item, target_id="item_id"),
        Column("work_package", "Work Package"),
        Column("bidder", "Bidder"),
        Column(
            "internal_pfc_quote",
            "Internal (service) Quote (Y/N)",
            "choice",
            YN,
            read=_yn("internal_pfc_quote"),
        ),  # fmt: skip
        Column("quote_ref", "Quote Ref"),
        Column("quote_date", "Quote Date", "date"),
        Column("as_of", "As-Of", "date", required=True),
        Column("expires", "Expiration", "date"),
        Column(
            "validity",
            "Validity",
            "formula",
            formula=VALIDITY_FORMULA,
            export=False,
            read=lambda row: quotevalidity.validity(row).words,
        ),  # B81a, 7.8a: a warning, no release check
        Column("addenda_ack", "Addenda Acknowledged"),
        Column("original_amount", "Original Quote Amount", "tracked"),
        Column("original_attachment", "Original quote file", "file", required=True, export=False),
        Column("scope_in", "Scope Included"),
        Column("scope_out", "Scope Excluded"),
        Column("freight", "Freight", "tracked"),
        Column("tax", "Tax", "tracked"),
        Column("bond", "Bond", "tracked"),
        Column("alternates", "Alternates"),
        Column("lead_time", "Lead Time"),
        Column("flowdown_exceptions", "Flowdown Exceptions"),
        Column("sam_exclusion_check_date", "SAM.gov Exclusion Check Date", "date", read=_sam),
        Column("domestic_content_evidence", "Domestic-Content Evidence"),
        Column(
            "adj_description",
            "Adjustment Description",
            "formula",
            formula=quotes.W_FORMULA,
            read=_adj_text("description"),
        ),
        Column(
            "adj_amount", "Adjustment Amount", "formula", formula=quotes.W_FORMULA, read=_adj_amount
        ),  # fmt: skip
        Column(
            "adj_basis",
            "Adjustment Basis",
            "formula",
            formula=quotes.W_FORMULA,
            read=_adj_text("basis"),
        ),
        Column("leveled_amount", "Leveled Amount", "formula", formula=quotes.FORMULA),
        Column(
            "rom_likely",
            "ROM likely",
            "formula",
            formula=ROM_FORMULA,
            export=False,
            read=_rom_likely,
        ),  # fmt: skip
        Column(
            "rom_range", "ROM range", "formula", formula=ROM_FORMULA, export=False, read=_rom_range
        ),  # fmt: skip
        Column(
            "rom_variance", "Variance", "formula", formula=ROM_FORMULA, export=False, read=_variance
        ),  # fmt: skip
        Column("selected", "Selected (Y/N)", "choice", YN, read=_yn("selected")),
        Column("selection_reason", "Selection Reason"),
        Column("gap_note", "Gap/Overlap Note"),
        Column("gap_owner", "Gap Owner"),
    ),
)

ADJUSTMENTS = Grid(
    key="level-adjustments",
    template="T7",
    title="Leveling adjustments",
    model=LevelAdjustment,
    save=quotes.save_adjustment,
    columns=(
        Column("adj_id", "Adjustment ID", required=True),
        Column(
            "level_id", "Level ID", "ref", required=True, target=QuoteLevel, target_id="level_id"
        ),  # fmt: skip
        Column("description", "Adjustment Description"),
        Column("amount", "Adjustment Amount", "tracked"),
        Column("basis", "Adjustment Basis", required=True),
    ),
)

INVITATIONS = Grid(
    key="invitations",
    template="B3",
    title="Quote coverage and outreach log",
    model=SubInvitation,
    columns=(
        Column("invitation_id", "Invitation ID", required=True),
        Column("package", "Package", required=True),
        Column("vendor", "Vendor", required=True),
        Column("invited_on", "Date", "date", required=True),
        Column("method", "Method"),
        Column("contact", "Contact"),
        Column("outreach_category", "Outreach Category"),
        Column("response", "Response", "choice", B3_RESPONSES),
        Column("decline_reason", "Decline Reason"),
        Column("quote_id", "Quote ID", "ref", target=QuoteLevel, target_id="level_id"),
    ),
    check=lambda v: (
        {"decline_reason": "required when the response is Declined"}
        if v.get("response") == "Declined" and not v.get("decline_reason")
        else {}
    ),
)


def load() -> None:
    """Called by apps.py: register the three grids."""
    for grid in (QUOTES, ADJUSTMENTS, INVITATIONS):
        register(grid)
