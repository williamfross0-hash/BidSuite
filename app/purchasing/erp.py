"""The ERP export (design 4B ERP row, 9.9, 9.8a, 5.1; block B46c2).

BidSuite keeps the purchasing record; the ERP keeps the accounting. The export carries the
Purchasing package ID and the permanent Item ID on every line so the ERP can match invoices
and payments to them (9.9).

erp_lines(bid_id) gives one line per active Purchasing item that is in a PO or subcontract
package, ordered by package and Item ID, with the package's kind, status and recipient, the
item's quantity, and the Selected quote's supplier, price, extension, Complete delivered cost
and payment terms. Values keep their 5.1 markers in words: Unknown is never written as 0;
money (extension, Complete delivered cost) is rounded half-up to the cent at the line (5.1
"purchase order ... line"); a cost with an Unknown component reads Unknown with the Known
subtotal and its count of Unknown components beside it.

export_erp(user, bid_id) is the export: only the bid's team (the creator or a member with
the User role; Administrators are refused, as other bid downloads, 4A) may export; the
format is the install setting erp_format() (4B, default "Generic CSV"); every export,
allowed or refused, is one download-log row (record_download) and an allowed one records the
file name, format, template version, line count, marking and the sha256 of the exact bytes.

Marking (CUI marking guide; a CSV has no pages): the generic CSV carries the bid's banner as
its first and last line; through an uploaded template the template's layout is kept, so the
marking goes in the file name prefix and the download log (.xlsx templates also get it as
the print header and footer). The designation block and ITAR/EAR notice are not written
(BidSuite holds no CUI category codes, export flag or POC; as B38a, B45c1).

TODO(design): 9.9 / 4B give no ERP column list and do not say which packages are exported:
every package's lines are exported with the package status as a column (recommended: confirm,
or limit to Released packages in 9.9). The order is taken from the Selected quote only (an
item with none reads "Unknown – no quote selected").
B75c (9.8a, AT-P24): the payment obligations are added with the package and line IDs: the
package terms form, payment days, retainage percent, release conditions and the comparison
with the prime's payment clauses (packageterms.payment_obligations; Unknown stays Unknown).
TODO(design): 4B gives no ERP column names for them: the five columns after Retainage.
TODO(design): the 9.2a control block's currency is not recorded per bid: each line shows the
quote's currency, "Unknown – not recorded" when blank.
"""

import csv
import hashlib
import io
import re
import uuid
from dataclasses import dataclass

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.utils import timezone

from app.core.access import is_user
from app.core.audit import record_download
from app.core.installsettings import erp_format
from app.core.models import ErpFormat, User
from app.estimating.models import Bid
from app.estimating.rawdata import banner
from app.estimating.reports import on_team
from app.purchasing import packageterms
from app.purchasing.erptemplate import current_template, fill
from app.purchasing.models import PoPackage, PurchasingItem, Quote, QuotePrice
from app.purchasing.quoteprices import QuoteCost, quote_cost
from app.purchasing.workbooksheets import NOT_RECORDED, text
from app.rules.tracked import Marker, Tracked

COLUMNS = (
    "Package ID",
    "Package kind",
    "Package status",
    "Package recipient",
    "Item ID",
    "Description",
    "Work package",
    "Bid item",
    "Required quantity",
    "Base unit",
    "Selected Quote ID",
    "Supplier",
    "Vendor ID",
    "Quote number",
    "Currency",
    "Unit price",
    "Selling unit",
    "Order quantity",
    "Extension",
    "Complete delivered cost",
    "Payment terms",
    "Retainage",
    "Package terms form",
    "Package payment days",
    "Package retainage percent",
    "Retainage release conditions",
    "Payment terms check",
)
NO_QUOTE = "Unknown – no quote selected"
CSV_TYPE = "text/csv"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SAFE = re.compile(r"[^A-Za-z0-9._-]+")


class ErpExportRefused(Exception):
    """The export was refused (and logged). status is the HTTP status for a page."""

    def __init__(self, reason: str, status: int) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class ErpExport:
    file_name: str
    data: bytes
    content_type: str
    sha256: str
    lines: int
    erp_format: str
    template_version: int | None


def file_ref(bid_id: uuid.UUID) -> str:
    return f"erp-export:{bid_id}"


def _money(value: Tracked) -> str:
    """Money to the cent at the line, two places shown; markers in words (5.1)."""
    cents = value.to_cents()
    if cents.value is None:
        return text(cents)
    shown = f"{cents.value:.2f}"
    return f"{shown} ({cents.marker.value})" if cents.marker.value else shown


def _delivered(cost: QuoteCost) -> str:
    if cost.complete:
        return _money(cost.delivered)
    return (f"{Marker.UNKNOWN.value} – Known subtotal {cost.known_subtotal:.2f}, "
            f"{cost.unknown_count} component(s) Unknown")  # fmt: skip


def _quote_part(bid_id: uuid.UUID, item: PurchasingItem) -> tuple[str, ...]:
    quote_id = item.selected_quote_id
    quote = Quote.objects.filter(bid_id=bid_id, quote_id=quote_id).first() if quote_id else None
    if quote is None:
        return (NO_QUOTE,) + ("",) * 11
    price = QuotePrice.objects.filter(bid_id=bid_id, quote_id=quote.quote_id).first()
    cost = quote_cost(bid_id, quote.quote_id)
    if price is None:
        unit: tuple[str, ...] = (NOT_RECORDED, Marker.UNKNOWN.value, "")
        terms: tuple[str, ...] = ("", "")
        number = ""
    else:
        unit = (price.currency or NOT_RECORDED, text(price.unit_price), price.selling_unit)
        terms = (price.payment_terms, price.retainage)
        number = price.quote_number
    return (quote.quote_id, quote.supplier_name, quote.vendor_id or "",
            number, *unit, text(cost.order_qty),
            _money(cost.extension), _delivered(cost), *terms)  # fmt: skip


def erp_lines(bid_id: uuid.UUID) -> list[tuple[str, ...]]:
    """One line per active item in a package, in COLUMNS order (package ID + Item ID first)."""
    packages = {p.package_id: p for p in PoPackage.objects.filter(bid_id=bid_id)}
    items = PurchasingItem.objects.filter(bid_id=bid_id, active=True, package_id__isnull=False)
    lines = []
    for item in items.order_by("package_id", "item_id"):
        package = packages[str(item.package_id)]
        required: Tracked = getattr(item, "override_qty")  # noqa: B009
        if required.marker is Marker.UNKNOWN:
            required = getattr(item, "documented_qty")  # noqa: B009
        lines.append((package.package_id, package.kind, package.status, package.recipient,
                      item.item_id, item.description, item.work_package, item.bid_item,
                      text(required), item.base_unit, *_quote_part(bid_id, item),
                      *packageterms.payment_obligations(bid_id, package.package_id)))  # fmt: skip
    return lines


def generic_csv(rows: list[tuple[str, ...]], marking: str) -> bytes:
    """The Generic CSV: header row then one row per line; the banner first and last."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    if marking:
        writer.writerow([marking])
    writer.writerow(COLUMNS)
    writer.writerows(rows)
    if marking:
        writer.writerow([marking])
    return out.getvalue().encode("utf-8")


def file_name(bid: Bid, marking: str, extension: str) -> str:
    """[<MARKING>_]ERP_<project ID>_<YYYY-MM-DD><ext>; other characters become "-" / "_"."""
    stem = SAFE.sub("_", f"ERP_{bid.project_id}_{timezone.localdate().isoformat()}")
    prefix = re.sub(r"[^A-Za-z0-9-]+", "-", marking).strip("-")
    return f"{prefix}_{stem}{extension}" if prefix else f"{stem}{extension}"


def _refuse(user: AbstractBaseUser | AnonymousUser, bid_id: uuid.UUID, reason: str,
            status: int) -> ErpExportRefused:  # fmt: skip
    who = user.pk if isinstance(user, User) and user.is_authenticated else ""
    record_download(who, file_ref(bid_id), allowed=False, bid_id=str(bid_id),
                    detail={"reason": reason})  # fmt: skip
    return ErpExportRefused(reason, status)


def export_erp(user: AbstractBaseUser | AnonymousUser, bid_id: uuid.UUID) -> ErpExport:
    """The bid's ERP export in the install's format. Raises ErpExportRefused (logged)."""
    if not isinstance(user, User) or not user.is_authenticated:
        raise _refuse(user, bid_id, "signed out", 401)
    bid = Bid.objects.filter(pk=bid_id).first()
    if bid is None:
        raise _refuse(user, bid_id, "no such bid", 404)
    if not is_user(user) or not on_team(user, bid):
        raise _refuse(user, bid_id, "not on the bid team", 403)
    chosen = erp_format()
    marking = banner(bid).upper()
    rows = erp_lines(bid_id)
    template = None
    if chosen == ErpFormat.GENERIC_CSV:
        data, extension = generic_csv(rows, marking), ".csv"
    else:
        template = current_template()
        if template is None:
            raise _refuse(user, bid_id, "no accounting-system import template uploaded", 409)
        filled = fill(template, COLUMNS, rows, marking)
        data, extension = filled.data, filled.extension
    sha256 = hashlib.sha256(data).hexdigest()
    result = ErpExport(file_name(bid, marking, extension), data,
                       CSV_TYPE if extension == ".csv" else XLSX_TYPE, sha256, len(rows),
                       str(chosen), template.version if template else None)  # fmt: skip
    record_download(user.pk, file_ref(bid_id), allowed=True, bid_id=str(bid_id), detail={
        "name": result.file_name, "sha256": sha256, "size": len(data), "format": str(chosen),
        "template_version": result.template_version,
        "template_sha256": template.sha256 if template else None,
        "lines": len(rows), "marking": marking})  # fmt: skip
    return result
