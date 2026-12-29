"""Scale presets and applying a passing scale check to other sheets (design 8.9.1; block T1).

choices(): what the Stated scale field offers: the scales found in the sheet's text, then
the company's presets. offers(): for the sheet's passing check, each other sheet of the bid
with "" (it may be applied) or the reason it is refused. apply(): each chosen sheet gets its
own scale-check row with result Pass, the same stated scale and written value, and
applied_from naming the source check. An applied check never replaces a check made on the
sheet, and a line measured under one is capped at Medium (detail._confidence).
"""

from dataclasses import dataclass
from decimal import Decimal

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from django.db import transaction

from app.core.models import User
from app.takeoff.contracts import ScaleResult
from app.takeoff.models import ScaleCheck, ScalePreset, Sheet
from app.takeoff.register import RegisterRefused, _stored_path, latest_check
from app.takeoff.scale import real_inches_per_paper_inch

SIZE_TOLERANCE = Decimal("0.5")  # 8.9.1 "to within 0.5 point"


class ApplyRefused(ValueError):
    """A scale check cannot be applied; the message says why."""


@dataclass(frozen=True)
class Offer:
    sheet: Sheet
    reason: str  # "" = the check may be applied to this sheet


def presets() -> list[str]:
    return list(ScalePreset.objects.filter(active=True).values_list("text", flat=True))


def choices(sheet: Sheet) -> list[str]:
    """The Stated scale list: the sheet's own scales first, then the presets, each once."""
    out: list[str] = []
    for text in [*sheet.scales_found, *presets()]:
        if text and text not in out:
            out.append(text)
    return out


def page_size(sheet: Sheet) -> tuple[Decimal, Decimal]:
    """The sheet's page width and height in PDF points, read from the stored file."""
    path = _stored_path(sheet.bid_file)
    try:
        pdf = pdfium.PdfDocument(path)
        try:
            width, height = pdf[sheet.page - 1].get_size()
        finally:
            pdf.close()
    except (pdfium.PdfiumError, IndexError) as e:  # a damaged file, or no such page
        raise RegisterRefused(f"page {sheet.page} of {sheet.bid_file.name} cannot be read") from e
    return Decimal(str(width)), Decimal(str(height))


def _factor(text: str) -> Decimal | None:
    try:
        return real_inches_per_paper_inch(text)
    except ValueError:
        return None


def _own_check(sheet: Sheet) -> ScaleCheck | None:
    """The newest check made on the sheet itself (not applied from another sheet)."""
    made = sheet.scale_checks.filter(view="", applied_from__isnull=True)
    return made.order_by("-created_at", "-pk").first()


def source_check(sheet: Sheet) -> ScaleCheck:
    """The sheet's check that may be applied to other sheets: its newest, made on it, Pass."""
    check = latest_check(sheet)
    if check is None:
        raise ApplyRefused(f"{sheet} has no scale check to apply")
    if check.applied_from_id is not None:
        raise ApplyRefused(
            f"the scale of {sheet} was itself applied from {check.applied_from.sheet}: "  # type: ignore[union-attr]
            "apply from the sheet where the check was made"
        )
    if check.result != ScaleResult.PASS or sheet.not_to_scale:
        raise ApplyRefused(f"only a passing scale check can be applied; {sheet} has none")
    return check


def _reason(check: ScaleCheck, size: tuple[Decimal, Decimal], other: Sheet) -> str:
    if other.not_to_scale:
        return f"not to scale: {other.not_to_scale_line}"
    if _own_check(other) is not None:
        return "already checked on this sheet; an applied check never replaces that"
    newest = latest_check(other)
    if newest is not None and newest.applied_from_id == check.pk:
        return "this check is already applied to it"
    try:
        width, height = page_size(other)
    except RegisterRefused as e:
        return str(e)
    if abs(width - size[0]) > SIZE_TOLERANCE or abs(height - size[1]) > SIZE_TOLERANCE:
        return (
            f"its page is {width.normalize():f} x {height.normalize():f} pt, not "
            f"{size[0].normalize():f} x {size[1].normalize():f} pt like {check.sheet}"
        )
    found = [f for f in map(_factor, other.scales_found) if f is not None]
    if found and _factor(check.stated_scale) not in found:
        return f"its text gives {', '.join(other.scales_found)}, not {check.stated_scale}"
    return ""


def offers(sheet: Sheet) -> list[Offer]:
    """Every other current sheet of the bid, with why this sheet's check cannot be applied
    to it ("" when it can). Empty when this sheet has no check that may be applied."""
    try:
        check = source_check(sheet)
        size = page_size(sheet)
    except ApplyRefused, RegisterRefused:
        return []
    others = Sheet.objects.filter(bid_id=sheet.bid_id, replaced_by__isnull=True)
    others = others.exclude(pk=sheet.pk).select_related("bid_file").order_by("pk")
    return [Offer(other, _reason(check, size, other)) for other in others]


@transaction.atomic
def apply(sheet: Sheet, sheet_ids: object, by: User) -> list[ScaleCheck]:
    """Apply this sheet's passing check to the chosen sheets. All of them, or none: one
    refused sheet refuses the request with its reason."""
    check = source_check(sheet)
    if not isinstance(sheet_ids, list) or not sheet_ids:
        raise ApplyRefused("choose at least one sheet")
    wanted = {str(i) for i in sheet_ids}
    known = {str(o.sheet.pk): o for o in offers(sheet)}
    made = []
    for key in sorted(wanted, key=lambda k: (len(k), k)):
        offer = known.get(key)
        if offer is None:
            raise ApplyRefused("no such sheet on this bid")
        if offer.reason:
            raise ApplyRefused(f"{offer.sheet}: {offer.reason}")
        row = ScaleCheck(
            sheet=offer.sheet, applied_from=check, created_by=by, view="",
            first_x=check.first_x, first_y=check.first_y,
            second_x=check.second_x, second_y=check.second_y,
            stated_scale=check.stated_scale, written_text=check.written_text,
            metric=check.metric, result=ScaleResult.PASS.value,
        )  # fmt: skip
        for name in ("tolerance", "measured_length", "written_length", "difference"):
            setattr(row, name, getattr(check, name))
        row.save()
        made.append(row)
    return made


def applied_note(sheet: Sheet) -> str:
    """8.9.1: what the sheet shows while its scale is only an applied one."""
    check = latest_check(sheet)
    if check is None or check.applied_from_id is None:
        return ""
    return f"Applied from {check.applied_from.sheet}, not checked on this sheet"  # type: ignore[union-attr]
