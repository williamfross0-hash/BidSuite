"""Manual takeoff lines (design 8.7a, 8.2; B39b).

save_manual() adds or changes one Takeoff Detail line typed straight into the program. It is
an ordinary line (detail.save_line: permanent <package>-NNNN Item ID, same rules) with:

- method Counted, Written Dimension, Schedule, Calculated or Scaled; Scaled only when the
  cited sheet passed its scale check on the Sheet Register (8.1 step 4, register.lock_reason);
- the quantity typed, or worked out from the Formula or Dimensions text (dimcalc), which is
  stored as the line's formula and worked out again on every save;
- a quantity that cannot be found only as Unknown with a linked RFI, never blank or 0 (5.1);
- a source: a registered drawing sheet of the bid (and detail), or another bid document with
  a short reason (LineEntry); no drawing sheet caps confidence at Medium (8.2, 8.7a);
- LineEntry way "Manual entry"; every save is change-logged with source "Manual entry" and
  the user (6.1 change_log through app.core.audit).

TODO(design): 8.7a "another document of the bid" is free text (a T2 Doc ID or file name), not
a link to a stored file. A typed quantity and a formula that disagree are refused. A Known
zero with a reason is accepted (5.1); a plain 0 is refused.
"""

from decimal import Decimal

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import intake
from app.takeoff.detail import LineRefused, change_line, save_line
from app.takeoff.dimcalc import FormulaRefused, work_out
from app.takeoff.models import METHODS, DetailLine, LineEntry, Sheet, TakeoffIntake
from app.takeoff.register import lock_reason

SOURCE = "Manual entry"  # 8.7a change-log source and LineEntry way
NO_SHEET_CAP = "Medium"  # 8.7a "capped at Medium confidence, as lines on raster sheets are"


def _metric(bid: Bid) -> bool:
    if not TakeoffIntake.objects.filter(bid=bid).exists():
        raise LineRefused(
            "open the takeoff intake first (8.1 step 1), so the bid's units are known"
        )
    return intake.is_metric(bid)


def _quantity(bid: Bid, unit: str, typed: Tracked | None, formula: str) -> tuple[Tracked, str]:
    """The line's raw quantity and stored formula: the formula wins and is worked out again."""
    if formula.strip():
        try:
            worked = work_out(formula, unit, metric=_metric(bid))
        except FormulaRefused as e:
            raise LineRefused(f"formula refused: {e}") from None
        q = worked.quantity
        if typed is not None and typed.value is not None and q.value is not None:
            if typed.value.quantize(Decimal("0.0001")) != q.value:
                raise LineRefused(
                    f"the typed quantity {typed.value} does not match the formula's {q.value}"
                )
        return q, worked.formula
    if typed is None:
        raise LineRefused("enter the quantity or a formula; one that cannot be found is Unknown")
    return typed, ""


def _check_source(bid: Bid, sheet: Sheet | None, document: str, reason: str, method: str) -> None:
    if sheet is not None and sheet.bid_id != bid.pk:
        raise LineRefused("the sheet is not on this bid's Sheet Register")
    if sheet is None and not (document.strip() and reason.strip()):
        raise LineRefused(
            "cite a registered drawing sheet, or another document of the bid with a short reason"
        )
    if method not in METHODS:
        raise LineRefused(f"method must be one of: {', '.join(METHODS)}")
    if method == "Scaled":
        if sheet is None:
            raise LineRefused("Scaled needs a registered sheet that passed its scale check")
        if why := lock_reason(sheet):
            raise LineRefused(f"Scaled is not allowed on {sheet}: {why} (8.1 step 4)")


@transaction.atomic
def save_manual(
    bid: Bid,
    *,
    by: User,
    package: str,
    description: str,
    method: str,
    unit: str,
    confidence: str,
    quantity: Tracked | None = None,
    formula: str = "",
    sheet: Sheet | None = None,
    source_document: str = "",
    source_reason: str = "",
    waste: Tracked | None = None,
    units_per_purchase: Tracked | None = None,
    texts: dict[str, str] | None = None,
    line: DetailLine | None = None,
) -> DetailLine:
    """Add a manual line, or save a manual line again (line given). Raises LineRefused."""
    texts = dict(texts or {})
    _check_source(bid, sheet, source_document, source_reason, method)
    raw, stored_formula = _quantity(bid, unit, quantity, formula)
    if raw.marker is Marker.UNKNOWN and not texts.get("linked_rfi_id", "").strip():
        raise LineRefused("an Unknown quantity needs a linked RFI (8.2, 8.7a)")
    if raw.value is not None and raw.value == 0 and raw.marker is not Marker.KNOWN_ZERO:
        raise LineRefused("a quantity is never 0: enter Unknown with an RFI, or Known zero")
    if sheet is None and confidence == "High":
        confidence = NO_SHEET_CAP
    texts["formula"] = stored_formula
    if sheet is not None:
        texts.setdefault("sheet_ref", sheet.sheet_number or sheet.label)
        texts.setdefault("revision", sheet.revision)
    else:
        texts["sheet_ref"] = ""
    reason = source_reason.strip() if sheet is None else ""
    with audit_context(person=str(by.pk), source=SOURCE, reason=reason):
        if line is None:
            line = save_line(
                bid, package=package, description=description, method=method, unit=unit,
                raw_quantity=raw, confidence=confidence, by=by, sheet=sheet, waste=waste,
                units_per_purchase=units_per_purchase, texts=texts,
            )  # fmt: skip
            entry = LineEntry(line=line, way=SOURCE, created_by=by)
        else:
            entry = _manual_entry(bid, line)
            entry.updated_by = by
            if package != line.package:
                raise LineRefused("the package is part of the Item ID and cannot change")
            line.sheet = sheet
            values: dict[str, object] = {
                **texts, "description": description, "method": method, "unit": unit,
                "raw_quantity": raw, "confidence": confidence,
            }  # fmt: skip
            if waste is not None:
                values["waste"] = waste
            if units_per_purchase is not None:
                values["units_per_purchase"] = units_per_purchase
            line = change_line(line, by=by, values=values)
        entry.source_document = "" if sheet is not None else source_document.strip()
        entry.source_reason = reason
        entry.save()
    return line


def _manual_entry(bid: Bid, line: DetailLine) -> LineEntry:
    if line.bid_id != bid.pk:
        raise LineRefused("the line is not on this bid")
    entry = LineEntry.objects.filter(line=line).first()
    if entry is None or entry.way != SOURCE:
        raise LineRefused(f"{line.item_id} was not entered by hand; change it where it was made")
    return entry


def entry_of(line: DetailLine) -> LineEntry | None:
    return LineEntry.objects.filter(line=line).first()
