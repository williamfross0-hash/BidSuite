"""Takeoff Detail lines (design 8.2, 7.4b T4; B36).

save_line() adds one T4 line with its own Item ID (6.2, B16; origin TAKEOFF) or on an
existing takeoff item; line_from_measurement() turns a B35a measurement into its line (same
Item ID, geometry kept for re-highlighting). change_line() edits the text and Tracked
columns. quantity_with_waste() and purchase_quantity() are the T4 formulas S and V, worked
out with Tracked arithmetic (Unknown stays Unknown). unknown_without_rfi() lists the lines
whose quantity is Unknown with no linked T8 RFI (8.2 "stored Unknown with a linked RFI").

Confidence is forced to at most Medium on a raster sheet (8.2, Appendix B Q18).

A blank Waste % is filled from the bid's waste-factor table (8.2, 8.3b; B67a waste.lookup);
with no row that applies it stays Unknown. A typed waste is never overwritten.
TODO(design): 8.2 and 7.4b T4 require a linked RFI when the quantity is Unknown, but 8.6
component lines start Unknown until counted. Built: a line may be saved Unknown without an
RFI and unknown_without_rfi() lists it (for QA and export); it is never set to zero.
TODO(design): 8.2 confidence has no default; the caller chooses it.
"""

from decimal import ROUND_UP, Decimal, localcontext
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import QuerySet

from app.core.items import create_item, next_item_id
from app.core.models import ItemOrigin, User
from app.estimating.models import Bid, Rfi
from app.rules.contracts import CALC, Marker, NotApplicableFactor
from app.rules.tracked import Tracked
from app.takeoff.contracts import SheetKind
from app.takeoff.models import (
    CONFIDENCE,
    METHODS,
    TEXT_COLUMNS,
    UNITS,
    DetailLine,
    LineEntry,
    Measurement,
    Sheet,
)
from app.takeoff.waste import lookup

TRACKED_COLUMNS = ("raw_quantity", "waste", "units_per_purchase")
RASTER_CAP = "Medium"
APPLIED_CAP = "Medium"


class LineRefused(ValueError):
    """A Takeoff Detail line cannot be saved; the message says why."""


def _confidence(
    confidence: str, sheet: Sheet | None, measurement: Measurement | None = None
) -> str:
    if confidence not in CONFIDENCE:
        raise LineRefused(f"confidence must be one of: {', '.join(CONFIDENCE)}")
    if sheet is not None and sheet.kind == SheetKind.RASTER and confidence == "High":
        return RASTER_CAP  # 8.2 "forced to at most Medium on raster sheets" (Q18)
    check = measurement.scale_check if measurement is not None else None
    if check is not None and check.applied_from_id is not None and confidence == "High":
        return APPLIED_CAP  # 8.9.1: measured under a check applied from another sheet
    return confidence


def _check(line: DetailLine) -> None:
    if line.method not in METHODS:
        raise LineRefused(f"method must be one of: {', '.join(METHODS)}")
    if line.unit not in UNITS:
        raise LineRefused(f"unit must be one of: {', '.join(UNITS)}")
    if not line.package:
        raise LineRefused("choose a package")
    rfi = line.linked_rfi_id
    if rfi and not Rfi.objects.filter(bid_id=line.bid_id, rfi_id=rfi).exists():
        raise LineRefused(f"{rfi} is not an RFI of this bid (T8)")


def _blank(name: str) -> Tracked:
    return Tracked.unknown(f"{name} not entered")


@transaction.atomic
def save_line(
    bid: Bid,
    *,
    package: str,
    description: str,
    method: str,
    unit: str,
    raw_quantity: Tracked,
    confidence: str,
    by: User,
    item_id: str | None = None,
    sheet: Sheet | None = None,
    measurement: Measurement | None = None,
    template: str = "",
    waste: Tracked | None = None,
    units_per_purchase: Tracked | None = None,
    texts: dict[str, str] | None = None,
) -> DetailLine:
    """Add one Takeoff Detail line. With no item_id, a new <package>-NNNN takeoff item is
    made (parent_item_id in texts links an assembly component to its run)."""
    texts = texts or {}
    unknown = set(texts) - set(TEXT_COLUMNS) - {"parent_item_id"}
    if unknown:
        raise LineRefused(f"not a T4 column: {', '.join(sorted(unknown))}")
    if not description.strip():
        raise LineRefused("a description is required")
    line = DetailLine(
        bid=bid,
        package=package,
        description=description.strip(),
        method=method,
        unit=unit,
        confidence=_confidence(confidence, sheet, measurement),
        sheet=sheet,
        measurement=measurement,
        template=template,
        created_by=by,
        **texts,
    )
    _check(line)
    if item_id is None:
        try:
            item_id = next_item_id(bid.bid_id, package)
            with transaction.atomic():
                create_item(
                    bid_id=bid.bid_id,
                    item_id=item_id,
                    origin=ItemOrigin.TAKEOFF,
                    description=line.description,
                    current_rev=line.revision or "Unknown",
                    created_by=by,
                    parent_item_id=line.parent_item_id or None,
                    work_package=package,
                )
        except (ValueError, IntegrityError) as e:
            raise LineRefused(f"no Item ID for the line: {e}") from None
    line.item_id = item_id
    setattr(line, "raw_quantity", raw_quantity)  # noqa: B010
    if waste is None:  # 8.2 "A blank Waste % is filled from the waste-factor table" (B67a)
        waste = lookup(bid, package, unit)
    setattr(line, "waste", waste or _blank("Waste %"))  # noqa: B010
    per = units_per_purchase or _blank("units per purchase unit")
    setattr(line, "units_per_purchase", per)  # noqa: B010
    try:
        with transaction.atomic():
            line.save()
    except IntegrityError as e:
        raise LineRefused(f"{item_id} already has a line or is not a takeoff item: {e}") from None
    return line


def _method(m: Measurement) -> str:
    """8.2 Method: Count is Counted, a typed size is Written Dimension (8.9.2), else Scaled."""
    if m.tool == "Count":
        return "Counted"
    return "Written Dimension" if m.geometry.get("typed") else "Scaled"


@transaction.atomic
def line_from_measurement(
    m: Measurement, *, confidence: str, by: User, waste: Tracked | None = None, **texts: str
) -> DetailLine:
    """8.2: the measurement's own line (same Item ID); Count is Counted, the scaled tools
    are Scaled. An area or volume keeps gross and deductions in Formula or Dimensions."""
    formula = ""
    if m.tool in ("Area", "Volume"):
        gross: Tracked = getattr(m, "gross")  # noqa: B009
        deducted: Tracked = getattr(m, "deducted")  # noqa: B009
        formula = f"gross {gross.value} - deductions {deducted.value}"
        if m.tool == "Volume":
            depth: Tracked = getattr(m, "depth")  # noqa: B009
            formula += f", x depth {depth.value}"
    texts = {
        "revision": m.sheet.revision,
        "sheet_ref": m.sheet.sheet_number or m.sheet.label,
        "formula": formula,
    } | texts
    line = save_line(
        m.bid,
        package=m.package,
        description=m.description,
        method=_method(m),
        unit=m.unit,
        raw_quantity=getattr(m, "quantity"),  # noqa: B009
        confidence=confidence,
        by=by,
        item_id=m.item_id,
        sheet=m.sheet,
        measurement=m,
        waste=waste,
        texts=texts,
    )
    LineEntry.objects.create(line=line, way="Measured on screen", created_by=by)  # 8.7a (B39b)
    return line


@transaction.atomic
def change_line(line: DetailLine, *, by: User, values: dict[str, Any]) -> DetailLine:
    """Edit T4 columns (text, method, unit, confidence and the Tracked columns). The Item ID,
    parent, sheet and measurement never change."""
    for name, value in values.items():
        if name in TRACKED_COLUMNS:
            if not isinstance(value, Tracked):
                raise LineRefused(f"{name} is a Tracked value")
            setattr(line, name, value)
        elif name in (*TEXT_COLUMNS, "method", "unit", "description"):
            setattr(line, name, str(value))
        elif name == "confidence":
            line.confidence = _confidence(str(value), line.sheet, line.measurement)
        else:
            raise LineRefused(f"{name} cannot be changed")
    _check(line)
    line.updated_by = by
    line.save()
    if "raw_quantity" in values:
        follow_parent(line, by=by)
    return line


def component_quantity(parent: DetailLine, factor: Tracked) -> Tracked:
    """8.3a Assemblies: quantity = parent x factor; an Unknown parent makes it Unknown."""
    raw: Tracked = getattr(parent, "raw_quantity")  # noqa: B009
    if raw.value is None or factor.value is None:
        return Tracked.unknown(f"{parent.item_id} raw quantity or the factor is Unknown")
    try:
        return (raw * factor).rounded()
    except NotApplicableFactor:
        return Tracked.unknown(f"{parent.item_id} raw quantity not applicable")


def follow_parent(parent: DetailLine, *, by: User) -> list[DetailLine]:
    """8.3a "Components follow the parent" (B109d): each current component line made with a
    factor gets the parent's raw quantity x that factor again; an Unknown result carries the
    parent's linked RFI. Lines made before B109d (no ComponentLink) are left as they are."""
    changed = []
    children = current_lines(parent.bid).filter(
        parent_item_id=parent.item_id, component_link__isnull=False
    ).select_related("component_link")  # fmt: skip
    for child in children:
        factor: Tracked = getattr(child.component_link, "factor")  # noqa: B009
        quantity = component_quantity(parent, factor)
        setattr(child, "raw_quantity", quantity)  # noqa: B010
        if quantity.value is None:
            child.linked_rfi_id = parent.linked_rfi_id
        child.updated_by = by
        child.save()
        changed.append(child)
    return changed


def quantity_with_waste(line: DetailLine) -> Tracked:
    """T4 S = IF(COUNT(O,R)=2, O*(1+R), "Unknown")."""
    raw: Tracked = getattr(line, "raw_quantity")  # noqa: B009
    waste: Tracked = getattr(line, "waste")  # noqa: B009
    if raw.value is None or waste.value is None:
        return Tracked.unknown("raw quantity or Waste % Unknown")
    try:
        return (raw * (Tracked(Decimal(1), Marker.NONE) + waste)).rounded()
    except NotApplicableFactor:
        return Tracked.unknown("raw quantity not applicable")


def purchase_quantity(line: DetailLine) -> Tracked:
    """T4 V = IF(AND(ISNUMBER(S),ISNUMBER(U)), ROUNDUP(S/U,0), "Unknown")."""
    s = quantity_with_waste(line)
    per: Tracked = getattr(line, "units_per_purchase")  # noqa: B009
    if s.value is None or per.value is None:
        return Tracked.unknown("Quantity with Waste or units per purchase unit Unknown")
    q = s / per  # division by zero gives Unknown (5.1)
    if q.value is None:
        return q
    with localcontext(CALC):
        whole = q.value.quantize(Decimal(1), rounding=ROUND_UP)  # Excel ROUNDUP
    return Tracked(whole, q.marker, source_ref="calculated")


def current_lines(bid: Bid) -> QuerySet[DetailLine]:
    """The bid's lines that are not superseded (8.7 "Mark superseded"; B109a: left out of QA,
    totals, the Takeoff page, the double-count check and estimate quantities, as they were
    already left out of the workbook download)."""
    return DetailLine.objects.filter(bid=bid, superseded__isnull=True)


def unknown_without_rfi(bid: Bid) -> list[DetailLine]:
    """Lines whose raw quantity is Unknown and that have no linked RFI (8.2)."""
    lines = current_lines(bid).filter(linked_rfi_id="").order_by("item_id")
    return [ln for ln in lines if getattr(ln, "raw_quantity").marker is Marker.UNKNOWN]  # noqa: B009
